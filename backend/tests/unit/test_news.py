import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from xml.sax.saxutils import escape

import httpx
import pytest
import pytest_asyncio

from app.api.news import rss
from app.api.news.feeds import (
    NASA_TECHNOLOGY_FEED,
    SCIENCEDAILY_SCIENCE_FEED,
    SCIENCEDAILY_TECHNOLOGY_FEED,
)
from app.api.news.schemas import FeedStatus
from app.main import create_app

_SCIENCE = "https://www.sciencedaily.com/rss/top/science.xml"
_HEALTH = "https://www.sciencedaily.com/rss/top/health.xml"
_TECHNOLOGY = "https://www.sciencedaily.com/rss/top/technology.xml"
_ENVIRONMENT = "https://www.sciencedaily.com/rss/top/environment.xml"
_SOCIETY = "https://www.sciencedaily.com/rss/top/society.xml"
_NASA = "https://www.nasa.gov/technology/feed/"
_SCIENCEDAILY_RELEASES = "https://www.sciencedaily.com/releases/"


def _feed_statuses(
    *,
    science: FeedStatus = FeedStatus.OK,
    health: FeedStatus = FeedStatus.OK,
    technology: FeedStatus = FeedStatus.OK,
    environment: FeedStatus = FeedStatus.OK,
    society: FeedStatus = FeedStatus.OK,
    nasa: FeedStatus = FeedStatus.OK,
) -> list[dict[str, str]]:
    return [
        *(
            {
                "id": f"sciencedaily-{rss_categories}",
                "source": "Science Daily",
                "rss_category": rss_categories,
                "status": status.value,
            }
            for rss_categories, status in (
                ("science", science),
                ("health", health),
                ("technology", technology),
                ("environment", environment),
                ("society", society),
            )
        ),
        {
            "id": NASA_TECHNOLOGY_FEED.id,
            "source": "NASA",
            "rss_category": "technology",
            "status": nasa.value,
        },
    ]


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


def _make_rss_response_handler(
    rss_responses_by_url: dict[str, httpx.Response],
) -> Callable[[httpx.Request], httpx.Response]:
    def respond_with_rss(request: httpx.Request) -> httpx.Response:
        response_template = rss_responses_by_url[str(request.url)]
        # HTTPX меняет объект ответа, поэтому каждому запросу нужен свой экземпляр.
        return httpx.Response(
            response_template.status_code,
            content=response_template.content,
            headers=response_template.headers,
        )

    return respond_with_rss


type RssRequestHandler = (
    Callable[[httpx.Request], httpx.Response]
    | Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
)


type StubRss = Callable[[RssRequestHandler], None]


@pytest.fixture
def stub_rss(monkeypatch: pytest.MonkeyPatch) -> StubRss:
    rss_transport: httpx.MockTransport | None = None

    async def intercept_rss_request(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        assert rss_transport is not None, "RSS request without a stub"
        assert request.method == "GET"
        assert str(request.url) in {_SCIENCE, _HEALTH, _TECHNOLOGY, _ENVIRONMENT, _SOCIETY, _NASA}
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        return await rss_transport.handle_async_request(request)

    def install_rss_handler(rss_handler: RssRequestHandler) -> None:
        nonlocal rss_transport
        rss_transport = httpx.MockTransport(rss_handler)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", intercept_rss_request)
    return install_rss_handler


@pytest_asyncio.fixture
async def news_api_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver"
    ) as client:
        yield client


