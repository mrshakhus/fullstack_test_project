"""Import application models here to register them in Alembic metadata."""

from app.db.models.habit import Habit, HabitCompletion
from app.db.models.news_article import (
    NewsArticle,
    NewsArticleFeed,
    NewsFeedStatus,
    NewsRating,
    NewsTopicWeight,
)
from app.db.models.profile import Profile

__all__ = [
    "Habit",
    "HabitCompletion",
    "NewsArticle",
    "NewsArticleFeed",
    "NewsFeedStatus",
    "NewsRating",
    "NewsTopicWeight",
    "Profile",
]
