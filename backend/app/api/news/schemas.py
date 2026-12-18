from enum import StrEnum

from pydantic import AwareDatetime, BaseModel

from app.api.news.feeds import RssCategory


class NewsView(StrEnum):
    RECENT = "recent"
    CANDIDATES = "candidates"


class FeedStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"


class NewsItem(BaseModel):
    title: str
    url: str
    source: str
    published_at: AwareDatetime
    rss_categories: list[RssCategory]


class NewsFeed(BaseModel):
    id: str
    source: str
    rss_category: RssCategory
    status: FeedStatus


class NewsRead(BaseModel):
    items: list[NewsItem]
    feeds: list[NewsFeed]
