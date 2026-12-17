from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel

type NewsTopic = Literal["science", "health", "technology", "environment", "society"]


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
    topics: list[NewsTopic]


class NewsFeed(BaseModel):
    id: str
    source: str
    topic: NewsTopic
    status: FeedStatus


class NewsRead(BaseModel):
    items: list[NewsItem]
    feeds: list[NewsFeed]
