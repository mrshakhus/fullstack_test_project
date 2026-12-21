from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.feeds import SCIENCEDAILY_SCIENCE_FEED
from app.api.news.schemas import FeedStatus, NewsRatingValue
from app.db.models import (
    Habit,
    NewsArticle,
    NewsArticleFeed,
    NewsFeedStatus,
    NewsRating,
    NewsTopicWeight,
    Profile,
)
from app.news_topics import NewsTopic

type OpenClient = Callable[[], Awaitable[httpx.AsyncClient]]

_ORIGIN = "https://testserver"
_SESSION_PATH = "/api/guest-session"
_PROFILE_PATH = "/api/profile"
_MANAGEMENT_ARTICLES_PATH = "/api/news/management/articles"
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
        source="Science Daily",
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