async def test_news_loads_all_fixed_feeds_concurrently_and_merges_duplicates(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss
) -> None:
    """Проверяет параллельную загрузку и формат ответа с объединённой статьёй.

    Заглушки не отвечают, пока не начнутся все шесть запросов: последовательная загрузка
    не пройдёт этот барьер. Одна ссылка есть в трёх лентах ScienceDaily; в ответе `200`
    без кэширования статья должна появиться один раз со всеми рубриками. Проверяем также
    порядок по свежести, перевод дат в UTC и сохранение спецсимволов в заголовке.
    """
    shared = _rss_item_xml("Research & <example>")
    newer = _rss_item_xml(
        "Newer story", f"{_SCIENCEDAILY_RELEASES}new.htm", "Sat, 12 Dec 2026 15:10:49 +0000"
    )
    nasa = _rss_item_xml(
        "NASA research",
        "https://www.nasa.gov/technology/sample/",
        "Sat, 12 Dec 2026 14:10:49 +0000",
    )
    rss_xml_by_url = {
        _SCIENCE: _rss_feed_xml(shared),
        _HEALTH: _rss_feed_xml(shared, newer),
        _TECHNOLOGY: _rss_feed_xml(),
        _ENVIRONMENT: _rss_feed_xml(shared),
        _SOCIETY: _rss_feed_xml(),
        _NASA: _rss_feed_xml(nasa),
    }
    seen: set[str] = set()
    all_started = asyncio.Event()

    async def rss_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert url not in seen
        seen.add(url)
        if seen == rss_xml_by_url.keys():
            all_started.set()
        await all_started.wait()
        return httpx.Response(200, content=rss_xml_by_url[url])

    stub_rss(rss_handler)
    async with asyncio.timeout(2):
        api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert api_response.headers["Cache-Control"] == "no-store"
    assert api_response.json() == {
        "items": [
            {
                "title": "Newer story",
                "url": f"{_SCIENCEDAILY_RELEASES}new.htm",
                "source": "Science Daily",
                "published_at": "2026-12-12T15:10:49Z",
                "rss_categories": ["health"],
            },
            {
                "title": "NASA research",
                "url": "https://www.nasa.gov/technology/sample/",
                "source": "NASA",
                "published_at": "2026-12-12T14:10:49Z",
                "rss_categories": ["technology"],
            },
            {
                "title": "Research & <example>",
                "url": f"{_SCIENCEDAILY_RELEASES}sample.htm",
                "source": "Science Daily",
                "published_at": "2026-12-12T13:10:49Z",
                "rss_categories": ["science", "health", "environment"],
            },
        ],
        "feeds": _feed_statuses(),
    }


@pytest.mark.parametrize("view", [None, "recent"], ids=["default", "explicit-recent"])
async def test_news_sorts_before_limiting_and_does_not_count_duplicates(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, view: str | None
) -> None:
    """Обычная выдача содержит 20 самых свежих уникальных статей.

    В двух лентах 22 уникальные статьи, а статьи 17 и 18 встречаются в обеих.
    Ожидаем порядок от `Story 21` до `Story 2` и при явном `view=recent`, и без параметра.
    Если применить лимит до сортировки, можно потерять свежие статьи из второй ленты;
    если до объединения дублей, повторы займут места уникальных статей.
    """
    items = [
        _rss_item_xml(
            f"Story {i}",
            f"{_SCIENCEDAILY_RELEASES}{i}.htm",
            f"Sat, 12 Dec 2026 08:{i:02d}:00 +0000",
        )
        for i in range(22)
    ]
    rss_responses_by_url = {
        _SCIENCE: httpx.Response(200, content=_rss_feed_xml(*items[:19])),
        _HEALTH: httpx.Response(200, content=_rss_feed_xml(*items[17:])),
        _TECHNOLOGY: httpx.Response(200, content=_rss_feed_xml()),
        _ENVIRONMENT: httpx.Response(200, content=_rss_feed_xml()),
        _SOCIETY: httpx.Response(200, content=_rss_feed_xml()),
        _NASA: httpx.Response(200, content=_rss_feed_xml()),
    }

    rss_handler = _make_rss_response_handler(rss_responses_by_url)
    stub_rss(rss_handler)
    api_response = await news_api_client.get(
        "/api/news", params={"view": view} if view is not None else None
    )

    assert api_response.status_code == 200
    assert [item["title"] for item in api_response.json()["items"]] == [
        f"Story {i}" for i in range(21, 1, -1)
    ]


