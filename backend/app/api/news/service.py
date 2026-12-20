from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.news.feeds import FEEDS, RssCategory
from app.api.news.schemas import FeedStatus, NewsFeed, NewsItem, NewsRead, NewsView
from app.db.models import NewsArticle, NewsArticleFeed, NewsFeedStatus
from app.news_topics import NewsTopic

_MAX_NEWS_ITEMS = 20
_MAX_CANDIDATES_PER_FEED = 20
_FEED_IDS = tuple(feed.id for feed in FEEDS)


class NewsService:
    """Читает сохранённые статьи, связи лент и статусы для выдачи API."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load_news(self, *, view: NewsView = NewsView.RECENT) -> NewsRead:
        """Возвращает статьи из БД по режиму и статусы всех лент реестра.

        Статус ленты информационный: статьи недоступных лент остаются в выдаче,
        а отсутствие строки статуса считается `unavailable`.
        """
        feeds = await self._load_feeds()
        if view is NewsView.CANDIDATES:
            articles = await self._load_candidate_articles()
        else:
            articles = await self._load_recent_articles()
        categories = await self._load_categories([article.id for article in articles])
        return NewsRead(
            items=[self._to_item(article, categories.get(article.id, [])) for article in articles],
            feeds=feeds,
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

    async def _load_recent_articles(self) -> list[NewsArticle]:
        linked = (
            select(NewsArticleFeed.article_id)
            .where(
                NewsArticleFeed.article_id == NewsArticle.id,
                NewsArticleFeed.feed_id.in_(_FEED_IDS),
            )
            .exists()
        )
        statement = (
            select(NewsArticle)
            .where(linked)
            .order_by(NewsArticle.published_at.desc(), NewsArticle.url)
            .limit(_MAX_NEWS_ITEMS)
        )
        return list(await self.session.scalars(statement))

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
