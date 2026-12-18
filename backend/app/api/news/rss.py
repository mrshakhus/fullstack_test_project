import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlsplit
from xml.parsers.expat import ExpatError, ParserCreate

import httpx

from app.api.news.feeds import FeedConfig

FEED_TIMEOUT_SECONDS = 5.0
_MAX_FEED_BYTES = 512 * 1024
_MAX_FEED_CONNECTIONS = 3
_ITEM_PATH = ["rss", "channel", "item"]
_ITEM_FIELDS = frozenset({"title", "link", "pubDate", "guid"})
logger = logging.getLogger(__name__)


class _InvalidFeed(Exception):
    """Ошибка обработки ленты с фиксированным сообщением, безопасным для логирования."""


@dataclass(frozen=True, slots=True)
class RssItem:
    """Проверенная RSS-запись для API и сборщика; GUID может отсутствовать."""

    title: str
    url: str
    source: str
    published_at: datetime
    rss_guid: str | None


def create_rss_client() -> httpx.AsyncClient:
    """Создаёт клиент для фиксированных RSS-адресов, не открывая соединение сразу.

    Вызывающий код закрывает клиент через `async with`. Клиент проверяет TLS,
    не следует редиректам и не берёт настройки прокси из окружения.
    """
    return httpx.AsyncClient(
        timeout=FEED_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=_MAX_FEED_CONNECTIONS),
        verify=True,
        follow_redirects=False,
        trust_env=False,
    )


async def load_feed(
    client: httpx.AsyncClient, feed: FeedConfig, *, page: int = 1
) -> list[RssItem] | None:
    """Загружает и разбирает одну страницу RSS с ограничением времени и размера.

    Args:
        client: Открытый RSS-клиент; функция не закрывает его.
        feed: Адрес ленты и правила проверки ссылок на статьи.
        page: Первая страница запрашивается без `paged`; этот параметр добавляется
            только для следующих страниц источника, который поддерживает пагинацию.

    Returns:
        Валидные записи страницы. `[]` означает, что страница прочитана, но на ней
        нет валидных статей. `None` означает сбой HTTP, тайм-аут, нарушение лимита
        или ошибку разбора всей ленты; причина пишется в лог.
    """
    url = httpx.URL(feed.url)
    if page > 1:
        url = url.copy_set_param("paged", page)
    try:
        body = bytearray()
        # Тайм-аут HTTPX ограничивает отдельные операции, а этот — всю загрузку ленты.
        async with (
            asyncio.timeout(FEED_TIMEOUT_SECONDS),
            client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response,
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
        if page == 1:
            logger.warning("News feed unavailable: feed=%s reason=%s", feed.id, reason)
        else:
            logger.warning(
                "News feed unavailable: feed=%s page=%d reason=%s", feed.id, page, reason
            )
        return None


def _parse_feed(body: bytearray, feed: FeedConfig) -> list[RssItem]:
    """Извлекает валидные записи из готового тела RSS.

    Отдельную невалидную запись пропускает. Некорректный XML, DTD или отсутствие
    `rss/channel` приводят к `_InvalidFeed`, а не к успешному пустому результату.
    """
    path: list[str] = []
    fields: dict[str, list[str]] = {}
    items: list[RssItem] = []
    has_channel = False

    def start_element(name: str, _attributes: dict[str, str]) -> None:
        """Обновляет путь и отличает валидный пустой канал от XML без канала."""
        nonlocal has_channel
        path.append(name)
        if path == ["rss", "channel"]:
            has_channel = True

    def end_element(_name: str) -> None:
        """Проверяет запись целиком и не переносит её поля в следующую запись."""
        if path == _ITEM_PATH:
            item = _parse_item(fields, feed)
            if item is not None:
                items.append(item)
            fields.clear()
        path.pop()

    def characters(text: str) -> None:
        """Сохраняет части текста только из нужных полей текущей записи."""
        # Expat может передать текст одного элемента несколькими вызовами.
        if len(path) == 4 and path[:3] == _ITEM_PATH and path[3] in _ITEM_FIELDS:
            fields.setdefault(path[3], []).append(text)

    def reject_doctype(
        _name: str, _system_id: str | None, _public_id: str | None, _has_internal_subset: int
    ) -> None:
        """Отклоняет DTD до обработки объявленных в нём сущностей."""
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


def _parse_item(fields: dict[str, list[str]], feed: FeedConfig) -> RssItem | None:
    """Собирает запись из фрагментов текста и проверяет обязательные поля.

    Без заголовка, даты с часовым поясом или допустимой ссылки возвращает `None`.
    Отсутствующий или пустой GUID допустим и не заменяется ссылкой.
    """
    title = "".join(fields.get("title", [])).strip()
    url = "".join(fields.get("link", [])).strip()
    published_at = _parse_date("".join(fields.get("pubDate", [])).strip())
    if not title or published_at is None or not _is_article_url(url, feed):
        return None
    guid = "".join(fields.get("guid", [])).strip() or None
    return RssItem(
        title=title, url=url, source=feed.source, published_at=published_at, rss_guid=guid
    )


def _parse_date(value: str) -> datetime | None:
    """Приводит дату RSS к UTC; не угадывает отсутствующий часовой пояс."""
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return date.astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return None


def _is_article_url(url: str, feed: FeedConfig) -> bool:
    """Принимает только HTTPS-ссылки на статьи из разрешённых доменов и путей ленты."""
    if "\\" in url or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    # Проверяем обход через точки и обратные слеши также в percent-encoded пути.
    path = unquote(parts.path)
    return (
        parts.scheme == "https"
        and parts.netloc.lower() in feed.article_hosts
        and parts.path.startswith(feed.article_path_prefix)
        and len(parts.path) > len(feed.article_path_prefix)
        and "\\" not in path
        and not {".", ".."}.intersection(path.split("/"))
    )
