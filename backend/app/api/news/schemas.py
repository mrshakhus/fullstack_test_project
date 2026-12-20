from enum import StrEnum, auto

from pydantic import AwareDatetime, BaseModel, ConfigDict

from app.api.news.feeds import RssCategory
from app.news_topics import NewsTopic


class FeedStatus(StrEnum):
    OK = auto()
    UNAVAILABLE = auto()


class NewsRatingValue(StrEnum):
    """Допустимые отметки профиля об отношении к статье."""

    INTERESTING = auto()
    NOT_INTERESTING = auto()


class NewsRatingWrite(BaseModel):
    """Тело запроса для сохранения отметки статьи."""

    model_config = ConfigDict(extra="forbid")

    value: NewsRatingValue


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
