from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.guest_session.dependencies import GUEST_SESSION_COOKIE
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
from app.api.news.schemas import FeedStatus, NewsRatingValue
from app.config.base import ApiSettings, Settings
from app.db.models import NewsArticle, NewsArticleFeed, NewsFeedStatus
from app.main import create_app
from app.news_topics import NewsTopic

_DEFAULT_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)
_NEWS_PATH = "/api/news"
_ORIGIN = "https://testserver"
_EMPTY_ADAPTATION: dict[str, object] = {"weights": [], "ratings_count": 0}

type OpenClient = Callable[..., Awaitable[httpx.AsyncClient]]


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
    clean_feed_statuses: None,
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
    science = _article(science_url, title="Science without topics", news_topics=[])
    shared = _article(
        shared_url,
        title="Shared story",
        published_at=datetime(2026, 12, 12, 9, tzinfo=UTC),
        news_topics=[NewsTopic.ENERGY, NewsTopic.AI_AND_COMPUTING],
    )
    nasa = _article(
        nasa_url,
        title="NASA story",
        source="NASA",
        published_at=datetime(2026, 12, 12, 10, tzinfo=UTC),
    )
    unlinked = _article(
        unlinked_url, title="Old unlinked", published_at=datetime(2026, 12, 12, 11, tzinfo=UTC)
    )
    await _store_news(
        session_factory,
        article_urls,
        [
            (science, {SCIENCEDAILY_SCIENCE_FEED.id}),
            (
                shared,
                {
                    SCIENCEDAILY_ENVIRONMENT_FEED.id,
                    SCIENCEDAILY_HEALTH_FEED.id,
                    SCIENCEDAILY_SCIENCE_FEED.id,
                },
            ),
            (nasa, {NASA_TECHNOLOGY_FEED.id, SCIENCEDAILY_TECHNOLOGY_FEED.id}),
            (unlinked, set()),
        ],
        statuses=statuses,
    )

    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "items": [
            {
                "id": str(nasa.id),
                "title": "NASA story",
                "url": nasa_url,
                "source": "NASA",
                "published_at": "2026-12-12T10:00:00Z",
                "rss_categories": [RssCategory.TECHNOLOGY.value],
                "topics": None,
                "rating": None,
                "reasons": [],
            },
            {
                "id": str(shared.id),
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
                "rating": None,
                "reasons": [],
            },
            {
                "id": str(science.id),
                "title": "Science without topics",
                "url": science_url,
                "source": "Science Daily",
                "published_at": "2026-12-12T08:00:00Z",
                "rss_categories": [RssCategory.SCIENCE.value],
                "topics": [],
                "rating": None,
                "reasons": [],
            },
        ],
        "feeds": _expected_feeds(health=FeedStatus.UNAVAILABLE, nasa=FeedStatus.UNAVAILABLE),
        "adaptation": _EMPTY_ADAPTATION,
    }