async def test_news_candidates_keep_older_feeds_and_limit_unique_items_per_feed(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss
) -> None:
    """Режим кандидатов сохраняет до 20 уникальных статей из каждой ленты.

    В каждой ленте есть 21 уникальная статья, причём все статьи NASA старше остальных.
    Ожидаем 120 кандидатов с NASA, тогда как обычный топ-20 содержит только статьи «Науки».
    Повтор внутри «Науки» не должен занять место, а старая копия из «Здоровья» за пределами
    её топ-20 всё равно добавляет свою рубрику к общей статье.
    """

    def make_feed_items(label: str, url_prefix: str, hour: int) -> list[str]:
        return [
            _rss_item_xml(
                f"{label} {i}",
                f"{url_prefix}{i}",
                f"Sat, 12 Dec 2026 {hour:02d}:{i:02d}:00 +0000",
            )
            for i in range(21)
        ]

    science_items = make_feed_items("Science", f"{_SCIENCEDAILY_RELEASES}science-", 10)
    health_items = make_feed_items("Health", f"{_SCIENCEDAILY_RELEASES}health-", 9)
    tech_items = make_feed_items("Technology", f"{_SCIENCEDAILY_RELEASES}tech-", 8)
    environment_items = make_feed_items("Environment", f"{_SCIENCEDAILY_RELEASES}env-", 7)
    society_items = make_feed_items("Society", f"{_SCIENCEDAILY_RELEASES}soc-", 6)
    nasa_items = make_feed_items("NASA", "https://www.nasa.gov/technology/", 4)
    repeated_science_item = science_items[-1]
    older_health_copy = _rss_item_xml(
        "Older copy", f"{_SCIENCEDAILY_RELEASES}science-20", "Sat, 12 Dec 2026 07:00:00 +0000"
    )
    rss_responses_by_url = {
        _SCIENCE: httpx.Response(200, content=_rss_feed_xml(repeated_science_item, *science_items)),
        _HEALTH: httpx.Response(200, content=_rss_feed_xml(older_health_copy, *health_items)),
        _TECHNOLOGY: httpx.Response(200, content=_rss_feed_xml(*tech_items)),
        _ENVIRONMENT: httpx.Response(200, content=_rss_feed_xml(*environment_items)),
        _SOCIETY: httpx.Response(200, content=_rss_feed_xml(*society_items)),
        _NASA: httpx.Response(200, content=_rss_feed_xml(*nasa_items)),
    }
    respond_with_rss = _make_rss_response_handler(rss_responses_by_url)
    fetched_urls: list[str] = []

    def rss_handler(request: httpx.Request) -> httpx.Response:
        fetched_urls.append(str(request.url))
        return respond_with_rss(request)

    stub_rss(rss_handler)
    candidates_response = await news_api_client.get("/api/news", params={"view": "candidates"})

    assert candidates_response.status_code == 200
    assert candidates_response.headers["Cache-Control"] == "no-store"
    assert sorted(fetched_urls) == sorted(rss_responses_by_url)
    payload = candidates_response.json()
    assert payload["feeds"] == _feed_statuses()
    candidate_items = payload["items"]
    assert [item["title"] for item in candidate_items] == [
        f"{label} {i}"
        for label in ("Science", "Health", "Technology", "Environment", "Society", "NASA")
        for i in range(20, 0, -1)
    ]
    assert candidate_items[0]["rss_categories"] == ["science", "health"]

    recent_response = await news_api_client.get("/api/news")

    assert recent_response.status_code == 200
    assert recent_response.json()["items"] == candidate_items[:20]


