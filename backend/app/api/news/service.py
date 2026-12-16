import asyncio
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import chain
from urllib.parse import unquote, urlsplit
from xml.parsers.expat import ExpatError, ParserCreate

import httpx

from app.api.news.feeds import FEEDS, FeedConfig
from app.api.news.schemas import FeedStatus, NewsFeed, NewsItem, NewsRead, NewsView

FEED_TIMEOUT_SECONDS = 5.0
_MAX_FEED_BYTES = 512 * 1024
_MAX_NEWS_ITEMS = 20
_MAX_CANDIDATES_PER_FEED = 20
_ITEM_PATH = ["rss", "channel", "item"]
_ITEM_FIELDS = frozenset({"title", "link", "pubDate"})
logger = logging.getLogger(__name__)


class _InvalidFeed(Exception):
    """Ошибка обработки ленты с фиксированным сообщением, безопасным для логирования."""


async def load_news(client: httpx.AsyncClient, *, view: NewsView = NewsView.RECENT) -> NewsRead:
    """Загружает ленты без хранения и ограничивает выдачу по выбранному режиму.

    В режиме кандидатов отбор идёт отдельно по каждой ленте, а рубрики выбранных статей
    собираются из всех доступных лент.
    """
    results = await asyncio.gather(*(_load_feed(client, feed) for feed in FEEDS))
    available_items = [items for items in results if items is not None]
    by_url: dict[str, NewsItem] = {}
    for item in chain.from_iterable(available_items):
        previous = by_url.get(item.url)
        if previous is None:
            by_url[item.url] = item
            continue
        topics = list(dict.fromkeys([*previous.topics, *item.topics]))
        newest = item if item.published_at > previous.published_at else previous
        by_url[item.url] = newest.model_copy(update={"topics": topics})

    items = sorted(by_url.values(), key=lambda item: item.published_at, reverse=True)
    if view is NewsView.CANDIDATES:
        candidate_urls = _select_candidate_urls(available_items)
        items = [item for item in items if item.url in candidate_urls]
    else:
        items = items[:_MAX_NEWS_ITEMS]
    return NewsRead(
        items=items,
        feeds=[
            NewsFeed(
                id=feed.id,
                source=feed.source,
                topic=feed.topic,
                status=FeedStatus.OK if result is not None else FeedStatus.UNAVAILABLE,
            )
            for feed, result in zip(FEEDS, results, strict=True)
        ],
    )


def _select_candidate_urls(feeds: list[list[NewsItem]]) -> set[str]:
    urls: set[str] = set()
    for items in feeds:
        newest_first = sorted(items, key=lambda item: item.published_at, reverse=True)
        unique_urls = list(dict.fromkeys(item.url for item in newest_first))
        urls.update(unique_urls[:_MAX_CANDIDATES_PER_FEED])
    return urls


async def _load_feed(client: httpx.AsyncClient, feed: FeedConfig) -> list[NewsItem] | None:
    try:
        body = bytearray()
        # Тайм-аут HTTPX ограничивает отдельные операции, а этот — всю загрузку ленты.
        async with (
            asyncio.timeout(FEED_TIMEOUT_SECONDS),
            client.stream("GET", feed.url, headers={"Accept-Encoding": "identity"}) as response,
        ):
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise _InvalidFeed("Unexpected content encoding")
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_FEED_BYTES:
                    raise _InvalidFeed("Feed size limit exceeded")
                body.extend(chunk)
        return _parse_feed(body, feed)
    except (httpx.HTTPError, TimeoutError, _InvalidFeed) as error:
        reason = str(error) if isinstance(error, _InvalidFeed) else type(error).__name__
        logger.warning("News feed unavailable: feed=%s reason=%s", feed.id, reason)
        return None


def _parse_feed(body: bytearray, feed: FeedConfig) -> list[NewsItem]:
    path: list[str] = []
    fields: dict[str, list[str]] = {}
    items: list[NewsItem] = []
    has_channel = False

    def start_element(name: str, _attributes: dict[str, str]) -> None:
        nonlocal has_channel
        path.append(name)
        if path == ["rss", "channel"]:
            has_channel = True

    def end_element(_name: str) -> None:
        if path == _ITEM_PATH:
            item = _parse_item(fields, feed)
            if item is not None:
                items.append(item)
            fields.clear()
        path.pop()

    def characters(text: str) -> None:
        if len(path) == 4 and path[:3] == _ITEM_PATH and path[3] in _ITEM_FIELDS:
            fields.setdefault(path[3], []).append(text)

    def reject_doctype(
        _name: str, _system_id: str | None, _public_id: str | None, _has_internal_subset: int
    ) -> None:
        raise _InvalidFeed("DTD is not allowed in RSS")

    # Обрабатываем только поля RSS: DTD и объявленные в них сущности не нужны.
    parser = ParserCreate(namespace_separator=" ")
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = characters
    parser.StartDoctypeDeclHandler = reject_doctype
    try:
        parser.Parse(body, True)
    except (ExpatError, LookupError, ValueError) as error:
        raise _InvalidFeed("Invalid RSS XML") from error
    if not has_channel:
        raise _InvalidFeed("Missing RSS channel")
    return items


def _parse_item(fields: dict[str, list[str]], feed: FeedConfig) -> NewsItem | None:
    title = "".join(fields.get("title", [])).strip()
    url = "".join(fields.get("link", [])).strip()
    published_at = _parse_date("".join(fields.get("pubDate", [])).strip())
    if not title or published_at is None or not _is_article_url(url, feed):
        return None
    return NewsItem(
        title=title, url=url, source=feed.source, published_at=published_at, topics=[feed.topic]
    )


def _parse_date(value: str) -> datetime | None:
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return date.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return None


def _is_article_url(url: str, feed: FeedConfig) -> bool:
    if "\\" in url or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    return (
        parts.scheme == "https"
        and parts.netloc.lower() in feed.article_hosts
        and parts.path.startswith(feed.article_path_prefix)
        and len(parts.path) > len(feed.article_path_prefix)
        and "\\" not in path
        and not {".", ".."}.intersection(path.split("/"))
    )
