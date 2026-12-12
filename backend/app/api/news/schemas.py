from typing import Literal

from pydantic import AwareDatetime, BaseModel

type NewsTopic = Literal["science", "health"]
type FeedStatus = Literal["ok", "unavailable"]


class NewsItem(BaseModel):
    title: str
    url: str
    source: Literal["Science Daily"]
    published_at: AwareDatetime
    topics: list[NewsTopic]


class NewsFeeds(BaseModel):
    science: FeedStatus
    health: FeedStatus


class NewsRead(BaseModel):
    items: list[NewsItem]
    feeds: NewsFeeds
