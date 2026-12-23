import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.cloudflare import CloudflareNewsTopicError, create_cloudflare_client
from app.api.news.feeds import FEEDS, RssCategory
from app.api.news.ingestion import assign_pending_news_topics, collect_news_once
from app.api.news.ranking import rank_news
from app.api.news.rss import create_rss_client
from app.api.news.schemas import (
    FeedStatus,
    NewsAdaptationRead,
    NewsAssignTopicsResult,
    NewsAssignTopicsState,
    NewsCollectResult,
    NewsFeed,
    NewsItem,
    NewsRatingValue,
    NewsRead,
    NewsSnapshotLoadResult,
    NewsTopicWeightRead,
)
from app.api.news.weights import (
    calculate_topic_rating_counts,
    calculate_topic_weights,
    clamp_topic_weight,
)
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
NEWS_SNAPSHOT_PATH = Path("news_snapshot.sql")
_SNAPSHOT_TABLES = ("news_articles", "news_article_feeds", "news_feed_statuses")

logger = logging.getLogger(__name__)


@dataclass
class NewsLabelingJob:
    """In-memory состояние одной фоновой пачки разметки; не переживает перезапуск процесса."""

    state: NewsAssignTopicsState = NewsAssignTopicsState.IDLE
    batches_processed: int = 0
    articles_updated: int = 0
    pending_remaining: int | None = None
    error: str | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False, compare=False)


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


class NewsSnapshotNotEmptyError(ValueError):
    """База уже содержит новости, поэтому дамп на неё накатывать нельзя."""

    public_message = "Новости уже есть в базе"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsSnapshotUnavailableError(RuntimeError):
    """Файл дампа новостей недоступен для чтения."""

    public_message = "Файл дампа новостей недоступен"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsArticlesNotEmptyError(ValueError):
    """В базе уже есть новости, поэтому сбор с нуля запрещён."""

    public_message = "Новости уже есть в базе"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsCollectionUnavailableError(RuntimeError):
    """Ни одна RSS-лента не была прочитана во время сбора."""

    public_message = "RSS-ленты временно недоступны"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsCloudflareNotConfiguredError(RuntimeError):
    """Для разметки не настроены учётные данные Workers AI."""

    public_message = "Сервис разметки не настроен"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class NewsLabelingUnavailableError(RuntimeError):
    """Workers AI не выполнил разметку пачки."""

    public_message = "Сервис разметки Cloudflare временно недоступен"

    def __init__(self) -> None:
        super().__init__(self.public_message)


def extract_snapshot_inserts(text: str) -> list[tuple[str, str]]:
    """Возвращает INSERT-операторы дампа только для разрешённых таблиц новостей.

    Остальные строки pg_dump (``SET``, ``\\restrict``, комментарии и вставки
    в чужие таблицы) пропускаются; многострочный оператор склеивается до ``;``.
    """
    statements: list[tuple[str, str]] = []
    buffer: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not buffer and not stripped.startswith("INSERT INTO"):
            continue
        buffer.append(line)
        if not stripped.endswith(";"):
            continue
        statement = "\n".join(buffer).strip()
        buffer.clear()
        match = re.match(r"INSERT INTO\s+(?:public\.)?(\w+)", statement)
        if match is not None and match.group(1) in _SNAPSHOT_TABLES:
            statements.append((match.group(1), statement))
    return statements


