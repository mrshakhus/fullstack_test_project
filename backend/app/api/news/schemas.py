from enum import StrEnum, auto
from uuid import UUID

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


class NewsReasonKind(StrEnum):
    PROFILE_INTEREST = auto()
    POSITIVE_RATING = auto()
    NEGATIVE_RATING = auto()


class NewsReason(BaseModel):
    kind: NewsReasonKind
    topics: list[NewsTopic]
    score: int


class NewsTopicWeightRead(BaseModel):
    topic: NewsTopic
    weight: int
    positive_count: int
    negative_count: int


class NewsAdaptationRead(BaseModel):
    weights: list[NewsTopicWeightRead]
    ratings_count: int


class NewsItem(BaseModel):
    id: UUID
    title: str
    url: str
    source: str
    published_at: AwareDatetime
    rss_categories: list[RssCategory]
    topics: list[NewsTopic] | None
    rating: NewsRatingValue | None
    reasons: list[NewsReason]


class NewsFeed(BaseModel):
    id: str
    source: str
    rss_category: RssCategory
    status: FeedStatus


class NewsRead(BaseModel):
    items: list[NewsItem]
    feeds: list[NewsFeed]
    adaptation: NewsAdaptationRead


class NewsSnapshotLoadResult(BaseModel):
    """Количество строк, вставленных из дампа новостей по каждой таблице."""

    articles_inserted: int
    feed_links_inserted: int
    feed_statuses_inserted: int


class NewsCollectResult(BaseModel):
    """Итог одного прохода сбора RSS: прочитанные ленты и добавленные статьи."""

    feeds_read: int
    articles_added: int
    unavailable_feeds: list[str]


class NewsAssignTopicsState(StrEnum):
    """Стадии фоновой задачи разметки одной пачки."""

    IDLE = auto()
    RUNNING = auto()
    SUCCEEDED = auto()
    FAILED = auto()


class NewsAssignTopicsResult(BaseModel):
    """Состояние фоновой разметки одной пачки через Workers AI."""

    state: NewsAssignTopicsState
    batches_processed: int
    articles_updated: int
    pending_remaining: int | None
    error: str | None
