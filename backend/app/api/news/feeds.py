from dataclasses import dataclass

from app.api.news.schemas import NewsTopic


@dataclass(frozen=True, slots=True)
class FeedConfig:
    id: str
    source: str
    url: str
    topic: NewsTopic
    article_hosts: frozenset[str]
    article_path_prefix: str = "/"


_SCIENCEDAILY_HOST = "www.sciencedaily.com"
_SCIENCEDAILY_SOURCE = "Science Daily"
_SCIENCEDAILY_ARTICLES = frozenset({_SCIENCEDAILY_HOST})

NASA_TECHNOLOGY_FEED = FeedConfig(
    id="nasa-technology",
    source="NASA",
    url="https://www.nasa.gov/technology/feed/",
    topic="technology",
    article_hosts=frozenset({"www.nasa.gov", "science.nasa.gov"}),
)

FEEDS = (
    FeedConfig(
        id="sciencedaily-science",
        source=_SCIENCEDAILY_SOURCE,
        url=f"https://{_SCIENCEDAILY_HOST}/rss/top/science.xml",
        topic="science",
        article_hosts=_SCIENCEDAILY_ARTICLES,
        article_path_prefix="/releases/",
    ),
    FeedConfig(
        id="sciencedaily-health",
        source=_SCIENCEDAILY_SOURCE,
        url=f"https://{_SCIENCEDAILY_HOST}/rss/top/health.xml",
        topic="health",
        article_hosts=_SCIENCEDAILY_ARTICLES,
        article_path_prefix="/releases/",
    ),
    FeedConfig(
        id="sciencedaily-technology",
        source=_SCIENCEDAILY_SOURCE,
        url=f"https://{_SCIENCEDAILY_HOST}/rss/top/technology.xml",
        topic="technology",
        article_hosts=_SCIENCEDAILY_ARTICLES,
        article_path_prefix="/releases/",
    ),
    FeedConfig(
        id="sciencedaily-environment",
        source=_SCIENCEDAILY_SOURCE,
        url=f"https://{_SCIENCEDAILY_HOST}/rss/top/environment.xml",
        topic="environment",
        article_hosts=_SCIENCEDAILY_ARTICLES,
        article_path_prefix="/releases/",
    ),
    FeedConfig(
        id="sciencedaily-society",
        source=_SCIENCEDAILY_SOURCE,
        url=f"https://{_SCIENCEDAILY_HOST}/rss/top/society.xml",
        topic="society",
        article_hosts=_SCIENCEDAILY_ARTICLES,
        article_path_prefix="/releases/",
    ),
    NASA_TECHNOLOGY_FEED,
)
