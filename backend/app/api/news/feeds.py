from dataclasses import dataclass
from enum import StrEnum, auto


class RssCategory(StrEnum):
    """Рубрика RSS-ленты, независимая от тем, определённых по заголовку статьи."""

    SCIENCE = auto()
    HEALTH = auto()
    TECHNOLOGY = auto()
    ENVIRONMENT = auto()
    SOCIETY = auto()


@dataclass(frozen=True, slots=True)
class FeedConfig:
    id: str
    source: str
    url: str
    rss_category: RssCategory
    article_hosts: frozenset[str]
    article_path_prefix: str = "/"


_SCIENCEDAILY_HOST = "www.sciencedaily.com"
_SCIENCEDAILY_SOURCE = "Science Daily"
_SCIENCEDAILY_ARTICLES = frozenset({_SCIENCEDAILY_HOST})

NASA_TECHNOLOGY_FEED = FeedConfig(
    id="nasa-technology",
    source="NASA",
    url="https://www.nasa.gov/technology/feed/",
    rss_category=RssCategory.TECHNOLOGY,
    article_hosts=frozenset({"www.nasa.gov", "science.nasa.gov"}),
)

SCIENCEDAILY_SCIENCE_FEED = FeedConfig(
    id="sciencedaily-science",
    source=_SCIENCEDAILY_SOURCE,
    url=f"https://{_SCIENCEDAILY_HOST}/rss/top/science.xml",
    rss_category=RssCategory.SCIENCE,
    article_hosts=_SCIENCEDAILY_ARTICLES,
    article_path_prefix="/releases/",
)

SCIENCEDAILY_HEALTH_FEED = FeedConfig(
    id="sciencedaily-health",
    source=_SCIENCEDAILY_SOURCE,
    url=f"https://{_SCIENCEDAILY_HOST}/rss/top/health.xml",
    rss_category=RssCategory.HEALTH,
    article_hosts=_SCIENCEDAILY_ARTICLES,
    article_path_prefix="/releases/",
)

SCIENCEDAILY_TECHNOLOGY_FEED = FeedConfig(
    id="sciencedaily-technology",
    source=_SCIENCEDAILY_SOURCE,
    url=f"https://{_SCIENCEDAILY_HOST}/rss/top/technology.xml",
    rss_category=RssCategory.TECHNOLOGY,
    article_hosts=_SCIENCEDAILY_ARTICLES,
    article_path_prefix="/releases/",
)

SCIENCEDAILY_ENVIRONMENT_FEED = FeedConfig(
    id="sciencedaily-environment",
    source=_SCIENCEDAILY_SOURCE,
    url=f"https://{_SCIENCEDAILY_HOST}/rss/top/environment.xml",
    rss_category=RssCategory.ENVIRONMENT,
    article_hosts=_SCIENCEDAILY_ARTICLES,
    article_path_prefix="/releases/",
)

SCIENCEDAILY_SOCIETY_FEED = FeedConfig(
    id="sciencedaily-society",
    source=_SCIENCEDAILY_SOURCE,
    url=f"https://{_SCIENCEDAILY_HOST}/rss/top/society.xml",
    rss_category=RssCategory.SOCIETY,
    article_hosts=_SCIENCEDAILY_ARTICLES,
    article_path_prefix="/releases/",
)

FEEDS = (
    SCIENCEDAILY_SCIENCE_FEED,
    SCIENCEDAILY_HEALTH_FEED,
    SCIENCEDAILY_TECHNOLOGY_FEED,
    SCIENCEDAILY_ENVIRONMENT_FEED,
    SCIENCEDAILY_SOCIETY_FEED,
    NASA_TECHNOLOGY_FEED,
)
