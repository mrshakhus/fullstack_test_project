from enum import StrEnum, auto

from pydantic import AwareDatetime, BaseModel

from app.api.news.feeds import RssCategory
from app.news_topics import NewsTopic


class NewsView(StrEnum):
    RECENT = auto()
    CANDIDATES = auto()


class FeedStatus(StrEnum):
    OK = auto()
    UNAVAILABLE = auto()


class NewsItem(BaseModel):
    title: str
    url: str
    source: str
    published_at: AwareDatetime
    rss_categories: list[RssCategory]
    topics: list[NewsTopic] | None


class NewsFeed(BaseModel):
    id: str
    source: str
    rss_category: RssCategory
    status: FeedStatus


class NewsRead(BaseModel):
    items: list[NewsItem]
    feeds: list[NewsFeed]
