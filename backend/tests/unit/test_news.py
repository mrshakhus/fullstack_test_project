import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from xml.sax.saxutils import escape

import httpx
import pytest

from app.api.news import service
from app.main import create_app

_SCIENCE = "https://www.sciencedaily.com/rss/top/science.xml"
_HEALTH = "https://www.sciencedaily.com/rss/top/health.xml"
_RELEASES = "https://www.sciencedaily.com/releases/"


def _item(
    title: str = "Sample research",
    url: str = f"{_RELEASES}sample.htm",
    published: str = "Sat, 12 Dec 2026 08:10:49 EST",
) -> str:
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link>"
        f"<pubDate>{escape(published)}</pubDate></item>"
    )


def _rss(*items: str) -> bytes:
    return ('<rss version="2.0"><channel>' + "".join(items) + "</channel></rss>").encode()


type UpstreamHandler = (
    Callable[[httpx.Request], httpx.Response]
    | Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
)
type GetNews = Callable[[UpstreamHandler], Awaitable[httpx.Response]]


@pytest.fixture
def get_news(monkeypatch: pytest.MonkeyPatch) -> GetNews:
    async def get(handler: UpstreamHandler) -> httpx.Response:
        transport = httpx.MockTransport(handler)

        async def send(
            _transport: httpx.AsyncHTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            assert request.method == "GET"
            assert str(request.url) in {_SCIENCE, _HEALTH}
            assert "cookie" not in request.headers
            assert "authorization" not in request.headers
            return await transport.handle_async_request(request)

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver"
        ) as client:
            return await client.get("/api/news")

    return get


