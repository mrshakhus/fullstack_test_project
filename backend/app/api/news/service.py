import asyncio
from itertools import chain

import httpx

from app.api.news.feeds import FEEDS
from app.api.news.rss import load_feed
from app.api.news.schemas import FeedStatus, NewsFeed, NewsItem, NewsRead, NewsView

_MAX_NEWS_ITEMS = 20
_MAX_CANDIDATES_PER_FEED = 20


async def load_news(client: httpx.AsyncClient, *, view: NewsView = NewsView.RECENT) -> NewsRead:
    """Загружает ленты без хранения и ограничивает выдачу по выбранному режиму.

    В режиме кандидатов отбор идёт отдельно по каждой ленте, а рубрики выбранных статей
    собираются из всех доступных лент.
    """
    results = await asyncio.gather(*(load_feed(client, feed) for feed in FEEDS))
    available_items = [
        [
            NewsItem(
                title=entry.title,
                url=entry.url,
                source=entry.source,
                published_at=entry.published_at,
                rss_categories=[feed.rss_category],
            )
            for entry in entries
        ]
        for feed, entries in zip(FEEDS, results, strict=True)
        if entries is not None
    ]
    by_url: dict[str, NewsItem] = {}
    for item in chain.from_iterable(available_items):
        previous = by_url.get(item.url)
        if previous is None:
            by_url[item.url] = item
            continue
        rss_categories = list(dict.fromkeys([*previous.rss_categories, *item.rss_categories]))
        newest = item if item.published_at > previous.published_at else previous
        by_url[item.url] = newest.model_copy(update={"rss_categories": rss_categories})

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
                rss_category=feed.rss_category,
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