async def test_news_rejects_an_unknown_view_without_fetching_feeds(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss
) -> None:
    """Неизвестный `view` даёт `422` с указанием query-параметра ещё до загрузки RSS."""

    def unexpected_fetch(_: httpx.Request) -> httpx.Response:
        raise AssertionError("Invalid query triggered a feed fetch")

    stub_rss(unexpected_fetch)
    api_response = await news_api_client.get("/api/news", params={"view": "invalid"})

    assert api_response.status_code == 422
    [error] = api_response.json()["detail"]
    assert error["loc"] == ["query", "view"]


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
async def test_news_skips_invalid_records_without_marking_the_feed_unavailable(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, invalid_item: str
) -> None:
    """Плохая запись не должна сделать недоступной всю ленту.

    После невалидной записи в том же XML идёт корректная статья. Ожидаем `200`, все
    ленты со статусом `ok` и только корректную статью в выдаче.
    """
    rss_responses_by_url = {
        _SCIENCE: httpx.Response(200, content=_rss_feed_xml(invalid_item, _rss_item_xml())),
        _HEALTH: httpx.Response(200, content=_rss_feed_xml()),
        _TECHNOLOGY: httpx.Response(200, content=_rss_feed_xml()),
        _ENVIRONMENT: httpx.Response(200, content=_rss_feed_xml()),
        _SOCIETY: httpx.Response(200, content=_rss_feed_xml()),
        _NASA: httpx.Response(200, content=_rss_feed_xml()),
    }

    rss_handler = _make_rss_response_handler(rss_responses_by_url)
    stub_rss(rss_handler)
    api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert api_response.json()["feeds"] == _feed_statuses()
    assert [item["title"] for item in api_response.json()["items"]] == ["Sample research"]


@pytest.mark.parametrize("view", [None, "candidates"], ids=["default", "candidates"])
async def test_news_empty_feeds_are_not_errors(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, view: str | None
) -> None:
    """Валидные RSS без записей дают `200`, пустой список и статусы `ok` в обоих режимах."""
    stub_rss(lambda _: httpx.Response(200, content=_rss_feed_xml()))
    api_response = await news_api_client.get(
        "/api/news", params={"view": view} if view is not None else None
    )

    assert api_response.status_code == 200
    assert api_response.json() == {"items": [], "feeds": _feed_statuses()}


@pytest.mark.parametrize("view", [None, "candidates"], ids=["default", "candidates"])
async def test_news_accepts_only_nasa_article_hosts_when_only_nasa_is_available(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, view: str | None
) -> None:
    """При недоступности ScienceDaily API отдаёт только статьи с разрешённых хостов NASA.

    В RSS NASA есть две допустимые ссылки, ссылка на ScienceDaily и похожий хост с
    префиксом `science.nasa.gov`. Последние две должны быть отброшены в обоих режимах:
    проверка относится к конкретной ленте и сравнивает хост целиком. Ожидаем `200`, две
    статьи NASA и статусы `unavailable` у всех лент ScienceDaily.
    """
    nasa_rss_xml = _rss_feed_xml(
        _rss_item_xml("Main NASA site", "https://www.nasa.gov/missions/example/"),
        _rss_item_xml("NASA Science site", "https://science.nasa.gov/earth/example/"),
        _rss_item_xml("Different provider", f"{_SCIENCEDAILY_RELEASES}foreign.htm"),
        _rss_item_xml("Lookalike host", "https://science.nasa.gov.example.invalid/earth/example/"),
    )

    rss_responses_by_url = {
        _SCIENCE: httpx.Response(502),
        _HEALTH: httpx.Response(502),
        _TECHNOLOGY: httpx.Response(502),
        _ENVIRONMENT: httpx.Response(502),
        _SOCIETY: httpx.Response(502),
        _NASA: httpx.Response(200, content=nasa_rss_xml),
    }

    rss_handler = _make_rss_response_handler(rss_responses_by_url)
    stub_rss(rss_handler)
    api_response = await news_api_client.get(
        "/api/news", params={"view": view} if view is not None else None
    )

    assert api_response.status_code == 200
    assert api_response.json()["feeds"] == _feed_statuses(
        science=FeedStatus.UNAVAILABLE,
        health=FeedStatus.UNAVAILABLE,
        technology=FeedStatus.UNAVAILABLE,
        environment=FeedStatus.UNAVAILABLE,
        society=FeedStatus.UNAVAILABLE,
    )
    assert [(item["title"], item["source"]) for item in api_response.json()["items"]] == [
        ("Main NASA site", "NASA"),
        ("NASA Science site", "NASA"),
    ]


