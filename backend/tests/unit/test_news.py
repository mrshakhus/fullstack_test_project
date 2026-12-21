import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from xml.sax.saxutils import escape

import httpx
import pytest

from app.api.news import rss
from app.api.news.feeds import NASA_TECHNOLOGY_FEED, SCIENCEDAILY_SCIENCE_FEED
from app.api.news.rss import RssItem, load_feed
from app.api.news.service import extract_snapshot_inserts

_SCIENCEDAILY_RELEASES = "https://www.sciencedaily.com/releases/"


def _rss_item_xml(
    title: str = "Sample research",
    url: str = f"{_SCIENCEDAILY_RELEASES}sample.htm",
    published: str = "Sat, 12 Dec 2026 08:10:49 EST",
) -> str:
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link>"
        f"<pubDate>{escape(published)}</pubDate></item>"
    )


def _rss_feed_xml(*items_xml: str) -> bytes:
    return ('<rss version="2.0"><channel>' + "".join(items_xml) + "</channel></rss>").encode()


async def test_load_feed_parses_item_fields_and_converts_date_to_utc() -> None:
    """Загрузчик возвращает валидную запись с раскодированным заголовком и датой UTC."""
    url = f"{_SCIENCEDAILY_RELEASES}research.htm"
    feed_xml = _rss_feed_xml(
        _rss_item_xml("Research & <example>", url, "Sat, 12 Dec 2026 08:10:49 EST")
    )

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == SCIENCEDAILY_SCIENCE_FEED.url
        return httpx.Response(200, content=feed_xml)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = await load_feed(client, SCIENCEDAILY_SCIENCE_FEED)

    assert items == [
        RssItem(
            title="Research & <example>",
            url=url,
            source="Science Daily",
            published_at=datetime(2026, 12, 12, 13, 10, 49, tzinfo=UTC),
            rss_guid=None,
        )
    ]


