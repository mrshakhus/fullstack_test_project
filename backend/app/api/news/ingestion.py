import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.cloudflare import (
    MAX_TITLE_BATCH_SIZE,
    CloudflareNewsTopicError,
    get_news_topics_for_titles,
)
from app.api.news.feeds import FEEDS, NASA_TECHNOLOGY_FEED, FeedConfig
from app.api.news.rss import RssItem, load_feed
from app.api.news.schemas import FeedStatus
from app.db.models import NewsArticle, NewsArticleFeed, NewsFeedStatus
from app.news_topics import NewsTopic

logger = logging.getLogger(__name__)

_NASA_LAST_PAGE = 6
_NASA_MAX_NEW_ARTICLES = 60
_SCIENCEDAILY_FEEDS = tuple(feed for feed in FEEDS if feed != NASA_TECHNOLOGY_FEED)


@dataclass(frozen=True, slots=True)
class CollectionResult:
    """Итог прохода: успешные ленты, фактические вставки и недоступные ленты."""

    feeds_read: int
    articles_added: int
    unavailable_feeds: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NewsTopicAssignmentResult:
    """Итог прохода разметки: обработанные пачки и обновлённые статьи."""

    batches_processed: int
    articles_updated: int


@dataclass(frozen=True, slots=True)
class _FeedRead:
    """Успешно прочитанная лента: записи для вставки и все URL для связей."""

    feed: FeedConfig
    items: tuple[RssItem, ...]
    linked_urls: frozenset[str]


def _keep_newest(items: dict[str, RssItem], item: RssItem) -> None:
    """Обновляет кандидата по URL, только если его дата публикации новее.

    При равных датах сохраняет первую запись. Меняет только переданный словарь,
    а не уже сохранённые статьи.
    """
    previous = items.get(item.url)
    if previous is None or item.published_at > previous.published_at:
        items[item.url] = item


async def _load_nasa_feed(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
) -> _FeedRead | None:
    """Собирает новые статьи NASA и все прочитанные ссылки, не записывая их в БД.

    Завершает обход на пустой странице, известном БД URL, шестой странице
    или 60 новых ссылках. При известном URL новые статьи с этой же страницы
    всё равно входят в результат. При сбое любой страницы возвращает `None`,
    чтобы следующий проход мог снова дойти до неё с первой страницы и не
    сохранил связи недочитанной пачки.
    """
    pending: dict[str, RssItem] = {}
    linked_urls: set[str] = set()
    for page in range(1, _NASA_LAST_PAGE + 1):
        items = await load_feed(client, NASA_TECHNOLOGY_FEED, page=page)
        if items is None:
            return None
        if not items:
            break

        urls = {item.url for item in items}
        # Не держим транзакцию и соединение с БД во время следующего HTTP-запроса.
        async with sessions() as session:
            known_urls = set(
                await session.scalars(select(NewsArticle.url).where(NewsArticle.url.in_(urls)))
            )
        for item in items:
            linked_urls.add(item.url)
            if item.url not in known_urls and (
                item.url in pending or len(pending) < _NASA_MAX_NEW_ARTICLES
            ):
                _keep_newest(pending, item)
        # Проверяем условие после сбора: на смешанной странице могут быть новые статьи.
        if known_urls or len(pending) == _NASA_MAX_NEW_ARTICLES:
            break
    return _FeedRead(
        feed=NASA_TECHNOLOGY_FEED,
        items=tuple(pending.values()),
        linked_urls=frozenset(linked_urls),
    )


