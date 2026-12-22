"""Расчёт весов тем адаптации по отметкам профиля."""

from collections.abc import Iterable

from app.api.news.schemas import NewsRatingValue
from app.news_topics import NewsTopic

MAX_TOPIC_WEIGHT = 2


def calculate_topic_rating_counts(
    ratings: Iterable[tuple[str, list[str] | None]],
) -> dict[NewsTopic, tuple[int, int]]:
    """Считает сырые количества отметок каждого знака по уникальным темам статей.

    Возвращает для каждой темы пару (positive_count, negative_count) без обрезки:
    каждая уникальная тема статьи даёт +1 к счётчику «Интересно» или «Не интересно».
    Статьи без тем отметки не дают; неизвестные значения отметки и темы отклоняются.
    """
    counts: dict[NewsTopic, tuple[int, int]] = {}
    for value, article_topics in ratings:
        if not article_topics:
            continue
        is_positive = NewsRatingValue(value) is NewsRatingValue.INTERESTING
        for topic_code in dict.fromkeys(article_topics):
            topic = NewsTopic(topic_code)
            positive, negative = counts.get(topic, (0, 0))
            counts[topic] = (positive + 1, negative) if is_positive else (positive, negative + 1)
    return counts


def clamp_topic_weight(total: int) -> int:
    """Ограничивает суммарный вес темы диапазоном ±MAX_TOPIC_WEIGHT."""
    return max(-MAX_TOPIC_WEIGHT, min(MAX_TOPIC_WEIGHT, total))


def calculate_topic_weights(ratings: Iterable[tuple[str, list[str] | None]]) -> dict[str, int]:
    """Пересчитывает веса тем из отметок и ограничивает каждый вес диапазоном ±2.

    Каждая уникальная тема статьи даёт +1 за отметку «Интересно» и -1 за «Не интересно».
    Нулевые веса в результат не попадают.
    """
    weights: dict[str, int] = {}
    for topic, (positive, negative) in calculate_topic_rating_counts(ratings).items():
        weight = clamp_topic_weight(positive - negative)
        if weight != 0:
            weights[topic.value] = weight
    return weights
