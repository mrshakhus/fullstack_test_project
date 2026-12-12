import asyncio
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import chain
from urllib.parse import unquote, urlsplit
from xml.parsers.expat import ExpatError, ParserCreate

import httpx

from app.api.news.schemas import NewsFeeds, NewsItem, NewsRead, NewsTopic

FEED_TIMEOUT_SECONDS = 5.0
_MAX_FEED_BYTES = 512 * 1024
_MAX_NEWS_ITEMS = 20
_SOURCE_HOST = "www.sciencedaily.com"
_ARTICLE_PATH_PREFIX = "/releases/"
_FEEDS: dict[NewsTopic, str] = {
    "science": f"https://{_SOURCE_HOST}/rss/top/science.xml",
    "health": f"https://{_SOURCE_HOST}/rss/top/health.xml",
}
_ITEM_PATH = ["rss", "channel", "item"]
_ITEM_FIELDS = frozenset({"title", "link", "pubDate"})
_logger = logging.getLogger(__name__)


class _InvalidFeed(Exception):
    pass


async def load_news(client: httpx.AsyncClient) -> NewsRead:
    """Загружает текущие ленты без хранения; ошибка одной не скрывает результат второй."""
    science, health = await asyncio.gather(
        _load_feed(client, "science"),
        _load_feed(client, "health"),
    )
    by_url: dict[str, NewsItem] = {}
    for item in chain(science or [], health or []):
        previous = by_url.get(item.url)
        if previous is None:
            by_url[item.url] = item
            continue
        topics = list(dict.fromkeys([*previous.topics, *item.topics]))
        newest = item if item.published_at > previous.published_at else previous
        by_url[item.url] = newest.model_copy(update={"topics": topics})

    items = sorted(by_url.values(), key=lambda item: item.published_at, reverse=True)
    return NewsRead(
        items=items[:_MAX_NEWS_ITEMS],
        feeds=NewsFeeds(
            science="ok" if science is not None else "unavailable",
            health="ok" if health is not None else "unavailable",
        ),
    )


async def _load_feed(client: httpx.AsyncClient, topic: NewsTopic) -> list[NewsItem] | None:
    try:
        body = bytearray()
        # Тайм-аут HTTPX ограничивает отдельные операции, а этот — всю загрузку ленты.
        async with (
            asyncio.timeout(FEED_TIMEOUT_SECONDS),
            client.stream(
                "GET", _FEEDS[topic], headers={"Accept-Encoding": "identity"}
            ) as response,
        ):
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise _InvalidFeed("Unexpected content encoding")
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_FEED_BYTES:
                    raise _InvalidFeed("Feed size limit exceeded")
                body.extend(chunk)
        return _parse_feed(body, topic)
    except (httpx.HTTPError, TimeoutError, _InvalidFeed) as error:
        _logger.warning("News feed unavailable: topic=%s error=%s", topic, type(error).__name__)
        return None


def _parse_feed(body: bytearray, topic: NewsTopic) -> list[NewsItem]:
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
            item = _parse_item(fields, topic)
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


def _parse_item(fields: dict[str, list[str]], topic: NewsTopic) -> NewsItem | None:
    title = "".join(fields.get("title", [])).strip()
    url = "".join(fields.get("link", [])).strip()
    published_at = _parse_date("".join(fields.get("pubDate", [])).strip())
    if not title or published_at is None or not _is_article_url(url):
        return None
    return NewsItem(
        title=title, url=url, source="Science Daily", published_at=published_at, topics=[topic]
    )


def _parse_date(value: str) -> datetime | None:
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return date.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return None


def _is_article_url(url: str) -> bool:
    if "\\" in url or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    return (
        parts.scheme == "https"
        and parts.netloc.lower() == _SOURCE_HOST
        and parts.path.startswith(_ARTICLE_PATH_PREFIX)
        and len(parts.path) > len(_ARTICLE_PATH_PREFIX)
        and "\\" not in path
        and not {".", ".."}.intersection(path.split("/"))
    )