async def collect_news_once(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
) -> CollectionResult:
    """За один проход сохраняет статьи, связи лент и статусы после опроса RSS.

    Сбой одной ленты не мешает сохранить остальные. Запись одной транзакцией
    начинается после всех HTTP-запросов: новые статьи, связи с успешными лентами
    и статусы всех шести лент фиксируются вместе. Связи сохраняются и для уже
    существовавших статей; их поля при повторном сборе не обновляются.

    Args:
        client: Открытый RSS-клиент; функция не закрывает его.
        sessions: Фабрика коротких сессий чтения и транзакции записи.

    Returns:
        Число успешных лент (включая пустые), число фактически добавленных строк
        и идентификаторы недоступных лент.

    Raises:
        SQLAlchemyError: Ошибка чтения или записи БД не считается сбоем ленты.
    """
    unavailable: list[str] = []
    reads: list[_FeedRead] = []
    feeds = (*_SCIENCEDAILY_FEEDS, NASA_TECHNOLOGY_FEED)
    results = await asyncio.gather(*(load_feed(client, feed) for feed in _SCIENCEDAILY_FEEDS))
    for feed, items in zip(_SCIENCEDAILY_FEEDS, results, strict=True):
        if items is None:
            unavailable.append(feed.id)
            continue
        reads.append(
            _FeedRead(
                feed=feed,
                items=tuple(items),
                linked_urls=frozenset(item.url for item in items),
            )
        )
    nasa_read = await _load_nasa_feed(client, sessions)
    if nasa_read is None:
        unavailable.append(NASA_TECHNOLOGY_FEED.id)
    else:
        reads.append(nasa_read)

    by_url: dict[str, RssItem] = {}
    for read in reads:
        for item in read.items:
            _keep_newest(by_url, item)

    checked_at = datetime.now(UTC)
    unavailable_ids = set(unavailable)
    added = 0
    async with sessions.begin() as session:
        if by_url:
            # Уникальность проверяет PostgreSQL: URL мог появиться после чтения.
            # RETURNING считает только вставленные строки, без пропущенных конфликтов.
            statement = (
                insert(NewsArticle)
                .values(
                    [
                        {
                            "url": item.url,
                            "source": item.source,
                            "title": item.title,
                            "published_at": item.published_at,
                            "rss_guid": item.rss_guid,
                        }
                        for item in by_url.values()
                    ]
                )
                .on_conflict_do_nothing(index_elements=[NewsArticle.url])
                .returning(NewsArticle.id)
            )
            added = len((await session.scalars(statement)).all())

        article_urls = {url for read in reads for url in read.linked_urls}
        articles_by_url: dict[str, UUID] = {}
        if article_urls:
            rows = (
                await session.execute(
                    select(NewsArticle.id, NewsArticle.url).where(NewsArticle.url.in_(article_urls))
                )
            ).all()
            articles_by_url = {url: article_id for article_id, url in rows}

        link_rows = {
            (articles_by_url[url], read.feed.id)
            for read in reads
            for url in read.linked_urls
            if url in articles_by_url
        }
        if link_rows:
            await session.execute(
                insert(NewsArticleFeed)
                .values(
                    [
                        {"article_id": article_id, "feed_id": feed_id}
                        for article_id, feed_id in link_rows
                    ]
                )
                .on_conflict_do_nothing(
                    index_elements=[NewsArticleFeed.article_id, NewsArticleFeed.feed_id]
                )
            )

        status_statement = insert(NewsFeedStatus).values(
            [
                {
                    "feed_id": feed.id,
                    "status": (
                        FeedStatus.UNAVAILABLE.value
                        if feed.id in unavailable_ids
                        else FeedStatus.OK.value
                    ),
                    "checked_at": checked_at,
                }
                for feed in feeds
            ]
        )
        await session.execute(
            status_statement.on_conflict_do_update(
                index_elements=[NewsFeedStatus.feed_id],
                set_={
                    "status": status_statement.excluded.status,
                    "checked_at": status_statement.excluded.checked_at,
                },
            )
        )

    return CollectionResult(
        feeds_read=len(feeds) - len(unavailable),
        articles_added=added,
        unavailable_feeds=tuple(unavailable),
    )


