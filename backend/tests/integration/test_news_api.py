from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.feeds import (
    FEEDS,
    NASA_TECHNOLOGY_FEED,
    SCIENCEDAILY_ENVIRONMENT_FEED,
    SCIENCEDAILY_HEALTH_FEED,
    SCIENCEDAILY_SCIENCE_FEED,
    SCIENCEDAILY_SOCIETY_FEED,
    SCIENCEDAILY_TECHNOLOGY_FEED,
    RssCategory,
)
from app.api.news.schemas import FeedStatus
from app.config.base import ApiSettings, Settings
from app.db.models import NewsArticle, NewsArticleFeed, NewsFeedStatus
from app.main import create_app
from app.news_topics import NewsTopic

_DEFAULT_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)
_NEWS_PATH = "/api/news"


@pytest_asyncio.fixture
async def news_client(test_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Поднимает приложение с тестовой БД на время запроса без реального сервера."""
    settings = ApiSettings.model_validate(
        test_settings.model_dump()
        | {"guest_session_secret": SecretStr("synthetic-signing-key-for-integration-only")}
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="https://testserver") as client,
    ):
        yield client


@pytest_asyncio.fixture
async def article_urls(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[set[str]]:
    """Удаляет созданные тестом статьи со связями и все статусы лент после проверки."""
    urls: set[str] = set()
    try:
        yield urls
    finally:
        async with session_factory.begin() as session:
            if urls:
                await session.execute(delete(NewsArticle).where(NewsArticle.url.in_(urls)))
            await session.execute(delete(NewsFeedStatus))


def _expected_feeds(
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
                "id": feed.id,
                "source": "Science Daily",
                "rss_category": rss_category.value,
                "status": status.value,
            }
            for feed, rss_category, status in (
                (SCIENCEDAILY_SCIENCE_FEED, RssCategory.SCIENCE, science),
                (SCIENCEDAILY_HEALTH_FEED, RssCategory.HEALTH, health),
                (SCIENCEDAILY_TECHNOLOGY_FEED, RssCategory.TECHNOLOGY, technology),
                (SCIENCEDAILY_ENVIRONMENT_FEED, RssCategory.ENVIRONMENT, environment),
                (SCIENCEDAILY_SOCIETY_FEED, RssCategory.SOCIETY, society),
            )
        ),
        {
            "id": NASA_TECHNOLOGY_FEED.id,
            "source": "NASA",
            "rss_category": RssCategory.TECHNOLOGY.value,
            "status": nasa.value,
        },
    ]


def _article(
    url: str,
    *,
    title: str = "Sample",
    source: str = "Science Daily",
    published_at: datetime = _DEFAULT_PUBLISHED_AT,
    news_topics: list[NewsTopic] | None = None,
) -> NewsArticle:
    return NewsArticle(
        url=url,
        source=source,
        title=title,
        published_at=published_at,
        news_topics=None if news_topics is None else [topic.value for topic in news_topics],
    )


async def _store_news(
    sessions: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    entries: list[tuple[NewsArticle, set[str]]],
    *,
    statuses: dict[str, FeedStatus] | None = None,
) -> None:
    article_urls.update(article.url for article, _ in entries)
    async with sessions.begin() as session:
        for article, feed_ids in entries:
            session.add(article)
            await session.flush()
            if feed_ids:
                session.add_all(
                    [
                        NewsArticleFeed(article_id=article.id, feed_id=feed_id)
                        for feed_id in feed_ids
                    ]
                )
        for feed_id, status in (statuses or {}).items():
            session.add(
                NewsFeedStatus(
                    feed_id=feed_id,
                    status=status.value,
                    checked_at=datetime(2026, 12, 19, tzinfo=UTC),
                )
            )


async def test_news_reads_linked_articles_with_topics_categories_and_statuses(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """API отдаёт статьи из БД с темами и рубриками всех лент; старые без связей скрыты.

    Проверяем порядок рубрик по реестру, отсутствие дубля `technology`, `topics` как
    `null`/`[]`/список, явный статус `unavailable` и отсутствие строки статуса как
    `unavailable`. Статья без связей не попадает в выдачу, даже будучи самой свежей.
    """
    run_id = uuid4().hex
    releases = f"https://www.sciencedaily.com/releases/{run_id}"
    science_url = f"{releases}-science.htm"
    shared_url = f"{releases}-shared.htm"
    nasa_url = f"https://www.nasa.gov/technology/{run_id}/"
    unlinked_url = f"{releases}-unlinked.htm"
    statuses = {feed.id: FeedStatus.OK for feed in FEEDS}
    statuses[SCIENCEDAILY_HEALTH_FEED.id] = FeedStatus.UNAVAILABLE
    statuses.pop(NASA_TECHNOLOGY_FEED.id)
    await _store_news(
        session_factory,
        article_urls,
        [
            (
                _article(
                    science_url,
                    title="Science without topics",
                    published_at=datetime(2026, 12, 12, 8, tzinfo=UTC),
                    news_topics=[],
                ),
                {SCIENCEDAILY_SCIENCE_FEED.id},
            ),
            (
                _article(
                    shared_url,
                    title="Shared story",
                    published_at=datetime(2026, 12, 12, 9, tzinfo=UTC),
                    news_topics=[NewsTopic.ENERGY, NewsTopic.AI_AND_COMPUTING],
                ),
                {
                    SCIENCEDAILY_ENVIRONMENT_FEED.id,
                    SCIENCEDAILY_HEALTH_FEED.id,
                    SCIENCEDAILY_SCIENCE_FEED.id,
                },
            ),
            (
                _article(
                    nasa_url,
                    title="NASA story",
                    source="NASA",
                    published_at=datetime(2026, 12, 12, 10, tzinfo=UTC),
                    news_topics=None,
                ),
                {NASA_TECHNOLOGY_FEED.id, SCIENCEDAILY_TECHNOLOGY_FEED.id},
            ),
            (
                _article(
                    unlinked_url,
                    title="Old unlinked",
                    published_at=datetime(2026, 12, 12, 11, tzinfo=UTC),
                ),
                set(),
            ),
        ],
        statuses=statuses,
    )

    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "items": [
            {
                "title": "NASA story",
                "url": nasa_url,
                "source": "NASA",
                "published_at": "2026-12-12T10:00:00Z",
                "rss_categories": [RssCategory.TECHNOLOGY.value],
                "topics": None,
            },
            {
                "title": "Shared story",
                "url": shared_url,
                "source": "Science Daily",
                "published_at": "2026-12-12T09:00:00Z",
                "rss_categories": [
                    RssCategory.SCIENCE.value,
                    RssCategory.HEALTH.value,
                    RssCategory.ENVIRONMENT.value,
                ],
                "topics": [NewsTopic.ENERGY.value, NewsTopic.AI_AND_COMPUTING.value],
            },
            {
                "title": "Science without topics",
                "url": science_url,
                "source": "Science Daily",
                "published_at": "2026-12-12T08:00:00Z",
                "rss_categories": [RssCategory.SCIENCE.value],
                "topics": [],
            },
        ],
        "feeds": _expected_feeds(health=FeedStatus.UNAVAILABLE, nasa=FeedStatus.UNAVAILABLE),
    }


@pytest.mark.parametrize("view", [None, "candidates"], ids=["default", "candidates"])
async def test_news_returns_articles_when_all_feed_statuses_are_unavailable(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    view: str | None,
) -> None:
    """Отсутствие статусов всех лент не скрывает сохранённые статьи и не даёт 503."""
    url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
    await _store_news(
        session_factory,
        article_urls,
        [(_article(url, news_topics=None), {SCIENCEDAILY_SCIENCE_FEED.id})],
    )

    response = await news_client.get(
        _NEWS_PATH, params={"view": view} if view is not None else None
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["feeds"] == _expected_feeds(
        science=FeedStatus.UNAVAILABLE,
        health=FeedStatus.UNAVAILABLE,
        technology=FeedStatus.UNAVAILABLE,
        environment=FeedStatus.UNAVAILABLE,
        society=FeedStatus.UNAVAILABLE,
        nasa=FeedStatus.UNAVAILABLE,
    )
    assert body["items"] == [
        {
            "title": "Sample",
            "url": url,
            "source": "Science Daily",
            "published_at": "2026-12-12T08:00:00Z",
            "rss_categories": [RssCategory.SCIENCE.value],
            "topics": None,
        }
    ]


@pytest.mark.parametrize("view", [None, "candidates"], ids=["default", "candidates"])
async def test_news_returns_empty_items_without_stored_articles(
    news_client: httpx.AsyncClient, view: str | None
) -> None:
    """Пустая БД и отсутствие статусов дают 200 с пустой выдачей и всеми unavailable."""
    response = await news_client.get(
        _NEWS_PATH, params={"view": view} if view is not None else None
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "feeds": _expected_feeds(
            science=FeedStatus.UNAVAILABLE,
            health=FeedStatus.UNAVAILABLE,
            technology=FeedStatus.UNAVAILABLE,
            environment=FeedStatus.UNAVAILABLE,
            society=FeedStatus.UNAVAILABLE,
            nasa=FeedStatus.UNAVAILABLE,
        ),
    }


async def test_news_recent_returns_20_newest_unique_articles(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Режим recent берёт 20 самых свежих статей; связи с двумя лентами не дублируют статью."""
    run_id = uuid4().hex
    entries: list[tuple[NewsArticle, set[str]]] = []
    for index in range(22):
        feed_ids = {SCIENCEDAILY_SCIENCE_FEED.id}
        if index in (17, 18):
            feed_ids.add(SCIENCEDAILY_HEALTH_FEED.id)
        entries.append(
            (
                _article(
                    f"https://www.sciencedaily.com/releases/{run_id}-{index}.htm",
                    title=f"Story {index}",
                    published_at=datetime(2026, 12, 12, 8, index, tzinfo=UTC),
                ),
                feed_ids,
            )
        )
    await _store_news(session_factory, article_urls, entries)

    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["title"] for item in items] == [f"Story {index}" for index in range(21, 1, -1)]
    by_title = {item["title"]: item for item in items}
    assert by_title["Story 18"]["rss_categories"] == [
        RssCategory.SCIENCE.value,
        RssCategory.HEALTH.value,
    ]
    assert by_title["Story 17"]["rss_categories"] == [
        RssCategory.SCIENCE.value,
        RssCategory.HEALTH.value,
    ]


