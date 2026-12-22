from collections.abc import Iterable, Mapping, Set

from app.api.news.schemas import NewsItem, NewsReason, NewsReasonKind
from app.news_topics import NewsTopic

_INTEREST_SCORE = 2


def rank_news(
    items: Iterable[NewsItem], *, interests: Iterable[str], weights: Mapping[str, int]
) -> list[NewsItem]:
    """Возвращает копии карточек с причинами, отсортированные по баллу, свежести и URL.

    Интересы и веса принимаются строками из хранения и преобразуются в NewsTopic здесь.
    """
    interest_topics = {NewsTopic(topic) for topic in interests}
    topic_weights = {NewsTopic(topic): weight for topic, weight in weights.items()}
    ranked = [
        item.model_copy(
            update={"reasons": _article_reasons(item.topics, interest_topics, topic_weights)}
        )
        for item in items
    ]
    # Стабильная сортировка сохраняет URL по возрастанию при равных баллах и датах.
    ranked.sort(key=lambda item: item.url)
    ranked.sort(
        key=lambda item: (sum(reason.score for reason in item.reasons), item.published_at),
        reverse=True,
    )
    return ranked


def _article_reasons(
    topics: list[NewsTopic] | None,
    interests: Set[NewsTopic],
    weights: Mapping[NewsTopic, int],
) -> list[NewsReason]:
    unique_topics = set(topics or ())
    ordered_topics = [topic for topic in NewsTopic if topic in unique_topics]
    interest_topics = [topic for topic in ordered_topics if topic in interests]
    positive_topics = [topic for topic in ordered_topics if weights.get(topic, 0) > 0]
    negative_topics = [topic for topic in ordered_topics if weights.get(topic, 0) < 0]
    reasons: list[NewsReason] = []
    if interest_topics:
        reasons.append(
            NewsReason(
                kind=NewsReasonKind.PROFILE_INTEREST,
                topics=interest_topics,
                score=_INTEREST_SCORE * len(interest_topics),
            )
        )
    if positive_topics:
        reasons.append(
            NewsReason(
                kind=NewsReasonKind.POSITIVE_RATING,
                topics=positive_topics,
                score=sum(weights[topic] for topic in positive_topics),
            )
        )
    if negative_topics:
        reasons.append(
            NewsReason(
                kind=NewsReasonKind.NEGATIVE_RATING,
                topics=negative_topics,
                score=sum(weights[topic] for topic in negative_topics),
            )
        )
    return reasons