async def _load_pending_articles(
    sessions: async_sessionmaker[AsyncSession],
    *,
    newest_first: bool,
) -> list[tuple[UUID, str]]:
    """Читает одну пачку неразмеченных статей и закрывает сессию до HTTP-запроса.

    При ``newest_first`` пачка отбирается по дате публикации от новых к старым;
    иначе — по времени сохранения от старых к новым.
    """
    async with sessions() as session:
        statement = select(NewsArticle).where(NewsArticle.news_topics.is_(None))
        if newest_first:
            statement = statement.order_by(
                NewsArticle.published_at.desc(),
                NewsArticle.created_at.desc(),
                NewsArticle.id.desc(),
            )
        else:
            statement = statement.order_by(NewsArticle.created_at, NewsArticle.id)
        articles = (await session.scalars(statement.limit(MAX_TITLE_BATCH_SIZE))).all()
        return [(article.id, article.title) for article in articles]


async def _save_assigned_topics(
    sessions: async_sessionmaker[AsyncSession],
    articles: list[tuple[UUID, str]],
    assigned: list[tuple[NewsTopic, ...]],
) -> int:
    """Записывает темы только в статьи, у которых колонка всё ещё NULL."""
    updated = 0
    async with sessions.begin() as session:
        for (article_id, _), topics in zip(articles, assigned, strict=True):
            result = await session.scalar(
                update(NewsArticle)
                .where(NewsArticle.id == article_id, NewsArticle.news_topics.is_(None))
                .values(news_topics=[topic.value for topic in topics])
                .returning(NewsArticle.id)
            )
            if result is not None:
                updated += 1
    return updated


async def assign_pending_news_topics(
    client: httpx.AsyncClient,
    sessions: async_sessionmaker[AsyncSession],
    *,
    account_id: str,
    api_token: SecretStr,
    max_batches: int | None = None,
    newest_first: bool = False,
) -> NewsTopicAssignmentResult:
    """Размечает ожидающие статьи через Workers AI, не держа транзакцию во время HTTP.

    Каждая пачка читается и обновляется отдельными короткими сессиями. Успешный
    пустой список тем сохраняется и больше не выбирается; при ошибке Cloudflare
    оставшиеся статьи сохраняют `NULL`.

    Args:
        client: Открытый Cloudflare-клиент; функция не закрывает его.
        sessions: Фабрика коротких сессий чтения и транзакций обновления.
        account_id: Идентификатор аккаунта Cloudflare.
        api_token: Токен Workers AI.
        max_batches: Максимальное число обрабатываемых пачек, не меньше одной;
            `None` размечает все ожидающие статьи.
        newest_first: Отбирать каждую пачку по дате публикации от новых к старым
            вместо очереди по времени сохранения от старых к новым.

    Returns:
        Число обработанных пачек и фактически обновлённых строк.

    Raises:
        ValueError: `max_batches` меньше единицы.
        CloudflareNewsTopicError: Ошибка Workers AI; неразмеченные статьи остаются `NULL`.
        SQLAlchemyError: Ошибка чтения или записи БД.
    """
    if max_batches is not None and max_batches < 1:
        raise ValueError("max_batches must be positive")

    batches_processed = 0
    articles_updated = 0
    while max_batches is None or batches_processed < max_batches:
        articles = await _load_pending_articles(sessions, newest_first=newest_first)
        if not articles:
            break
        try:
            assigned = await get_news_topics_for_titles(
                client,
                [title for _, title in articles],
                account_id=account_id,
                api_token=api_token,
            )
        except CloudflareNewsTopicError as error:
            logger.error(
                "News topic batch failed: batch=%d reason=%s detail=%s",
                batches_processed + 1,
                type(error).__name__,
                error,
            )
            raise
        updated = await _save_assigned_topics(sessions, articles, assigned)
        articles_updated += updated
        batches_processed += 1
        logger.info(
            "News topic batch assigned: batch=%d articles_updated=%d",
            batches_processed,
            updated,
        )

    return NewsTopicAssignmentResult(
        batches_processed=batches_processed,
        articles_updated=articles_updated,
    )