class NewsService:
    """Читает сохранённые статьи и управляет адаптацией профиля."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def load_news(self, guest_id: UUID | None = None) -> NewsRead:
        """Возвращает кандидатов, статусы лент и персональный порядок для сохранённого профиля.

        Кандидаты — до 20 свежих уникальных статей каждой ленты. Статус ленты
        информационный: статьи недоступных лент остаются в выдаче, а отсутствие
        строки статуса считается `unavailable`.
        """
        feeds = await self._load_feeds()
        articles = await self._load_candidate_articles()
        article_ids = [article.id for article in articles]
        categories = await self._load_categories(article_ids)
        news = NewsRead(
            items=[self._to_item(article, categories.get(article.id, [])) for article in articles],
            feeds=feeds,
            adaptation=NewsAdaptationRead(weights=[], ratings_count=0),
        )
        if guest_id is not None:
            await self._apply_profile_personalization(news, guest_id, article_ids)
        return news

    async def _apply_profile_personalization(
        self, news: NewsRead, guest_id: UUID, article_ids: list[UUID]
    ) -> None:
        """Загружает адаптацию сохранённого профиля и переставляет уже собранную выдачу."""
        # Общая блокировка не даёт записи отметки или сбросу вклиниться между чтениями.
        interests = await self.session.scalar(
            select(Profile.interests).where(Profile.id == guest_id).with_for_update(read=True)
        )
        if interests is None:
            return

        # Отметки пула выдачи нужны только для простановки rating на статьях.
        pool_rating_rows = await self.session.execute(
            select(NewsRating.article_id, NewsRating.value).where(
                NewsRating.profile_id == guest_id, NewsRating.article_id.in_(article_ids)
            )
        )
        pool_rating_values = {article_id: value for article_id, value in pool_rating_rows}
        ratings_count_result = await self.session.execute(
            select(func.count()).select_from(NewsRating).where(NewsRating.profile_id == guest_id)
        )
        ratings_count = ratings_count_result.scalar_one()
        # Все отметки с темами статей, включая статьи вне пула, — для счётчиков по темам.
        profile_rating_topics = await self._load_profile_ratings_with_topics(guest_id)
        topic_counts = calculate_topic_rating_counts(profile_rating_topics)
        weight_rows = await self.session.execute(
            select(NewsTopicWeight.topic, NewsTopicWeight.weight).where(
                NewsTopicWeight.profile_id == guest_id, NewsTopicWeight.weight != 0
            )
        )
        stored_weights = {topic: weight for topic, weight in weight_rows}

        for item in news.items:
            pool_rating_value = pool_rating_values.get(item.id)
            if pool_rating_value is not None:
                item.rating = NewsRatingValue(pool_rating_value)
        news.items = rank_news(news.items, interests=interests, weights=stored_weights)
        news.adaptation = self._build_adaptation_read(stored_weights, topic_counts, ratings_count)

    @staticmethod
    def _build_adaptation_read(
        stored_weights: dict[str, int],
        topic_counts: dict[NewsTopic, tuple[int, int]],
        ratings_count: int,
    ) -> NewsAdaptationRead:
        """Собирает сводку адаптации из сохранённых весов и счётчиков отметок по темам.

        Темы со встречными отметками отсутствуют в сохранённых весах (их итог равен нулю),
        поэтому для них вес досчитывается из разности счётчиков.
        """
        adaptation_weights: list[NewsTopicWeightRead] = []
        for topic in NewsTopic:
            if topic.value not in stored_weights and topic not in topic_counts:
                continue
            positive_count, negative_count = topic_counts.get(topic, (0, 0))
            adaptation_weights.append(
                NewsTopicWeightRead(
                    topic=topic,
                    weight=stored_weights.get(
                        topic.value, clamp_topic_weight(positive_count - negative_count)
                    ),
                    positive_count=positive_count,
                    negative_count=negative_count,
                )
            )
        return NewsAdaptationRead(
            weights=adaptation_weights,
            ratings_count=ratings_count,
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

    @transactional
    async def delete_all_articles(self, *, commit: bool) -> None:
        """Атомарно удаляет все новости и связанные с ними служебные данные.

        Веса тем и статусы лент не имеют каскада от статей, поэтому очищаются явно;
        профили и привычки не затрагиваются. Повторный вызов на пустой базе успешен.
        """
        await self.session.execute(delete(NewsTopicWeight))
        await self.session.execute(delete(NewsRating))
        await self.session.execute(delete(NewsArticleFeed))
        await self.session.execute(delete(NewsFeedStatus))
        await self.session.execute(delete(NewsArticle))

    @transactional
    async def load_snapshot(self, *, commit: bool) -> NewsSnapshotLoadResult:
        """Накатывает дамп новостей на пустую базу одной транзакцией.

        Дамп исполняется как есть операторами INSERT в три новостные таблицы;
        при непустой базе или недоступном файле ничего не изменяется.
        """
        has_articles = await self.session.scalar(select(NewsArticle.id).limit(1)) is not None
        if has_articles:
            raise NewsSnapshotNotEmptyError()
        try:
            text = await asyncio.to_thread(NEWS_SNAPSHOT_PATH.read_text, encoding="utf-8")
        except OSError as error:
            raise NewsSnapshotUnavailableError() from error

        counts: dict[str, int] = {table: 0 for table in _SNAPSHOT_TABLES}
        connection = await self.session.connection()
        try:
            for table, statement in extract_snapshot_inserts(text):
                await connection.exec_driver_sql(statement)
                counts[table] += 1
        except IntegrityError as error:
            raise NewsSnapshotNotEmptyError() from error
        return NewsSnapshotLoadResult(
            articles_inserted=counts["news_articles"],
            feed_links_inserted=counts["news_article_feeds"],
            feed_statuses_inserted=counts["news_feed_statuses"],
        )

    async def collect_from_rss(
        self, session_maker: async_sessionmaker[AsyncSession]
    ) -> NewsCollectResult:
        """Собирает новости из RSS на пустую базу без разметки тем.

        Транзакцией владеет сам сборщик; эта операция открывается только при
        пустой `news_articles`, сетевой клиент на непустой базе не создаётся.
        """
        has_articles = await self.session.scalar(select(NewsArticle.id).limit(1)) is not None
        if has_articles:
            raise NewsArticlesNotEmptyError()
        async with create_rss_client() as client:
            collection = await collect_news_once(client, session_maker)
        if collection.feeds_read == 0:
            raise NewsCollectionUnavailableError()
        return NewsCollectResult(
            feeds_read=collection.feeds_read,
            articles_added=collection.articles_added,
            unavailable_feeds=list(collection.unavailable_feeds),
        )

    async def start_assign_pending_batch_topics(
        self,
        session_maker: async_sessionmaker[AsyncSession],
        account_id: str,
        api_token: SecretStr,
        job: NewsLabelingJob,
    ) -> NewsAssignTopicsResult:
        """Запускает фоновую разметку одной пачки или возвращает уже running задачу.

        Проверка состояния и создание задачи происходят без await между ними,
        поэтому два одновременных запроса не породят вторую пачку в Workers AI.
        Если ожидающих статей нет, задача сразу завершается успешным снапшотом
        без создания клиента Cloudflare.
        """
        if job.state == NewsAssignTopicsState.RUNNING:
            return self._assign_topics_snapshot(job)
        pending_total = await self._count_pending_topics(self.session)
        if job.state == NewsAssignTopicsState.RUNNING:
            return self._assign_topics_snapshot(job)
        job.batches_processed = 0
        job.articles_updated = 0
        job.error = None
        if pending_total == 0:
            job.state = NewsAssignTopicsState.SUCCEEDED
            job.pending_remaining = 0
            job.task = None
            return self._assign_topics_snapshot(job)
        job.state = NewsAssignTopicsState.RUNNING
        job.pending_remaining = None
        job.task = asyncio.create_task(
            self._run_assign_topics_job(session_maker, account_id, api_token, job)
        )
        return self._assign_topics_snapshot(job)

    async def get_assign_topics_status(self, job: NewsLabelingJob) -> NewsAssignTopicsResult:
        """Возвращает состояние фоновой разметки; в idle остаток считается по базе."""
        if job.state == NewsAssignTopicsState.IDLE:
            job.pending_remaining = await self._count_pending_topics(self.session)
        return self._assign_topics_snapshot(job)

    async def _run_assign_topics_job(
        self,
        session_maker: async_sessionmaker[AsyncSession],
        account_id: str,
        api_token: SecretStr,
        job: NewsLabelingJob,
    ) -> None:
        try:
            async with create_cloudflare_client() as client:
                assignment = await assign_pending_news_topics(
                    client,
                    session_maker,
                    account_id=account_id,
                    api_token=api_token,
                    max_batches=1,
                    newest_first=True,
                )
        except CloudflareNewsTopicError:
            await self._finish_assign_job(
                job,
                session_maker,
                state=NewsAssignTopicsState.FAILED,
                error=NewsLabelingUnavailableError.public_message,
            )
        except Exception:
            logger.exception("News labeling job failed")
            await self._finish_assign_job(
                job,
                session_maker,
                state=NewsAssignTopicsState.FAILED,
                error=NewsLabelingUnavailableError.public_message,
            )
        else:
            await self._finish_assign_job(
                job,
                session_maker,
                state=NewsAssignTopicsState.SUCCEEDED,
                batches_processed=assignment.batches_processed,
                articles_updated=assignment.articles_updated,
            )
        finally:
            job.task = None

    async def _finish_assign_job(
        self,
        job: NewsLabelingJob,
        session_maker: async_sessionmaker[AsyncSession],
        *,
        state: NewsAssignTopicsState,
        error: str | None = None,
        batches_processed: int = 0,
        articles_updated: int = 0,
    ) -> None:
        """Фиксирует итог задачи; остаток без разметки считается до смены состояния."""
        job.batches_processed = batches_processed
        job.articles_updated = articles_updated
        job.error = error
        try:
            async with session_maker() as session:
                job.pending_remaining = await self._count_pending_topics(session)
        except Exception:
            logger.exception("Failed to count pending news topics after labeling job")
        job.state = state

    @staticmethod
    async def _count_pending_topics(session: AsyncSession) -> int:
        count = await session.scalar(
            select(func.count()).select_from(NewsArticle).where(NewsArticle.news_topics.is_(None))
        )
        return count or 0

    @staticmethod
    def _assign_topics_snapshot(job: NewsLabelingJob) -> NewsAssignTopicsResult:
        return NewsAssignTopicsResult(
            state=job.state,
            batches_processed=job.batches_processed,
            articles_updated=job.articles_updated,
            pending_remaining=job.pending_remaining,
            error=job.error,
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
        profile_rating_topics = await self._load_profile_ratings_with_topics(profile_id)
        weights = calculate_topic_weights(profile_rating_topics)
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

    async def _load_profile_ratings_with_topics(
        self, guest_id: UUID
    ) -> list[tuple[str, list[str] | None]]:
        """Загружает все отметки профиля вместе с темами их статей."""
        rows = (
            await self.session.execute(
                select(NewsRating.value, NewsArticle.news_topics)
                .join(NewsArticle, NewsArticle.id == NewsRating.article_id)
                .where(NewsRating.profile_id == guest_id)
            )
        ).all()
        return [(rating_value, topics) for rating_value, topics in rows]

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
            id=article.id,
            title=article.title,
            url=article.url,
            source=article.source,
            published_at=article.published_at,
            rss_categories=rss_categories,
            topics=topics,
            rating=None,
            reasons=[],
        )
