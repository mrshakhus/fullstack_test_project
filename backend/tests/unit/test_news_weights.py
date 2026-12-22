import pytest

from app.api.news.schemas import NewsRatingValue
from app.api.news.weights import calculate_topic_rating_counts, calculate_topic_weights
from app.news_topics import NewsTopic

_NO_TOPICS: list[NewsTopic] = []


@pytest.mark.parametrize(
    ("ratings", "expected"),
    [
        pytest.param([], {}, id="no-ratings"),
        pytest.param(
            [(NewsRatingValue.INTERESTING, [NewsTopic.ENERGY, NewsTopic.ENERGY])],
            {NewsTopic.ENERGY: 1},
            id="duplicate-topic-once",
        ),
        pytest.param(
            [(NewsRatingValue.INTERESTING, [NewsTopic.ENERGY])] * 3,
            {NewsTopic.ENERGY: 2},
            id="positive-clamp",
        ),
        pytest.param(
            [(NewsRatingValue.NOT_INTERESTING, [NewsTopic.ENERGY])] * 3,
            {NewsTopic.ENERGY: -2},
            id="negative-clamp",
        ),
        pytest.param(
            [
                (NewsRatingValue.INTERESTING, [NewsTopic.EDUCATION]),
                (NewsRatingValue.NOT_INTERESTING, [NewsTopic.EDUCATION]),
            ],
            {},
            id="cancel-zero",
        ),
        pytest.param(
            [
                (NewsRatingValue.INTERESTING, None),
                (NewsRatingValue.NOT_INTERESTING, _NO_TOPICS),
            ],
            {},
            id="without-topics",
        ),
        pytest.param(
            [
                (NewsRatingValue.INTERESTING, None),
                (NewsRatingValue.INTERESTING, _NO_TOPICS),
                (NewsRatingValue.INTERESTING, [NewsTopic.ENERGY]),
            ],
            {NewsTopic.ENERGY: 1},
            id="skips-without-topics",
        ),
        pytest.param(
            [
                *[(NewsRatingValue.INTERESTING, [NewsTopic.ENERGY])] * 3,
                (NewsRatingValue.NOT_INTERESTING, [NewsTopic.ENERGY]),
                (NewsRatingValue.INTERESTING, [NewsTopic.EDUCATION]),
            ],
            {NewsTopic.ENERGY: 2, NewsTopic.EDUCATION: 1},
            id="sum-before-clamp-per-topic",
        ),
        pytest.param(
            [
                (NewsRatingValue.INTERESTING, [NewsTopic.ENERGY, NewsTopic.EDUCATION]),
                (NewsRatingValue.NOT_INTERESTING, [NewsTopic.EDUCATION]),
            ],
            {NewsTopic.ENERGY: 1},
            id="independent-topics",
        ),
    ],
)
def test_calculate_topic_weights_sums_clamps_and_drops_zeroes(
    ratings: list[tuple[str, list[str] | None]], expected: dict[str, int]
) -> None:
    assert calculate_topic_weights(ratings) == expected


def test_calculate_topic_weights_rejects_unknown_rating_value() -> None:
    with pytest.raises(ValueError):
        calculate_topic_weights([("neutral", [NewsTopic.ENERGY])])


def test_calculate_topic_weights_rejects_unknown_topic() -> None:
    with pytest.raises(ValueError):
        calculate_topic_weights([(NewsRatingValue.INTERESTING, ["unknown"])])


def test_calculate_topic_rating_counts_both_signs_without_clamping() -> None:
    ratings: list[tuple[str, list[str] | None]] = [
        (NewsRatingValue.INTERESTING, [NewsTopic.ENERGY, NewsTopic.ENERGY]),
        (NewsRatingValue.INTERESTING, [NewsTopic.ENERGY, NewsTopic.EDUCATION]),
        (NewsRatingValue.NOT_INTERESTING, [NewsTopic.EDUCATION]),
        (NewsRatingValue.NOT_INTERESTING, [NewsTopic.ENERGY]),
        (NewsRatingValue.INTERESTING, None),
    ]

    assert calculate_topic_rating_counts(ratings) == {
        NewsTopic.ENERGY: (2, 1),
        NewsTopic.EDUCATION: (1, 1),
    }


def test_calculate_topic_rating_counts_rejects_unknown_rating_value() -> None:
    with pytest.raises(ValueError):
        calculate_topic_rating_counts([("neutral", [NewsTopic.ENERGY])])