@pytest.mark.parametrize(
    "invalid_item",
    [
        _rss_item_xml(title=" "),
        _rss_item_xml(published="invalid date"),
        _rss_item_xml(published="Sat, 12 Dec 2026 08:00:00"),
        _rss_item_xml(url="http://www.sciencedaily.com/releases/story.htm"),
        _rss_item_xml(url="https://www.sciencedaily.com.example.invalid/releases/story.htm"),
        _rss_item_xml(url="https://www.sciencedaily.com/news/story.htm"),
        _rss_item_xml(url="https://example.invalid@www.sciencedaily.com/releases/story.htm"),
        _rss_item_xml(url=f"{_SCIENCEDAILY_RELEASES}%2e%2e/story.htm"),
        "<item><title>No link or date</title></item>",
    ],
    ids=["title", "date", "timezone", "http", "host", "path", "userinfo", "traversal", "missing"],
)
async def test_load_feed_skips_invalid_records(
    invalid_item: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Невалидная запись пропускается, а следующая валидная возвращается без сбоя ленты."""
    feed_xml = _rss_feed_xml(invalid_item, _rss_item_xml())

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=feed_xml)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = await load_feed(client, SCIENCEDAILY_SCIENCE_FEED)

    assert [item.title for item in items or []] == ["Sample research"]
    assert "News feed unavailable" not in caplog.text


async def test_load_feed_accepts_only_nasa_article_hosts() -> None:
    """Для NASA принимаются ссылки только с разрешённых хостов целиком."""
    feed_xml = _rss_feed_xml(
        _rss_item_xml("Main NASA site", "https://www.nasa.gov/missions/example/"),
        _rss_item_xml("NASA Science site", "https://science.nasa.gov/earth/example/"),
        _rss_item_xml("Different provider", f"{_SCIENCEDAILY_RELEASES}foreign.htm"),
        _rss_item_xml("Lookalike host", "https://science.nasa.gov.example.invalid/earth/example/"),
    )

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=feed_xml)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = await load_feed(client, NASA_TECHNOLOGY_FEED)

    assert [(item.title, item.source) for item in items or []] == [
        ("Main NASA site", "NASA"),
        ("NASA Science site", "NASA"),
    ]


@pytest.mark.parametrize(
    ("status", "body", "headers"),
    [
        pytest.param(502, b"", None, id="http-error"),
        pytest.param(302, b"", {"Location": "https://example.invalid/"}, id="redirect"),
        pytest.param(200, b"<html>Unavailable</html>", None, id="not-rss"),
        pytest.param(200, b"<rss><channel>", None, id="malformed-xml"),
        pytest.param(200, b"<rss/>", None, id="missing-channel"),
        pytest.param(200, b"<!DOCTYPE rss>" + _rss_feed_xml(_rss_item_xml()), None, id="doctype"),
        pytest.param(
            200,
            b'<?xml version="1.0" encoding="shift_jis"?>' + _rss_feed_xml(),
            None,
            id="unsupported-xml-encoding",
        ),
        pytest.param(200, b"", {"Content-Encoding": "gzip"}, id="unexpected-content-encoding"),
    ],
)
async def test_load_feed_returns_none_for_unreadable_responses(
    status: int, body: bytes, headers: dict[str, str] | None
) -> None:
    """Ошибки HTTP и непригодные ответы RSS дают `None`, а не исключение."""
    response_template = httpx.Response(status, content=body, headers=headers)

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            response_template.status_code,
            content=response_template.content,
            headers=response_template.headers,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await load_feed(client, SCIENCEDAILY_SCIENCE_FEED) is None


async def test_load_feed_times_out_and_cancels_stream(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Зависший запрос отменяется по тайм-ауту и даёт `None`."""
    monkeypatch.setattr(rss, "FEED_TIMEOUT_SECONDS", 0.05)
    cancelled = asyncio.Event()

    async def respond(_: httpx.Request) -> httpx.Response:
        try:
            await asyncio.Future[None]()
        finally:
            cancelled.set()
        raise AssertionError("Cancelled feed request unexpectedly completed")

    caplog.set_level("WARNING", logger="app.api.news.rss")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async with asyncio.timeout(2):
            assert await load_feed(client, SCIENCEDAILY_SCIENCE_FEED) is None

    assert cancelled.is_set()
    assert caplog.messages == [
        f"News feed unavailable: feed={SCIENCEDAILY_SCIENCE_FEED.id} reason=TimeoutError"
    ]


async def test_load_feed_stops_reading_when_stream_exceeds_size_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Поток RSS перестают читать сразу после превышения лимита в 512 КиБ."""

    class OversizedFeed(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"<rss><channel>" + b" " * (256 * 1024)
            yield b" " * (256 * 1024)
            raise AssertionError("Feed was read past the size limit")

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=OversizedFeed())

    caplog.set_level("WARNING", logger="app.api.news.rss")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await load_feed(client, SCIENCEDAILY_SCIENCE_FEED) is None

    assert caplog.messages == [
        f"News feed unavailable: feed={SCIENCEDAILY_SCIENCE_FEED.id} "
        "reason=Feed size limit exceeded"
    ]


async def test_load_feed_does_not_log_raw_transport_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Логируется только тип транспортной ошибки без исходного диагностического текста."""

    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("Raw upstream diagnostic", request=request)

    caplog.set_level("WARNING", logger="app.api.news.rss")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await load_feed(client, SCIENCEDAILY_SCIENCE_FEED) is None

    assert caplog.messages == [
        f"News feed unavailable: feed={SCIENCEDAILY_SCIENCE_FEED.id} reason=ReadError"
    ]
    assert "Raw upstream diagnostic" not in caplog.text


def test_extract_snapshot_inserts_keeps_only_whitelisted_complete_statements() -> None:
    """Парсер дампа пропускает служебные строки и чужие таблицы, склеивает многострочные INSERT."""
    text = (
        "\\restrict token\n"
        "SET statement_timeout = 0;\n"
        "INSERT INTO public.profiles (id) VALUES ('profile');\n"
        "INSERT INTO public.news_articles (id) VALUES\n    ('article');\n"
        "INSERT INTO news_feed_statuses (feed_id) VALUES ('feed');\n"
        "INSERT INTO public.news_articles (id) VALUES ('unfinished')\n"
    )

    statements = extract_snapshot_inserts(text)

    assert [table for table, _ in statements] == ["news_articles", "news_feed_statuses"]
    assert statements[0][1].startswith("INSERT INTO public.news_articles")
