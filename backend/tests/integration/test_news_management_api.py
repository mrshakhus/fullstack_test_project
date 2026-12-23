import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news import service as news_service
from app.api.news.cloudflare import MAX_TITLE_BATCH_SIZE
from app.api.news.feeds import (
    FEEDS,
    NASA_TECHNOLOGY_FEED,
    SCIENCEDAILY_HEALTH_FEED,
    SCIENCEDAILY_SCIENCE_FEED,
)
from app.api.news.ingestion import NewsTopicAssignmentResult
from app.api.news.schemas import FeedStatus, NewsAssignTopicsState, NewsRatingValue
from app.config.base import ApiSettings, Settings
from app.db.models import (
    Habit,
    NewsArticle,
    NewsArticleFeed,
    NewsFeedStatus,
    NewsRating,
    NewsTopicWeight,
    Profile,
)
from app.main import create_app
from app.news_topics import NewsTopic

type OpenClient = Callable[[], Awaitable[httpx.AsyncClient]]

_ORIGIN = "https://testserver"
_SESSION_PATH = "/api/guest-session"
_PROFILE_PATH = "/api/profile"
_MANAGEMENT_ARTICLES_PATH = "/api/news/management/articles"
_LOAD_SNAPSHOT_PATH = "/api/news/management/load-snapshot"
_COLLECT_PATH = "/api/news/management/collect"
_ASSIGN_TOPICS_PATH = "/api/news/management/assign-topics"
_ASSIGN_TOPICS_STATUS_PATH = f"{_ASSIGN_TOPICS_PATH}/status"
_DEFAULT_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)


