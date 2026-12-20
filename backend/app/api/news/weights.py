"""Расчёт весов тем адаптации по отметкам профиля."""

from collections.abc import Iterable

from app.api.news.schemas import NewsRatingValue
from app.news_topics import NewsTopic

MAX_TOPIC_WEIGHT = 2


def calculate_topic_weights(ratings: Iterable[tuple[str, list[str] | None]]) -> dict[str, int]:
    """Пересчитывает веса тем из отметок и ограничивает каждый вес диапазоном ±2.

    Каждая уникальная тема статьи даёт +1 за отметку «Интересно» и -1 за «Не интересно».
    Нулевые веса в результат не попадают.
    """
    totals: dict[NewsTopic, int] = {}
    for value, article_topics in ratings:
        if not article_topics:
            continue
        rating = NewsRatingValue(value)
        delta = 1 if rating is NewsRatingValue.INTERESTING else -1
        for topic_code in dict.fromkeys(article_topics):
            topic = NewsTopic(topic_code)
            totals[topic] = totals.get(topic, 0) + delta

    weights: dict[str, int] = {}
    for topic, total in totals.items():
        weight = max(-MAX_TOPIC_WEIGHT, min(MAX_TOPIC_WEIGHT, total))
        if weight != 0:
            weights[topic.value] = weight
    return weights