async def test_news_candidates_take_20_newest_articles_per_feed(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Кандидаты — до 20 свежих уникальных статей каждой ленты; старые отбрасываются."""
    run_id = uuid4().hex
    feed_specs = [
        (SCIENCEDAILY_SCIENCE_FEED.id, "Science", 10),
        (SCIENCEDAILY_HEALTH_FEED.id, "Health", 9),
        (SCIENCEDAILY_TECHNOLOGY_FEED.id, "Technology", 8),
        (SCIENCEDAILY_ENVIRONMENT_FEED.id, "Environment", 7),
        (SCIENCEDAILY_SOCIETY_FEED.id, "Society", 6),
        (NASA_TECHNOLOGY_FEED.id, "NASA", 4),
    ]
    entries: list[tuple[NewsArticle, set[str]]] = []
    for feed_id, label, hour in feed_specs:
        for index in range(21):
            entries.append(
                (
                    _article(
                        f"https://www.sciencedaily.com/releases/{run_id}-{label}-{index}.htm",
                        title=f"{label} {index}",
                        published_at=datetime(2026, 12, 12, hour, index, tzinfo=UTC),
                    ),
                    {feed_id},
                )
            )
    await _store_news(session_factory, article_urls, entries)

    candidates_response = await news_client.get(_NEWS_PATH, params={"view": "candidates"})
    recent_response = await news_client.get(_NEWS_PATH)

    assert candidates_response.status_code == 200
    assert candidates_response.headers["cache-control"] == "no-store"
    candidate_items = candidates_response.json()["items"]
    assert [item["title"] for item in candidate_items] == [
        f"{label} {index}" for _, label, _ in feed_specs for index in range(20, 0, -1)
    ]
    assert recent_response.status_code == 200
    assert recent_response.json()["items"] == candidate_items[:20]


async def test_news_candidates_include_category_of_feed_outside_its_top_20(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Рубрики кандидата собираются из всех его лент, даже если в одной он вне топ-20.

    Общая статья связана со «Здоровьем» и «Экологией» и попадает в кандидаты через
    «Экологию», где она единственная. В «Здоровье» есть 21 более свежая статья, поэтому
    там общая статья в топ-20 не входит, но её рубрика `health` всё равно должна быть.
    """
    run_id = uuid4().hex
    shared_url = f"https://www.sciencedaily.com/releases/{run_id}-shared.htm"
    entries: list[tuple[NewsArticle, set[str]]] = [
        (
            _article(
                shared_url,
                title="Shared candidate",
                published_at=datetime(2026, 12, 12, 5, tzinfo=UTC),
            ),
            {SCIENCEDAILY_HEALTH_FEED.id, SCIENCEDAILY_ENVIRONMENT_FEED.id},
        )
    ]
    for index in range(1, 22):
        entries.append(
            (
                _article(
                    f"https://www.sciencedaily.com/releases/{run_id}-health-{index}.htm",
                    title=f"Health {index}",
                    published_at=datetime(2026, 12, 12, 9, index, tzinfo=UTC),
                ),
                {SCIENCEDAILY_HEALTH_FEED.id},
            )
        )
    await _store_news(session_factory, article_urls, entries)

    response = await news_client.get(_NEWS_PATH, params={"view": "candidates"})

    assert response.status_code == 200
    items = response.json()["items"]
    titles = {item["title"] for item in items}
    assert "Shared candidate" in titles
    assert "Health 1" not in titles
    assert "Health 21" in titles
    shared = next(item for item in items if item["title"] == "Shared candidate")
    assert shared["rss_categories"] == [
        RssCategory.HEALTH.value,
        RssCategory.ENVIRONMENT.value,
    ]


async def test_news_rejects_an_unknown_view(news_client: httpx.AsyncClient) -> None:
    """Неизвестный `view` даёт `422` с указанием query-параметра."""
    response = await news_client.get(_NEWS_PATH, params={"view": "invalid"})

    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["query", "view"]


async def test_news_openapi_documents_topics_and_has_no_503(
    news_client: httpx.AsyncClient,
) -> None:
    """OpenAPI описывает `topics`, режимы выдачи и не содержит ответа `503`."""
    schema = (await news_client.get("/openapi.json")).json()

    operation = schema["paths"][_NEWS_PATH]["get"]
    [view] = operation["parameters"]
    assert (view["name"], view["in"], view["required"]) == ("view", "query", False)
    assert view["schema"]["default"] == "recent"
    assert schema["components"]["schemas"]["NewsView"]["enum"] == ["recent", "candidates"]
    assert set(operation["responses"]) == {"200", "422"}
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/NewsRead"
    }
    news_item = schema["components"]["schemas"]["NewsItem"]
    assert "topics" in news_item["properties"]
    assert "topics" in news_item["required"]
    assert schema["components"]["schemas"]["NewsTopic"]["enum"] == [
        topic.value for topic in NewsTopic
    ]
    assert schema["components"]["schemas"]["FeedStatus"]["enum"] == ["ok", "unavailable"]