async def test_news_returns_articles_when_all_feed_statuses_are_unavailable(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Отсутствие статусов всех лент не скрывает сохранённые статьи и не даёт 503."""
    url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
    article = _article(url, news_topics=None)
    await _store_news(
        session_factory,
        article_urls,
        [(article, {SCIENCEDAILY_SCIENCE_FEED.id})],
    )

    response = await news_client.get(_NEWS_PATH)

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
            "id": str(article.id),
            "title": "Sample",
            "url": url,
            "source": "Science Daily",
            "published_at": "2026-12-12T08:00:00Z",
            "rss_categories": [RssCategory.SCIENCE.value],
            "topics": None,
            "rating": None,
            "reasons": [],
        }
    ]


async def test_news_returns_empty_items_without_stored_articles(
    news_client: httpx.AsyncClient,
) -> None:
    """Пустая БД и отсутствие статусов дают 200 с пустой выдачей и всеми unavailable."""
    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "adaptation": _EMPTY_ADAPTATION,
        "feeds": _expected_feeds(
            science=FeedStatus.UNAVAILABLE,
            health=FeedStatus.UNAVAILABLE,
            technology=FeedStatus.UNAVAILABLE,
            environment=FeedStatus.UNAVAILABLE,
            society=FeedStatus.UNAVAILABLE,
            nasa=FeedStatus.UNAVAILABLE,
        ),
    }


async def test_news_returns_20_newest_unique_candidates(
    news_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Кандидаты берут 20 свежих статей ленты; связи с двумя лентами не дублируют статью."""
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

    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert [item["title"] for item in response.json()["items"]] == [
        f"{label} {index}" for _, label, _ in feed_specs for index in range(20, 0, -1)
    ]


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

    response = await news_client.get(_NEWS_PATH)

    assert response.status_code == 200
    items = response.json()["items"]
    titles = {item["title"] for item in items}
    assert len(items) == 21
    assert "Shared candidate" in titles
    assert "Health 1" not in titles
    assert "Health 21" in titles
    shared = next(item for item in items if item["title"] == "Shared candidate")
    assert shared["rss_categories"] == [
        RssCategory.HEALTH.value,
        RssCategory.ENVIRONMENT.value,
    ]


@dataclass(frozen=True, slots=True)
class _PersonalizationScenario:
    owner: httpx.AsyncClient
    other: httpx.AsyncClient
    without_profile: httpx.AsyncClient
    invalid_cookie: httpx.AsyncClient
    energy: NewsArticle
    education: NewsArticle
    neutral: NewsArticle
    health: NewsArticle


async def _save_profile(client: httpx.AsyncClient, interests: list[NewsTopic]) -> None:
    saved = await client.put(
        "/api/profile", json={"birth_date": "2000-06-15", "interests": interests}
    )
    assert saved.status_code == 201


async def _rate_article(
    client: httpx.AsyncClient, article: NewsArticle, value: NewsRatingValue
) -> None:
    rated = await client.put(
        f"{_NEWS_PATH}/{article.id}/rating", json={"value": value}, headers={"Origin": _ORIGIN}
    )
    assert rated.status_code == 204


async def _seed_personalization(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> _PersonalizationScenario:
    """Создаёт профили, статьи и отметки для сценариев персонализированной выдачи."""
    owner = await new_client(start_session=True)
    other = await new_client(start_session=True)
    without_profile = await new_client(start_session=True)
    invalid_cookie = await new_client()
    invalid_cookie.cookies.set(GUEST_SESSION_COOKIE, "invalid")
    await _save_profile(owner, [NewsTopic.EDUCATION])
    await _save_profile(other, [])

    base_url = f"https://www.sciencedaily.com/releases/{uuid4().hex}"
    energy = _article(f"{base_url}-energy", news_topics=[NewsTopic.ENERGY, NewsTopic.EDUCATION])
    education = _article(
        f"{base_url}-education",
        published_at=datetime(2026, 12, 12, 9, tzinfo=UTC),
        news_topics=[NewsTopic.EDUCATION],
    )
    neutral = _article(f"{base_url}-neutral", published_at=datetime(2026, 12, 12, 10, tzinfo=UTC))
    health = _article(
        f"{base_url}-health",
        published_at=datetime(2026, 12, 12, 11, tzinfo=UTC),
        news_topics=[NewsTopic.HEALTH_MEDICINE_AND_NUTRITION],
    )
    hidden = _article(f"{base_url}-hidden", news_topics=[NewsTopic.ENERGY])
    entries = [
        (article, {SCIENCEDAILY_SCIENCE_FEED.id})
        for article in (energy, education, neutral, health)
    ]
    entries.append((hidden, set()))
    await _store_news(session_factory, article_urls, entries)
    await _rate_article(owner, energy, NewsRatingValue.INTERESTING)
    await _rate_article(owner, hidden, NewsRatingValue.INTERESTING)
    await _rate_article(owner, health, NewsRatingValue.NOT_INTERESTING)
    await _rate_article(other, energy, NewsRatingValue.NOT_INTERESTING)
    return _PersonalizationScenario(
        owner=owner,
        other=other,
        without_profile=without_profile,
        invalid_cookie=invalid_cookie,
        energy=energy,
        education=education,
        neutral=neutral,
        health=health,
    )


async def test_news_without_saved_profile_returns_fresh_order(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без сохранённого профиля и с невалидной cookie выдача не персонализируется."""
    scenario = await _seed_personalization(new_client, session_factory, article_urls)

    for client in (scenario.without_profile, scenario.invalid_cookie):
        response = await client.get(_NEWS_PATH)
        assert response.status_code == 200
        body = response.json()
        assert [item["id"] for item in body["items"]] == [
            str(article.id)
            for article in (scenario.health, scenario.neutral, scenario.education, scenario.energy)
        ]
        assert all(item["rating"] is None and item["reasons"] == [] for item in body["items"])
        assert body["adaptation"] == _EMPTY_ADAPTATION


async def test_news_personalizes_saved_profile(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Интересы и веса профиля меняют порядок, отметки, причины и сводку выдачи."""
    scenario = await _seed_personalization(new_client, session_factory, article_urls)

    response = await scenario.owner.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    items = body["items"]
    assert [item["id"] for item in items] == [
        str(article.id)
        for article in (scenario.energy, scenario.education, scenario.neutral, scenario.health)
    ]
    assert [item["rating"] for item in items] == [
        NewsRatingValue.INTERESTING,
        None,
        None,
        NewsRatingValue.NOT_INTERESTING,
    ]
    assert items[0]["reasons"] == [
        {"kind": "profile_interest", "topics": [NewsTopic.EDUCATION], "score": 2},
        {"kind": "positive_rating", "topics": [NewsTopic.ENERGY, NewsTopic.EDUCATION], "score": 3},
    ]
    assert items[3]["reasons"] == [
        {
            "kind": "negative_rating",
            "topics": [NewsTopic.HEALTH_MEDICINE_AND_NUTRITION],
            "score": -1,
        }
    ]
    assert body["adaptation"] == {
        "weights": [
            {"topic": NewsTopic.ENERGY, "weight": 2, "positive_count": 2, "negative_count": 0},
            {
                "topic": NewsTopic.HEALTH_MEDICINE_AND_NUTRITION,
                "weight": -1,
                "positive_count": 0,
                "negative_count": 1,
            },
            {"topic": NewsTopic.EDUCATION, "weight": 1, "positive_count": 1, "negative_count": 0},
        ],
        "ratings_count": 3,
    }


async def test_news_personalization_is_isolated_per_profile(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Отметки и веса другого профиля не попадают в персонализированную выдачу."""
    scenario = await _seed_personalization(new_client, session_factory, article_urls)

    response = await scenario.other.get(_NEWS_PATH)

    assert response.status_code == 200
    body = response.json()
    items = body["items"]
    assert [item["id"] for item in items] == [
        str(article.id)
        for article in (scenario.health, scenario.neutral, scenario.education, scenario.energy)
    ]
    assert [item["rating"] for item in items] == [
        None,
        None,
        None,
        NewsRatingValue.NOT_INTERESTING,
    ]
    assert items[3]["reasons"] == [
        {
            "kind": "negative_rating",
            "topics": [NewsTopic.ENERGY, NewsTopic.EDUCATION],
            "score": -2,
        }
    ]
    assert body["adaptation"] == {
        "weights": [
            {"topic": NewsTopic.ENERGY, "weight": -1, "positive_count": 0, "negative_count": 1},
            {"topic": NewsTopic.EDUCATION, "weight": -1, "positive_count": 0, "negative_count": 1},
        ],
        "ratings_count": 1,
    }


async def test_news_adaptation_includes_topic_with_mixed_ratings(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Тема со встречными отметками остаётся в адаптации с нулевым весом и обоими счётчиками."""
    scenario = await _seed_personalization(new_client, session_factory, article_urls)
    await _rate_article(scenario.owner, scenario.education, NewsRatingValue.NOT_INTERESTING)

    response = await scenario.owner.get(_NEWS_PATH)

    assert response.status_code == 200
    assert response.json()["adaptation"] == {
        "weights": [
            {"topic": NewsTopic.ENERGY, "weight": 2, "positive_count": 2, "negative_count": 0},
            {
                "topic": NewsTopic.HEALTH_MEDICINE_AND_NUTRITION,
                "weight": -1,
                "positive_count": 0,
                "negative_count": 1,
            },
            {"topic": NewsTopic.EDUCATION, "weight": 0, "positive_count": 1, "negative_count": 1},
        ],
        "ratings_count": 4,
    }


async def test_news_reset_clears_feedback_but_keeps_interests(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """После сброса остаются только причины по сохранённым интересам профиля."""
    scenario = await _seed_personalization(new_client, session_factory, article_urls)

    reset = await scenario.owner.delete(f"{_NEWS_PATH}/adaptation", headers={"Origin": _ORIGIN})

    assert reset.status_code == 204
    response = await scenario.owner.get(_NEWS_PATH)
    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [
        str(article.id)
        for article in (scenario.education, scenario.energy, scenario.health, scenario.neutral)
    ]
    interest_reason = {"kind": "profile_interest", "topics": [NewsTopic.EDUCATION], "score": 2}
    assert [item["reasons"] for item in body["items"]] == [
        [interest_reason],
        [interest_reason],
        [],
        [],
    ]
    assert all(item["rating"] is None for item in body["items"])
    assert body["adaptation"] == _EMPTY_ADAPTATION


async def test_news_openapi_documents_personalized_response(
    news_client: httpx.AsyncClient,
) -> None:
    """Персонализация добавляет поля ответа без обязательной cookie и новых статусов."""
    schema = (await news_client.get("/openapi.json")).json()

    operation = schema["paths"][_NEWS_PATH]["get"]
    assert "parameters" not in operation
    assert "NewsView" not in schema["components"]["schemas"]
    assert set(operation["responses"]) == {"200"}
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/NewsRead"
    }
    news_item = schema["components"]["schemas"]["NewsItem"]
    assert {"id", "topics", "rating", "reasons"} <= set(news_item["required"])
    assert news_item["properties"]["rating"]["anyOf"] == [
        {"$ref": "#/components/schemas/NewsRatingValue"},
        {"type": "null"},
    ]
    models = schema["components"]["schemas"]
    assert models["NewsRead"]["properties"]["adaptation"] == {
        "$ref": "#/components/schemas/NewsAdaptationRead"
    }
    assert set(models["NewsAdaptationRead"]["required"]) == {"weights", "ratings_count"}
    assert set(models["NewsTopicWeightRead"]["required"]) == {
        "topic",
        "weight",
        "positive_count",
        "negative_count",
    }
    assert models["NewsReasonKind"]["enum"] == [
        "profile_interest",
        "positive_rating",
        "negative_rating",
    ]
    assert schema["components"]["schemas"]["NewsTopic"]["enum"] == [
        topic.value for topic in NewsTopic
    ]
    assert schema["components"]["schemas"]["FeedStatus"]["enum"] == ["ok", "unavailable"]