async def test_news_keeps_separate_statuses_for_two_feeds_with_the_same_rss_category(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss
) -> None:
    """Две ленты одной рубрики сохраняют независимые статусы.

    ScienceDaily и NASA используют рубрику «Технологии». Имитируем сбой NASA. Ожидаем `200`
    и две записи с разными ID: `ok` для доступной ленты, `unavailable` для недоступной.
    """
    rss_responses_by_url = {
        _SCIENCE: httpx.Response(200, content=_rss_feed_xml()),
        _HEALTH: httpx.Response(200, content=_rss_feed_xml()),
        _TECHNOLOGY: httpx.Response(200, content=_rss_feed_xml()),
        _ENVIRONMENT: httpx.Response(200, content=_rss_feed_xml()),
        _SOCIETY: httpx.Response(200, content=_rss_feed_xml()),
        _NASA: httpx.Response(502),
    }

    rss_handler = _make_rss_response_handler(rss_responses_by_url)
    stub_rss(rss_handler)
    api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert [
        (feed["id"], feed["status"])
        for feed in api_response.json()["feeds"]
        if feed["rss_category"] == "technology"
    ] == [
        (SCIENCEDAILY_TECHNOLOGY_FEED.id, FeedStatus.OK.value),
        (NASA_TECHNOLOGY_FEED.id, FeedStatus.UNAVAILABLE.value),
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
async def test_news_still_serves_the_other_feed_when_one_fails(
    news_api_client: httpx.AsyncClient,
    stub_rss: StubRss,
    status: int,
    body: bytes,
    headers: dict[str, str] | None,
) -> None:
    """Сбой одной RSS-ленты не убирает новости из остальных.

    Варианты проверяют ошибки HTTP и непригодные ответы RSS. Лента «Здоровье» отдаёт
    статью, NASA — валидную пустую ленту. Ожидаем `200`, статус `unavailable` только
    у ленты «Наука» и сохранение статьи из «Здоровья».
    """
    rss_responses_by_url = {
        _SCIENCE: httpx.Response(status, content=body, headers=headers),
        _HEALTH: httpx.Response(200, content=_rss_feed_xml(_rss_item_xml())),
        _TECHNOLOGY: httpx.Response(200, content=_rss_feed_xml()),
        _ENVIRONMENT: httpx.Response(200, content=_rss_feed_xml()),
        _SOCIETY: httpx.Response(200, content=_rss_feed_xml()),
        _NASA: httpx.Response(200, content=_rss_feed_xml()),
    }

    rss_handler = _make_rss_response_handler(rss_responses_by_url)
    stub_rss(rss_handler)
    api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert api_response.json()["feeds"] == _feed_statuses(science=FeedStatus.UNAVAILABLE)
    assert [item["rss_categories"] for item in api_response.json()["items"]] == [["health"]]


async def test_news_reports_a_timeout_without_discarding_the_working_feed(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, monkeypatch: pytest.MonkeyPatch
) -> None:
    """По тайм-ауту зависший запрос отменяется, а доступные новости остаются в ответе.

    Заглушка «Науки» ждёт без ответа и отмечает завершение через `finally`. Ожидаем сигнал
    отмены, `200` со статьёй из «Здоровья» и статус `unavailable` только у зависшей ленты.
    """
    monkeypatch.setattr(rss, "FEED_TIMEOUT_SECONDS", 0.05)
    cancelled = asyncio.Event()

    async def rss_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _SCIENCE:
            try:
                await asyncio.Future[None]()
            finally:
                cancelled.set()
        if str(request.url) != _HEALTH:
            return httpx.Response(200, content=_rss_feed_xml())
        return httpx.Response(200, content=_rss_feed_xml(_rss_item_xml()))

    stub_rss(rss_handler)
    async with asyncio.timeout(2):
        api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert cancelled.is_set()
    assert api_response.json()["feeds"] == _feed_statuses(science=FeedStatus.UNAVAILABLE)
    assert [item["rss_categories"] for item in api_response.json()["items"]] == [["health"]]


async def test_news_stops_reading_when_a_stream_exceeds_the_size_limit(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, caplog: pytest.LogCaptureFixture
) -> None:
    """Поток RSS прекращают читать сразу после превышения лимита в 512 КиБ.

    Первые два фрагмента уже превышают лимит; чтение третьего роняет тест. Так проверяем,
    что размер контролируется во время чтения, а не после загрузки. Ожидаем `200` с пустой
    выдачей, статус `unavailable` для большой ленты и фиксированную причину в логе.
    """

    class OversizedFeed(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"<rss><channel>" + b" " * (256 * 1024)
            yield b" " * (256 * 1024)
            raise AssertionError("Feed was read past the size limit")

    def rss_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _SCIENCE:
            return httpx.Response(200, stream=OversizedFeed())
        return httpx.Response(200, content=_rss_feed_xml())

    stub_rss(rss_handler)
    api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert api_response.json() == {
        "items": [],
        "feeds": _feed_statuses(science=FeedStatus.UNAVAILABLE),
    }
    assert caplog.messages == [
        f"News feed unavailable: feed={SCIENCEDAILY_SCIENCE_FEED.id} "
        "reason=Feed size limit exceeded"
    ]


async def test_news_does_not_log_raw_transport_errors(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, caplog: pytest.LogCaptureFixture
) -> None:
    """Текст ошибки RSS-транспорта не попадает в лог.

    Подставляем `ReadError` с узнаваемым текстом. Остальные ленты пусты, но доступны,
    поэтому ожидаем `200`, статус `unavailable` только для сломанной ленты и запись
    с типом исключения вместо исходного текста.
    """

    def rss_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == _SCIENCE:
            raise httpx.ReadError("Raw upstream diagnostic", request=request)
        return httpx.Response(200, content=_rss_feed_xml())

    stub_rss(rss_handler)
    api_response = await news_api_client.get("/api/news")

    assert api_response.status_code == 200
    assert api_response.json() == {
        "items": [],
        "feeds": _feed_statuses(science=FeedStatus.UNAVAILABLE),
    }
    assert caplog.messages == [
        f"News feed unavailable: feed={SCIENCEDAILY_SCIENCE_FEED.id} reason=ReadError"
    ]


@pytest.mark.parametrize("view", [None, "candidates"], ids=["default", "candidates"])
async def test_news_reports_503_if_all_feeds_fail(
    news_api_client: httpx.AsyncClient, stub_rss: StubRss, view: str | None
) -> None:
    """При отказе всех лент оба режима дают `503`, пустую выдачу и статусы `unavailable`.

    Заглушки возвращают диагностический текст, но клиент должен получить только поля
    контракта новостей, без деталей внешней ошибки.
    """
    stub_rss(lambda _: httpx.Response(503, content=b"Upstream detail"))
    api_response = await news_api_client.get(
        "/api/news", params={"view": view} if view is not None else None
    )

    assert api_response.status_code == 503
    assert api_response.json() == {
        "items": [],
        "feeds": _feed_statuses(
            science=FeedStatus.UNAVAILABLE,
            health=FeedStatus.UNAVAILABLE,
            technology=FeedStatus.UNAVAILABLE,
            environment=FeedStatus.UNAVAILABLE,
            society=FeedStatus.UNAVAILABLE,
            nasa=FeedStatus.UNAVAILABLE,
        ),
    }


async def test_news_documents_the_same_response_schema_for_200_and_503(
    news_api_client: httpx.AsyncClient,
) -> None:
    """OpenAPI описывает режимы выдачи, валидацию и статусы лент.

    Ожидаем необязательный `view` с умолчанием `recent`, описание ответа `422` и одну
    схему `NewsRead` для `200` и `503`, чтобы клиенты могли читать статусы лент при сбое.
    """
    schema = (await news_api_client.get("/openapi.json")).json()

    operation = schema["paths"]["/api/news"]["get"]
    [view] = operation["parameters"]
    assert (view["name"], view["in"], view["required"]) == ("view", "query", False)
    assert view["schema"]["default"] == "recent"
    assert schema["components"]["schemas"]["NewsView"]["enum"] == ["recent", "candidates"]
    assert set(operation["responses"]) == {"200", "422", "503"}
    assert operation["responses"]["503"]["description"] == "Ни одна новостная лента недоступна"
    for status in ("200", "503"):
        assert operation["responses"][status]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/NewsRead"
        }
    # Фиксируем публичные строки независимо от значений Python-перечисления.
    assert schema["components"]["schemas"]["FeedStatus"]["enum"] == ["ok", "unavailable"]
