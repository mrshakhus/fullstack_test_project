from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.api.news.ranking import rank_news
from app.api.news.schemas import NewsItem, NewsRatingValue, NewsReasonKind
from app.news_topics import NewsTopic

_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)
_NO_TOPICS: list[NewsTopic] = []


def _item(slug: str, topics: list[NewsTopic] | None, *, minutes_later: int = 0) -> NewsItem:
    return NewsItem(
        id=uuid4(),
        title=slug,
        url=f"https://example.com/{slug}",
        source="Example",
        published_at=_PUBLISHED_AT + timedelta(minutes=minutes_later),
        rss_categories=[],
        topics=topics,
        rating=NewsRatingValue.INTERESTING,
        reasons=[],
    )


def test_rank_news_groups_only_actual_contributions_in_topic_order() -> None:
    mixed = _item(
        "mixed",
        [
            NewsTopic.EDUCATION,
            NewsTopic.ENERGY,
            NewsTopic.EDUCATION,
            NewsTopic.SPACE_AND_ASTRONOMY,
            NewsTopic.BIOLOGY_AND_EVOLUTION,
        ],
    )
    competing = _item("competing", [NewsTopic.ENERGY], minutes_later=1)
    weights = {
        NewsTopic.EDUCATION.value: 2,
        NewsTopic.ENERGY.value: 1,
        NewsTopic.SPACE_AND_ASTRONOMY.value: -2,
        NewsTopic.HISTORY_AND_ARCHAEOLOGY.value: 2,
        NewsTopic.BIOLOGY_AND_EVOLUTION.value: 0,
    }

    ranked = rank_news(
        [competing, mixed],
        interests={NewsTopic.EDUCATION.value, NewsTopic.SPACE_AND_ASTRONOMY.value},
        weights=weights,
    )

    assert [item.id for item in ranked] == [mixed.id, competing.id]
    assert [(reason.kind, reason.topics, reason.score) for reason in ranked[0].reasons] == [
        (NewsReasonKind.PROFILE_INTEREST, [NewsTopic.SPACE_AND_ASTRONOMY, NewsTopic.EDUCATION], 4),
        (NewsReasonKind.POSITIVE_RATING, [NewsTopic.ENERGY, NewsTopic.EDUCATION], 3),
        (NewsReasonKind.NEGATIVE_RATING, [NewsTopic.SPACE_AND_ASTRONOMY], -2),
    ]
    assert ranked[0].topics == mixed.topics
    assert ranked[0].rating == mixed.rating
    assert mixed.reasons == []


@pytest.mark.parametrize("topics", [None, _NO_TOPICS], ids=["unmarked", "empty"])
def test_rank_news_breaks_score_ties_by_recency_then_url(topics: list[NewsTopic] | None) -> None:
    older = _item("a-older", [NewsTopic.EDUCATION])
    later_url = _item("z-untagged", topics, minutes_later=1)
    earlier_url = _item("b-untagged", topics, minutes_later=1)
    penalized = _item("newest", [NewsTopic.ENERGY], minutes_later=2)

    ranked = rank_news(
        [older, later_url, penalized, earlier_url],
        interests={NewsTopic.EDUCATION.value},
        weights={NewsTopic.EDUCATION.value: -2, NewsTopic.ENERGY.value: -1},
    )

    assert [item.id for item in ranked] == [earlier_url.id, later_url.id, older.id, penalized.id]
    assert [item.reasons for item in ranked[:2]] == [[], []]
    assert [reason.score for reason in ranked[2].reasons] == [2, -2]