async def _start_profile(client: httpx.AsyncClient) -> None:
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    saved = await client.put(
        _PROFILE_PATH,
        json={"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY.value]},
    )
    assert saved.status_code == 201


async def _store_article_with_relations(
    sessions: async_sessionmaker[AsyncSession],
    urls: set[str],
) -> UUID:
    url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
    article = NewsArticle(
        url=url,
        source=SCIENCEDAILY_SCIENCE_FEED.source,
        title="Sample",
        published_at=_DEFAULT_PUBLISHED_AT,
        news_topics=[NewsTopic.ENERGY.value],
    )
    async with sessions.begin() as session:
        session.add(article)
        await session.flush()
        article_id = article.id
        session.add(NewsArticleFeed(article_id=article_id, feed_id=SCIENCEDAILY_SCIENCE_FEED.id))
        session.add(
            NewsFeedStatus(
                feed_id=SCIENCEDAILY_SCIENCE_FEED.id,
                status=FeedStatus.OK.value,
                checked_at=datetime(2026, 12, 19, tzinfo=UTC),
            )
        )
    urls.add(url)
    return article_id


async def _table_count(
    sessions: async_sessionmaker[AsyncSession],
    model: type[NewsArticle]
    | type[NewsArticleFeed]
    | type[NewsFeedStatus]
    | type[NewsRating]
    | type[NewsTopicWeight],
) -> int:
    async with sessions() as reader:
        result = await reader.execute(select(func.count()).select_from(model))
        return result.scalar_one()


async def _article_exists(sessions: async_sessionmaker[AsyncSession], article_id: UUID) -> bool:
    async with sessions() as reader:
        return (
            await reader.scalar(select(NewsArticle.id).where(NewsArticle.id == article_id))
            is not None
        )


def _write_snapshot(path: Path, urls: set[str]) -> tuple[UUID, UUID]:
    """Пишет минимальный дамп в формате pg_dump; возвращает ID статьи и игнорируемого профиля."""
    article_id = uuid4()
    ignored_profile_id = uuid4()
    url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
    urls.add(url)
    text = (
        "\\restrict token\n"
        "SET statement_timeout = 0;\n"
        "INSERT INTO public.profiles (id, birth_date, interests) "
        f"VALUES ('{ignored_profile_id}', '2000-01-01', '{{}}');\n"
        "INSERT INTO public.news_articles "
        "(rss_guid, url, source, title, published_at, created_at, news_topics, id) VALUES "
        f"('{url}', '{url}', '{SCIENCEDAILY_SCIENCE_FEED.source}', 'Sample snapshot', "
        f"'2026-12-12 08:00:00+00', '2026-12-21 00:00:00+00', "
        f"'{{{NewsTopic.ENERGY.value}}}', '{article_id}');\n"
        "INSERT INTO public.news_article_feeds (article_id, feed_id) VALUES "
        f"('{article_id}',\n '{SCIENCEDAILY_SCIENCE_FEED.id}');\n"
        "INSERT INTO public.news_feed_statuses (feed_id, status, checked_at) VALUES "
        f"('{SCIENCEDAILY_SCIENCE_FEED.id}', '{FeedStatus.OK.value}', '2026-12-19 00:00:00+00');\n"
    )
    path.write_text(text, encoding="utf-8")
    return article_id, ignored_profile_id


async def _start_session(client: httpx.AsyncClient) -> None:
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204


@pytest_asyncio.fixture
async def cloudflare_client(test_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Приложение с тестовыми (синтетическими) настройками Cloudflare."""
    settings = ApiSettings.model_validate(
        test_settings.model_dump()
        | {
            "guest_session_secret": SecretStr("synthetic-signing-key-for-integration-only"),
            "cloudflare_account_id": "test-account",
            "cloudflare_api_token": SecretStr("test-token"),
        }
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url=_ORIGIN) as client,
    ):
        yield client


async def _store_pending_articles(
    sessions: async_sessionmaker[AsyncSession],
    urls: set[str],
    count: int,
    *,
    published_at_offsets: list[timedelta] | None = None,
) -> list[UUID]:
    article_ids: list[UUID] = []
    for index in range(count):
        url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
        published_at = _DEFAULT_PUBLISHED_AT + (
            published_at_offsets[index] if published_at_offsets is not None else timedelta()
        )
        article = NewsArticle(
            url=url,
            source=SCIENCEDAILY_SCIENCE_FEED.source,
            title=f"Pending {index}",
            published_at=published_at,
            news_topics=None,
        )
        async with sessions.begin() as session:
            session.add(article)
            await session.flush()
            article_ids.append(article.id)
        urls.add(url)
    return article_ids


def _patch_cloudflare_client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    failing: bool = False,
    requests: list[dict[str, object]] | None = None,
    factory_calls: list[int] | None = None,
) -> None:
    """Подменяет фабрику Cloudflare-клиента транспортом с детерминированным ответом."""

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        items = json.loads(payload["messages"][-1]["content"])["items"]
        if requests is not None:
            requests.append(
                {"authorization": request.headers.get("authorization"), "items_count": len(items)}
            )
        if failing:
            return httpx.Response(500, json={"errors": []})
        assigned = [
            {
                "id": item["id"],
                "topics": [NewsTopic.ENERGY.value] if item["id"] == 1 else [],
            }
            for item in items
        ]
        content = json.dumps({"items": assigned})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def create_client() -> httpx.AsyncClient:
        if factory_calls is not None:
            factory_calls.append(1)
        return httpx.AsyncClient(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(news_service, "create_cloudflare_client", create_client)


async def _wait_for_assign_status(
    client: httpx.AsyncClient, state: NewsAssignTopicsState
) -> dict[str, object]:
    """Опрашивает статус фоновой разметки до нужного состояния с коротким ограничением."""
    for _ in range(100):
        response = await client.get(_ASSIGN_TOPICS_STATUS_PATH, headers={"Origin": _ORIGIN})
        assert response.status_code == 200
        payload: dict[str, object] = response.json()
        if payload["state"] == state:
            return payload
        await asyncio.sleep(0.05)
    raise AssertionError(f"Assign-topics job did not reach state {state}")


def _rss_xml(items: list[tuple[str, str]]) -> str:
    body = "".join(
        f"<item><title>{title}</title><link>{url}</link>"
        f"<pubDate>Fri, 12 Dec 2026 08:00:00 GMT</pubDate><guid>{url}</guid></item>"
        for title, url in items
    )
    return f'<rss version="2.0"><channel>{body}</channel></rss>'


def _mock_rss_items(feed_id: str) -> list[tuple[str, str]]:
    if feed_id == NASA_TECHNOLOGY_FEED.id:
        return [("NASA story", "https://www.nasa.gov/technology/story-one/")]
    if feed_id == SCIENCEDAILY_SCIENCE_FEED.id:
        return [
            ("Science one", "https://www.sciencedaily.com/releases/2026/12/science-one.htm"),
            ("Science two", "https://www.sciencedaily.com/releases/2026/12/science-two.htm"),
        ]
    if feed_id == SCIENCEDAILY_HEALTH_FEED.id:
        return [
            ("Science one", "https://www.sciencedaily.com/releases/2026/12/science-one.htm"),
            ("Health one", "https://www.sciencedaily.com/releases/2026/12/health-one.htm"),
        ]
    return [
        (
            f"{feed_id} story",
            f"https://www.sciencedaily.com/releases/2026/12/{feed_id}.htm",
        )
    ]


def _patch_rss_client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    failing_feed_ids: frozenset[str] = frozenset(),
    factory_calls: list[int] | None = None,
) -> None:
    """Подменяет фабрику RSS-клиента транспортом с детерминированными лентами."""

    def respond(request: httpx.Request) -> httpx.Response:
        feed = next(
            feed for feed in FEEDS if str(request.url).split("?", maxsplit=1)[0] == feed.url
        )
        if feed.id in failing_feed_ids:
            return httpx.Response(500, text="unavailable")
        if feed.id == NASA_TECHNOLOGY_FEED.id and request.url.params.get("paged") is not None:
            return httpx.Response(200, text=_rss_xml([]))
        return httpx.Response(200, text=_rss_xml(_mock_rss_items(feed.id)))

    def create_client() -> httpx.AsyncClient:
        if factory_calls is not None:
            factory_calls.append(1)
        return httpx.AsyncClient(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(news_service, "create_rss_client", create_client)


async def test_delete_all_articles_clears_news_tables_but_keeps_profile_and_habit(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Удаление чистит новости и служебные таблицы, но сохраняет профиль и привычку.

    Повторное удаление пустой базы также успешно.
    """
    client = await new_client()
    await _start_profile(client)
    assert len(issued_guest_ids) == 1
    guest_id = issued_guest_ids[0]
    habit = await client.post("/api/habits", json={"name": "Читать"}, headers={"Origin": _ORIGIN})
    assert habit.status_code == 201
    article_id = await _store_article_with_relations(session_factory, article_urls)
    rated = await client.put(
        f"/api/news/{article_id}/rating",
        json={"value": NewsRatingValue.INTERESTING.value},
        headers={"Origin": _ORIGIN},
    )
    assert rated.status_code == 204

    response = await client.delete(_MANAGEMENT_ARTICLES_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert await _table_count(session_factory, NewsArticle) == 0
    assert await _table_count(session_factory, NewsArticleFeed) == 0
    assert await _table_count(session_factory, NewsFeedStatus) == 0
    assert await _table_count(session_factory, NewsRating) == 0
    assert await _table_count(session_factory, NewsTopicWeight) == 0
    async with session_factory() as reader:
        profile = await reader.scalar(select(Profile.id).where(Profile.id == guest_id))
        habits = await reader.scalar(select(Habit.id).where(Habit.guest_id == guest_id))
    assert profile == guest_id
    assert habits is not None

    repeated = await client.delete(_MANAGEMENT_ARTICLES_PATH, headers={"Origin": _ORIGIN})

    assert repeated.status_code == 204


async def test_delete_all_articles_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Без гостевой сессии удаление отклоняется с 401, а новости в базе остаются."""
    client = await new_client()
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.delete(_MANAGEMENT_ARTICLES_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 401
    assert await _article_exists(session_factory, article_id)


async def test_delete_all_articles_rejects_foreign_origin(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Запрос с чужим Origin отклоняется с 403, а новости в базе остаются."""
    client = await new_client()
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.delete(
        _MANAGEMENT_ARTICLES_PATH, headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403
    assert await _article_exists(session_factory, article_id)


async def test_load_snapshot_populates_empty_database_and_ignores_other_tables(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Дамп накатывается на пустую базу в одной транзакции; чужие таблицы пропускаются."""
    client = await new_client()
    await _start_session(client)
    snapshot_path = tmp_path / "news_snapshot.sql"
    article_id, ignored_profile_id = _write_snapshot(snapshot_path, article_urls)
    monkeypatch.setattr(news_service, "NEWS_SNAPSHOT_PATH", snapshot_path)

    response = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "articles_inserted": 1,
        "feed_links_inserted": 1,
        "feed_statuses_inserted": 1,
    }
    async with session_factory() as reader:
        article = await reader.get(NewsArticle, article_id)
        assert article is not None
        assert article.news_topics == [NewsTopic.ENERGY.value]
        links = list(
            await reader.scalars(
                select(NewsArticleFeed.feed_id).where(NewsArticleFeed.article_id == article_id)
            )
        )
        status = await reader.get(NewsFeedStatus, SCIENCEDAILY_SCIENCE_FEED.id)
        ignored_profile = await reader.get(Profile, ignored_profile_id)
    assert links == [SCIENCEDAILY_SCIENCE_FEED.id]
    assert status is not None
    assert status.status == FeedStatus.OK.value
    assert ignored_profile is None

    repeated = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": _ORIGIN})

    assert repeated.status_code == 409


async def test_load_snapshot_rejects_nonempty_database(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """На непустую базу дамп не накатывается: ответ 409, существующая статья остаётся."""
    client = await new_client()
    await _start_session(client)
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 409
    assert await _article_exists(session_factory, article_id)


async def test_load_snapshot_without_file_returns_503_and_keeps_database_empty(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отсутствующий файл дампа даёт 503, а база остаётся пустой."""
    client = await new_client()
    await _start_session(client)
    monkeypatch.setattr(news_service, "NEWS_SNAPSHOT_PATH", tmp_path / "missing.sql")

    response = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 503
    assert await _table_count(session_factory, NewsArticle) == 0
    assert await _table_count(session_factory, NewsFeedStatus) == 0


async def test_load_snapshot_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Без гостевой сессии загрузка отклоняется с 401, а новости в базе остаются."""
    client = await new_client()
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 401
    assert await _article_exists(session_factory, article_id)


async def test_load_snapshot_rejects_foreign_origin(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Запрос с чужим Origin отклоняется с 403, а новости в базе остаются."""
    client = await new_client()
    await _start_session(client)
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.post(_LOAD_SNAPSHOT_PATH, headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert await _article_exists(session_factory, article_id)


async def test_collect_from_rss_populates_empty_database_without_labels(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сбор с пустой базы сохраняет неразмеченные статьи; упавшая лента попадает в unavailable."""
    client = await new_client()
    await _start_session(client)
    article_urls.update(url for feed in FEEDS for _, url in _mock_rss_items(feed.id))
    factory_calls: list[int] = []
    _patch_rss_client(
        monkeypatch,
        failing_feed_ids=frozenset({SCIENCEDAILY_HEALTH_FEED.id}),
        factory_calls=factory_calls,
    )

    response = await client.post(_COLLECT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "feeds_read": 5,
        "articles_added": 6,
        "unavailable_feeds": [SCIENCEDAILY_HEALTH_FEED.id],
    }
    assert await _table_count(session_factory, NewsArticle) == 6
    assert await _table_count(session_factory, NewsArticleFeed) == 6
    assert await _table_count(session_factory, NewsFeedStatus) == 6
    async with session_factory() as reader:
        unlabelled = await reader.scalar(
            select(func.count()).select_from(NewsArticle).where(NewsArticle.news_topics.is_(None))
        )
        statuses = {row.feed_id: row.status for row in await reader.scalars(select(NewsFeedStatus))}
    assert unlabelled == 6
    assert statuses[SCIENCEDAILY_HEALTH_FEED.id] == FeedStatus.UNAVAILABLE.value
    assert statuses[SCIENCEDAILY_SCIENCE_FEED.id] == FeedStatus.OK.value

    repeated = await client.post(_COLLECT_PATH, headers={"Origin": _ORIGIN})

    assert repeated.status_code == 409
    assert factory_calls == [1]


async def test_collect_from_rss_rejects_nonempty_database_without_network(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """На непустую базу сбор не запускается: 409 до создания RSS-клиента, статья остаётся."""
    client = await new_client()
    await _start_session(client)
    article_id = await _store_article_with_relations(session_factory, article_urls)
    factory_calls: list[int] = []
    _patch_rss_client(monkeypatch, factory_calls=factory_calls)

    response = await client.post(_COLLECT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 409
    assert factory_calls == []
    assert await _article_exists(session_factory, article_id)


async def test_collect_from_rss_without_any_feed_returns_502(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    clean_feed_statuses: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Если недоступны все ленты, сбор отвечает 502 и не создаёт статей."""
    client = await new_client()
    await _start_session(client)
    _patch_rss_client(
        monkeypatch,
        failing_feed_ids=frozenset(feed.id for feed in FEEDS),
    )

    response = await client.post(_COLLECT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 502
    assert await _table_count(session_factory, NewsArticle) == 0
    assert await _table_count(session_factory, NewsFeedStatus) == 6


async def test_collect_from_rss_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Без гостевой сессии сбор отклоняется с 401, а новости в базе остаются."""
    client = await new_client()
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.post(_COLLECT_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 401
    assert await _article_exists(session_factory, article_id)


async def test_collect_from_rss_rejects_foreign_origin(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
) -> None:
    """Запрос с чужим Origin отклоняется с 403, а новости в базе остаются."""
    client = await new_client()
    await _start_session(client)
    article_id = await _store_article_with_relations(session_factory, article_urls)

    response = await client.post(_COLLECT_PATH, headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert await _article_exists(session_factory, article_id)


async def test_assign_topics_labels_only_newest_pending_batch(
    cloudflare_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Одна пачка размечает ровно MAX_TITLE_BATCH_SIZE самых новых по дате публикации статей.

    Даты публикации специально расходятся с порядком вставки: самая старая по публикации
    статья вставлена в середине, поэтому выбор по published_at отличается от любого
    порядка по времени сохранения; без тем остаётся именно она.
    """
    await _start_session(cloudflare_client)
    offsets = [timedelta(hours=index) for index in range(MAX_TITLE_BATCH_SIZE + 1)]
    offsets[MAX_TITLE_BATCH_SIZE // 2] = timedelta(hours=-1)
    article_ids = await _store_pending_articles(
        session_factory, article_urls, MAX_TITLE_BATCH_SIZE + 1, published_at_offsets=offsets
    )
    requests: list[dict[str, object]] = []
    _patch_cloudflare_client(monkeypatch, requests=requests)

    response = await cloudflare_client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 202
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "state": NewsAssignTopicsState.RUNNING,
        "batches_processed": 0,
        "articles_updated": 0,
        "pending_remaining": None,
        "error": None,
    }
    status = await _wait_for_assign_status(cloudflare_client, NewsAssignTopicsState.SUCCEEDED)
    assert status == {
        "state": NewsAssignTopicsState.SUCCEEDED,
        "batches_processed": 1,
        "articles_updated": MAX_TITLE_BATCH_SIZE,
        "pending_remaining": 1,
        "error": None,
    }
    assert len(requests) == 1
    assert requests[0]["authorization"] == "Bearer test-token"
    assert requests[0]["items_count"] == MAX_TITLE_BATCH_SIZE
    async with session_factory() as reader:
        first_inserted = await reader.get(NewsArticle, article_ids[0])
        oldest_published = await reader.get(NewsArticle, article_ids[MAX_TITLE_BATCH_SIZE // 2])
        newest = await reader.get(NewsArticle, article_ids[-1])
    # Новейшая по публикации статья идёт первой в пачке и получает тему от заглушки.
    assert newest is not None and newest.news_topics == [NewsTopic.ENERGY.value]
    assert first_inserted is not None and first_inserted.news_topics == []
    assert oldest_published is not None and oldest_published.news_topics is None


async def test_assign_topics_without_pending_returns_zeros_without_http(
    cloudflare_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    clean_feed_statuses: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без ожидающих статей задача сразу succeeded: клиент Cloudflare даже не создаётся."""
    await _start_session(cloudflare_client)
    await _store_article_with_relations(session_factory, article_urls)
    requests: list[dict[str, object]] = []
    factory_calls: list[int] = []
    _patch_cloudflare_client(monkeypatch, requests=requests, factory_calls=factory_calls)

    response = await cloudflare_client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 202
    assert response.json() == {
        "state": NewsAssignTopicsState.SUCCEEDED,
        "batches_processed": 0,
        "articles_updated": 0,
        "pending_remaining": 0,
        "error": None,
    }
    assert factory_calls == []
    assert requests == []


async def test_assign_topics_without_cloudflare_settings_returns_503_without_client(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без настроек Cloudflare клиент не создаётся, ответ 503, статья остаётся без тем."""
    client = await new_client()
    await _start_session(client)
    article_ids = await _store_pending_articles(session_factory, article_urls, 1)
    factory_calls: list[int] = []
    _patch_cloudflare_client(monkeypatch, factory_calls=factory_calls)

    response = await client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 503
    assert factory_calls == []
    async with session_factory() as reader:
        article = await reader.get(NewsArticle, article_ids[0])
    assert article is not None and article.news_topics is None


async def test_assign_topics_cloudflare_failure_marks_job_failed_and_keeps_pending(
    cloudflare_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сбой Workers AI переводит задачу в failed, а статьи остаются неразмеченными для повтора."""
    await _start_session(cloudflare_client)
    article_ids = await _store_pending_articles(session_factory, article_urls, 2)
    _patch_cloudflare_client(monkeypatch, failing=True)

    response = await cloudflare_client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 202
    status = await _wait_for_assign_status(cloudflare_client, NewsAssignTopicsState.FAILED)
    assert status == {
        "state": NewsAssignTopicsState.FAILED,
        "batches_processed": 0,
        "articles_updated": 0,
        "pending_remaining": 2,
        "error": news_service.NewsLabelingUnavailableError.public_message,
    }
    async with session_factory() as reader:
        topics = list(
            await reader.scalars(
                select(NewsArticle.news_topics).where(NewsArticle.id.in_(article_ids))
            )
        )
    assert topics == [None, None]


async def test_assign_topics_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без гостевой сессии разметка отклоняется с 401, статья остаётся без тем."""
    client = await new_client()
    article_ids = await _store_pending_articles(session_factory, article_urls, 1)

    response = await client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == 401
    async with session_factory() as reader:
        article = await reader.get(NewsArticle, article_ids[0])
    assert article is not None and article.news_topics is None


async def test_assign_topics_rejects_foreign_origin(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Запрос с чужим Origin отклоняется с 403, статья остаётся без тем."""
    client = await new_client()
    await _start_session(client)
    article_ids = await _store_pending_articles(session_factory, article_urls, 1)

    response = await client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    async with session_factory() as reader:
        article = await reader.get(NewsArticle, article_ids[0])
    assert article is not None and article.news_topics is None


async def test_assign_topics_duplicate_start_while_running_does_not_launch_second_job(
    cloudflare_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Повторный POST во время работы возвращает running и не запускает вторую пачку."""
    await _start_session(cloudflare_client)
    await _store_pending_articles(session_factory, article_urls, 1)
    started = asyncio.Event()
    release = asyncio.Event()
    calls: list[int | None] = []

    async def fake_assign(
        *_args: object, max_batches: int | None = None, **_kwargs: object
    ) -> NewsTopicAssignmentResult:
        calls.append(max_batches)
        started.set()
        await release.wait()
        return NewsTopicAssignmentResult(batches_processed=1, articles_updated=1)

    monkeypatch.setattr(news_service, "assign_pending_news_topics", fake_assign)

    first = await cloudflare_client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})
    await started.wait()
    second = await cloudflare_client.post(_ASSIGN_TOPICS_PATH, headers={"Origin": _ORIGIN})

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json()["state"] == NewsAssignTopicsState.RUNNING
    assert calls == [1]
    status_response = await cloudflare_client.get(
        _ASSIGN_TOPICS_STATUS_PATH, headers={"Origin": _ORIGIN}
    )
    assert status_response.status_code == 200
    assert status_response.json()["state"] == NewsAssignTopicsState.RUNNING
    assert status_response.json()["pending_remaining"] is None

    release.set()
    status = await _wait_for_assign_status(cloudflare_client, NewsAssignTopicsState.SUCCEEDED)
    assert status["articles_updated"] == 1
    assert calls == [1]
