from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.news.feeds import FEEDS, RssCategory
from app.api.news.schemas import FeedStatus, NewsFeed, NewsItem, NewsRatingValue, NewsRead
from app.api.news.weights import calculate_topic_weights
from app.db.models import (
    NewsArticle,
    NewsArticleFeed,
    NewsFeedStatus,
    NewsRating,
    NewsTopicWeight,
    Profile,
)
from app.db.transactions import transactional
from app.news_topics import NewsTopic

_MAX_CANDIDATES_PER_FEED = 20
_FEED_IDS = tuple(feed.id for feed in FEEDS)


class NewsProfileNotFoundError(LookupError):
    """У гостя нет сохранённого профиля для изменения адаптации."""

    public_message = "Профиль не найден"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsArticleNotFoundError(LookupError):
    """Статья для отметки не найдена."""

    public_message = "Статья не найдена"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsArticleWithoutTopicsError(ValueError):
    """У статьи нет размеченных тем для пересчёта весов."""

    public_message = "Нельзя оценить статью без тем"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsService:
    """Читает сохранённые статьи и управляет адаптацией профиля."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load_news(self) -> NewsRead:
        """Возвращает кандидатов из БД и статусы всех лент реестра.

        Кандидаты — до 20 свежих уникальных статей каждой ленты. Статус ленты
        информационный: статьи недоступных лент остаются в выдаче, а отсутствие
        строки статуса считается `unavailable`.
        """
        feeds = await self._load_feeds()
        articles = await self._load_candidate_articles()
        categories = await self._load_categories([article.id for article in articles])
        return NewsRead(
            items=[self._to_item(article, categories.get(article.id, [])) for article in articles],
            feeds=feeds,
        )

    @transactional
    async def rate_article(
        self,
        guest_id: UUID,
        article_id: UUID,
        value: NewsRatingValue,
        *,
        commit: bool,
    ) -> None:
        """Сохраняет отметку профиля и точно пересчитывает веса всех его тем.

        Блокировка строки профиля сериализует конкурентные отметки одного профиля,
        чтобы пересчёт весов не потерял изменения соседней транзакции.
        """
        profile_id = await self._lock_profile(guest_id)
        article = await self.session.get(NewsArticle, article_id)
        if article is None:
            raise NewsArticleNotFoundError()
        if not article.news_topics:
            raise NewsArticleWithoutTopicsError()

        await self.session.execute(
            insert(NewsRating)
            .values(profile_id=profile_id, article_id=article_id, value=value.value)
            .on_conflict_do_update(
                index_elements=[NewsRating.profile_id, NewsRating.article_id],
                set_={"value": value.value, "updated_at": func.now()},
            )
        )
        await self._replace_topic_weights(profile_id)

    @transactional
    async def remove_rating(
        self,
        guest_id: UUID,
        article_id: UUID,
        *,
        commit: bool,
    ) -> None:
        """Удаляет отметку профиля и точно пересчитывает веса из оставшихся отметок.

        Отсутствие отметки не ошибка; профиль и статья должны существовать.
        Блокировка строки профиля сериализует конкурентные изменения отметок.
        """
        profile_id = await self._lock_profile(guest_id)
        if await self.session.get(NewsArticle, article_id) is None:
            raise NewsArticleNotFoundError()
        await self.session.execute(
            delete(NewsRating).where(
                NewsRating.profile_id == profile_id,
                NewsRating.article_id == article_id,
            )
        )
        await self._replace_topic_weights(profile_id)

    @transactional
    async def reset_adaptation(self, guest_id: UUID, *, commit: bool) -> None:
        """Атомарно удаляет все отметки и веса профиля, сохраняя его интересы."""
        profile_id = await self._lock_profile(guest_id)
        await self.session.execute(delete(NewsRating).where(NewsRating.profile_id == profile_id))
        await self.session.execute(
            delete(NewsTopicWeight).where(NewsTopicWeight.profile_id == profile_id)
        )

    async def _lock_profile(self, guest_id: UUID) -> UUID:
        """Сериализует изменения отметок и весов одного профиля."""
        profile_id = await self.session.scalar(
            select(Profile.id).where(Profile.id == guest_id).with_for_update()
        )
        if profile_id is None:
            raise NewsProfileNotFoundError()
        return profile_id

    async def _replace_topic_weights(self, profile_id: UUID) -> None:
        """Пересчитывает веса тем профиля из всех его отметок и заменяет строки весов."""
        rows = (
            await self.session.execute(
                select(NewsRating.value, NewsArticle.news_topics)
                .join(NewsArticle, NewsArticle.id == NewsRating.article_id)
                .where(NewsRating.profile_id == profile_id)
            )
        ).all()
        weights = calculate_topic_weights([(rating_value, topics) for rating_value, topics in rows])
        await self.session.execute(
            delete(NewsTopicWeight).where(NewsTopicWeight.profile_id == profile_id)
        )
        if weights:
            await self.session.execute(
                insert(NewsTopicWeight).values(
                    [
                        {"profile_id": profile_id, "topic": topic, "weight": weight}
                        for topic, weight in weights.items()
                    ]
                )
            )

    async def _load_feeds(self) -> list[NewsFeed]:
        rows = await self.session.scalars(
            select(NewsFeedStatus).where(NewsFeedStatus.feed_id.in_(_FEED_IDS))
        )
        statuses = {row.feed_id: FeedStatus(row.status) for row in rows}
        return [
            NewsFeed(
                id=feed.id,
                source=feed.source,
                rss_category=feed.rss_category,
                status=statuses.get(feed.id, FeedStatus.UNAVAILABLE),
            )
            for feed in FEEDS
        ]

    async def _load_candidate_articles(self) -> list[NewsArticle]:
        ranked_links = (
            select(
                NewsArticleFeed.article_id.label("article_id"),
                func.row_number()
                .over(
                    partition_by=NewsArticleFeed.feed_id,
                    order_by=(NewsArticle.published_at.desc(), NewsArticle.url),
                )
                .label("position"),
            )
            .select_from(NewsArticleFeed)
            .join(NewsArticle, NewsArticle.id == NewsArticleFeed.article_id)
            .where(NewsArticleFeed.feed_id.in_(_FEED_IDS))
            .subquery()
        )
        candidate_ids = (
            select(ranked_links.c.article_id)
            .where(ranked_links.c.position <= _MAX_CANDIDATES_PER_FEED)
            .distinct()
        )
        statement = (
            select(NewsArticle)
            .where(NewsArticle.id.in_(candidate_ids))
            .order_by(NewsArticle.published_at.desc(), NewsArticle.url)
        )
        return list(await self.session.scalars(statement))

    async def _load_categories(self, article_ids: list[UUID]) -> dict[UUID, list[RssCategory]]:
        if not article_ids:
            return {}
        rows = (
            await self.session.execute(
                select(NewsArticleFeed.article_id, NewsArticleFeed.feed_id).where(
                    NewsArticleFeed.article_id.in_(article_ids),
                    NewsArticleFeed.feed_id.in_(_FEED_IDS),
                )
            )
        ).all()
        feed_ids_by_article: dict[UUID, set[str]] = {}
        for article_id, feed_id in rows:
            feed_ids_by_article.setdefault(article_id, set()).add(feed_id)
        return {
            article_id: list(
                dict.fromkeys(feed.rss_category for feed in FEEDS if feed.id in feed_ids)
            )
            for article_id, feed_ids in feed_ids_by_article.items()
        }

    @staticmethod
    def _to_item(article: NewsArticle, rss_categories: list[RssCategory]) -> NewsItem:
        topics = (
            None
            if article.news_topics is None
            else [NewsTopic(topic) for topic in article.news_topics]
        )
        return NewsItem(
            title=article.title,
            url=article.url,
            source=article.source,
            published_at=article.published_at,
            rss_categories=rss_categories,
            topics=topics,
        )
