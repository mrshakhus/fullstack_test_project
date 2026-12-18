import asyncio
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.feeds import FEEDS, NASA_TECHNOLOGY_FEED
from app.api.news.rss import RssItem, load_feed
from app.db.models import NewsArticle

_NASA_LAST_PAGE = 6
_NASA_MAX_NEW_ARTICLES = 60
_SCIENCEDAILY_FEEDS = tuple(feed for feed in FEEDS if feed != NASA_TECHNOLOGY_FEED)


@dataclass(frozen=True, slots=True)
class CollectionResult:
    """Итог прохода: успешные ленты, фактические вставки и недоступные ленты."""

    feeds_read: int
    articles_added: int
    unavailable_feeds: tuple[str, ...]


def _keep_newest(items: dict[str, RssItem], item: RssItem) -> None:
    """Обновляет кандидата по URL, только если его дата публикации новее.

    При равных датах сохраняет первую запись. Меняет только переданный словарь,
    а не уже сохранённые статьи.
    """
    previous = items.get(item.url)
    if previous is None or item.published_at > previous.published_at:
        items[item.url] = item


async def _load_new_nasa_items(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
) -> list[RssItem] | None:
    """Собирает новые статьи NASA в памяти, не записывая их в БД.

    Завершает обход на пустой странице, известном БД URL, шестой странице
    или 60 новых ссылках. При известном URL новые статьи с этой же страницы
    всё равно входят в результат. При сбое любой страницы возвращает `None`,
    чтобы следующий проход мог снова дойти до неё с первой страницы.
    """
    pending: dict[str, RssItem] = {}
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
            if item.url not in known_urls and (
                item.url in pending or len(pending) < _NASA_MAX_NEW_ARTICLES
            ):
                _keep_newest(pending, item)
        # Проверяем условие после сбора: на смешанной странице могут быть новые статьи.
        if known_urls or len(pending) == _NASA_MAX_NEW_ARTICLES:
            break
    return list(pending.values())


async def collect_news_once(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
) -> CollectionResult:
    """За один проход добавляет в PostgreSQL статьи из успешно прочитанных лент.

    Сбой одной ленты не мешает сохранить остальные. Запись одной транзакцией
    начинается после всех HTTP-запросов. Повторный запуск не обновляет заголовки
    или метки уже сохранённых статей.

    Args:
        client: Открытый RSS-клиент; функция не закрывает его.
        sessions: Фабрика коротких сессий чтения и транзакции вставки.

    Returns:
        Число успешных лент (включая пустые), число фактически добавленных строк
        и идентификаторы недоступных лент.

    Raises:
        SQLAlchemyError: Ошибка чтения или записи БД не считается сбоем ленты.
    """
    unavailable: list[str] = []
    by_url: dict[str, RssItem] = {}
    feeds = (*_SCIENCEDAILY_FEEDS, NASA_TECHNOLOGY_FEED)
    results = await asyncio.gather(*(load_feed(client, feed) for feed in _SCIENCEDAILY_FEEDS))
    nasa_items = await _load_new_nasa_items(client, sessions)
    for feed, items in zip(feeds, (*results, nasa_items), strict=True):
        if items is None:
            unavailable.append(feed.id)
            continue
        for item in items:
            _keep_newest(by_url, item)

    added = 0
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
        async with sessions.begin() as session:
            added = len((await session.scalars(statement)).all())

    return CollectionResult(
        feeds_read=len(feeds) - len(unavailable),
        articles_added=added,
        unavailable_feeds=tuple(unavailable),
    )