async def test_news_loads_both_fixed_feeds_concurrently_and_merges_duplicates(
    get_news: GetNews,
) -> None:
    shared = _item("Research & <example>")
    newer = _item("Newer story", f"{_RELEASES}new.htm", "Sat, 12 Dec 2026 15:10:49 +0000")
    bodies = {_SCIENCE: _rss(shared), _HEALTH: _rss(shared, newer)}
    seen: set[str] = set()
    both_started = asyncio.Event()

    async def upstream(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert url not in seen
        seen.add(url)
        if seen == {_SCIENCE, _HEALTH}:
            both_started.set()
        await both_started.wait()
        return httpx.Response(200, content=bodies[url])

    async with asyncio.timeout(2):
        result = await get_news(upstream)

    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json() == {
        "items": [
            {
                "title": "Newer story",
                "url": f"{_RELEASES}new.htm",
                "source": "Science Daily",
                "published_at": "2026-12-12T15:10:49Z",
                "topics": ["health"],
            },
            {
                "title": "Research & <example>",
                "url": f"{_RELEASES}sample.htm",
                "source": "Science Daily",
                "published_at": "2026-12-12T13:10:49Z",
                "topics": ["science", "health"],
            },
        ],
        "feeds": {"science": "ok", "health": "ok"},
    }


async def test_news_sorts_before_limiting_and_does_not_count_duplicates(
    get_news: GetNews,
) -> None:
    items = [
        _item(
            f"Story {i}",
            f"{_RELEASES}{i}.htm",
            f"Sat, 12 Dec 2026 08:{i:02d}:00 +0000",
        )
        for i in range(22)
    ]
    bodies = {_SCIENCE: _rss(*items[:19]), _HEALTH: _rss(*items[17:])}

    result = await get_news(lambda req: httpx.Response(200, content=bodies[str(req.url)]))

    assert result.status_code == 200
    assert [item["title"] for item in result.json()["items"]] == [
        f"Story {i}" for i in range(21, 1, -1)
    ]


@pytest.mark.parametrize(
    "invalid_item",
    [
        _item(title=" "),
        _item(published="invalid date"),
        _item(published="Sat, 12 Dec 2026 08:00:00"),
        _item(url="http://www.sciencedaily.com/releases/story.htm"),
        _item(url="https://www.sciencedaily.com.example.invalid/releases/story.htm"),
        _item(url="https://www.sciencedaily.com/news/story.htm"),
        _item(url="https://example.invalid@www.sciencedaily.com/releases/story.htm"),
        _item(url=f"{_RELEASES}%2e%2e/story.htm"),
        "<item><title>No link or date</title></item>",
    ],
    ids=["title", "date", "timezone", "http", "host", "path", "userinfo", "traversal", "missing"],
)
async def test_news_skips_invalid_records_without_marking_the_feed_unavailable(
    get_news: GetNews, invalid_item: str
) -> None:
    bodies = {_SCIENCE: _rss(invalid_item, _item()), _HEALTH: _rss()}

    result = await get_news(lambda req: httpx.Response(200, content=bodies[str(req.url)]))

    assert result.status_code == 200
    assert result.json()["feeds"] == {"science": "ok", "health": "ok"}
    assert [item["title"] for item in result.json()["items"]] == ["Sample research"]


async def test_news_empty_feeds_are_not_errors(get_news: GetNews) -> None:
    result = await get_news(lambda _: httpx.Response(200, content=_rss()))

    assert result.status_code == 200
    assert result.json() == {"items": [], "feeds": {"science": "ok", "health": "ok"}}


@pytest.mark.parametrize(
    ("status", "body", "headers"),
    [
        pytest.param(502, b"", None, id="http-error"),
        pytest.param(302, b"", {"Location": "https://example.invalid/"}, id="redirect"),
        pytest.param(200, b"<html>Unavailable</html>", None, id="not-rss"),
        pytest.param(200, b"<rss><channel>", None, id="malformed-xml"),
        pytest.param(200, b"<rss/>", None, id="missing-channel"),
        pytest.param(200, b"<!DOCTYPE rss>" + _rss(_item()), None, id="doctype"),
        pytest.param(
            200,
            b'<?xml version="1.0" encoding="shift_jis"?>' + _rss(),
            None,
            id="unsupported-xml-encoding",
        ),
        pytest.param(200, b"", {"Content-Encoding": "gzip"}, id="unexpected-content-encoding"),
    ],
)
async def test_news_still_serves_the_other_feed_when_one_fails(
    get_news: GetNews, status: int, body: bytes, headers: dict[str, str] | None
) -> None:
    def upstream(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _HEALTH:
            return httpx.Response(200, content=_rss(_item()))
        return httpx.Response(status, content=body, headers=headers)

    result = await get_news(upstream)

    assert result.status_code == 200
    assert result.json()["feeds"] == {"science": "unavailable", "health": "ok"}
    assert [item["topics"] for item in result.json()["items"]] == [["health"]]


async def test_news_reports_a_timeout_without_discarding_the_working_feed(
    get_news: GetNews, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "FEED_TIMEOUT_SECONDS", 0.05)
    cancelled = asyncio.Event()

    async def upstream(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _SCIENCE:
            try:
                await asyncio.Future[None]()
            finally:
                cancelled.set()
        return httpx.Response(200, content=_rss(_item()))

    async with asyncio.timeout(2):
        result = await get_news(upstream)

    assert result.status_code == 200
    assert cancelled.is_set()
    assert result.json()["feeds"] == {"science": "unavailable", "health": "ok"}
    assert [item["topics"] for item in result.json()["items"]] == [["health"]]


async def test_news_stops_reading_when_a_stream_exceeds_the_size_limit(get_news: GetNews) -> None:
    class OversizedFeed(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"<rss><channel>" + b" " * (256 * 1024)
            yield b" " * (256 * 1024)
            raise AssertionError("Feed was read past the size limit")

    def upstream(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _SCIENCE:
            return httpx.Response(200, stream=OversizedFeed())
        return httpx.Response(200, content=_rss())

    result = await get_news(upstream)

    assert result.status_code == 200
    assert result.json() == {"items": [], "feeds": {"science": "unavailable", "health": "ok"}}


async def test_news_reports_503_if_both_feeds_fail(get_news: GetNews) -> None:
    result = await get_news(lambda _: httpx.Response(503, content=b"Upstream detail"))

    assert result.status_code == 503
    assert result.json() == {
        "items": [],
        "feeds": {"science": "unavailable", "health": "unavailable"},
    }


async def test_news_documents_the_same_response_schema_for_200_and_503() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver"
    ) as client:
        schema = (await client.get("/openapi.json")).json()

    operation = schema["paths"]["/api/news"]["get"]
    assert "parameters" not in operation
    assert set(operation["responses"]) == {"200", "503"}
    for status in ("200", "503"):
        assert operation["responses"][status]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/NewsRead"
        }
