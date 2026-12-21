import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.news.schemas import NewsRatingValue
from app.db.models import NewsArticle, NewsRating, NewsTopicWeight
from app.news_topics import NewsTopic

_ORIGIN = "https://testserver"
_SESSION_PATH = "/api/guest-session"
_PROFILE_PATH = "/api/profile"
_NEWS_PATH = "/api/news"
_ADAPTATION_PATH = f"{_NEWS_PATH}/adaptation"
_DEFAULT_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)
_NO_TOPICS: list[NewsTopic] = []

type OpenClient = Callable[[], Awaitable[httpx.AsyncClient]]


async def _start_profile(
    client: httpx.AsyncClient, *, interests: tuple[NewsTopic, ...] = ()
) -> None:
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    saved = await client.put(
        _PROFILE_PATH,
        json={"birth_date": "2000-06-15", "interests": list(interests)},
    )
    assert saved.status_code == 201


async def _store_article(
    sessions: async_sessionmaker[AsyncSession],
    urls: set[str],
    *,
    topics: list[NewsTopic] | None = None,
) -> UUID:
    url = f"https://www.sciencedaily.com/releases/{uuid4().hex}.htm"
    article = NewsArticle(
        url=url,
        source="Science Daily",
        title="Sample",
        published_at=_DEFAULT_PUBLISHED_AT,
        news_topics=None if topics is None else [topic.value for topic in topics],
    )
    async with sessions.begin() as session:
        session.add(article)
        await session.flush()
        article_id = article.id
    urls.add(url)
    return article_id


def _rating_path(article_id: UUID) -> str:
    return f"{_NEWS_PATH}/{article_id}/rating"


async def _read_ratings(
    sessions: async_sessionmaker[AsyncSession],
) -> dict[tuple[UUID, UUID], NewsRating]:
    async with sessions() as reader:
        rows = await reader.scalars(select(NewsRating))
        return {(row.profile_id, row.article_id): row for row in rows}


async def _read_weights(
    sessions: async_sessionmaker[AsyncSession], profile_id: UUID
) -> dict[NewsTopic, int]:
    async with sessions() as reader:
        rows = await reader.execute(
            select(NewsTopicWeight.topic, NewsTopicWeight.weight).where(
                NewsTopicWeight.profile_id == profile_id
            )
        )
        return {NewsTopic(topic): weight for topic, weight in rows}


async def test_rating_creates_repeats_and_changes_rating_and_weights(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """PUT сохраняет отметку, повтор идемпотентен, смена меняет знак весов тем."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(
        session_factory,
        article_urls,
        topics=[NewsTopic.ENERGY, NewsTopic.ENERGY, NewsTopic.AI_AND_COMPUTING],
    )
    path = _rating_path(article_id)

    first = await client.put(
        path, json={"value": NewsRatingValue.INTERESTING}, headers={"Origin": _ORIGIN}
    )

    assert first.status_code == 204
    assert first.content == b""
    assert first.headers["cache-control"] == "no-store"
    ratings = await _read_ratings(session_factory)
    assert set(ratings) == {(guest_id, article_id)}
    rating = ratings[(guest_id, article_id)]
    assert rating.value == NewsRatingValue.INTERESTING
    assert rating.updated_at.tzinfo is not None
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 1,
        NewsTopic.AI_AND_COMPUTING: 1,
    }

    repeated = await client.put(
        path, json={"value": NewsRatingValue.INTERESTING}, headers={"Origin": _ORIGIN}
    )
    assert repeated.status_code == 204
    assert set(await _read_ratings(session_factory)) == {(guest_id, article_id)}
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 1,
        NewsTopic.AI_AND_COMPUTING: 1,
    }

    changed = await client.put(
        path, json={"value": NewsRatingValue.NOT_INTERESTING}, headers={"Origin": _ORIGIN}
    )
    assert changed.status_code == 204
    assert (await _read_ratings(session_factory))[
        (guest_id, article_id)
    ].value == NewsRatingValue.NOT_INTERESTING
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: -1,
        NewsTopic.AI_AND_COMPUTING: -1,
    }


async def test_weights_are_recomputed_from_all_ratings_and_clamped(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """После насыщения и смены отметки веса считаются заново, нулевые не хранятся."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    first = await _store_article(
        session_factory, article_urls, topics=[NewsTopic.ENERGY, NewsTopic.EDUCATION]
    )
    second = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    third = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    fourth = await _store_article(session_factory, article_urls, topics=[NewsTopic.EDUCATION])

    for article_id in (first, second, third):
        response = await client.put(
            _rating_path(article_id),
            json={"value": NewsRatingValue.INTERESTING},
            headers={"Origin": _ORIGIN},
        )
        assert response.status_code == 204
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 2,
        NewsTopic.EDUCATION: 1,
    }

    changed = await client.put(
        _rating_path(third),
        json={"value": NewsRatingValue.NOT_INTERESTING},
        headers={"Origin": _ORIGIN},
    )
    assert changed.status_code == 204
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 1,
        NewsTopic.EDUCATION: 1,
    }

    cancelled = await client.put(
        _rating_path(fourth),
        json={"value": NewsRatingValue.NOT_INTERESTING},
        headers={"Origin": _ORIGIN},
    )
    assert cancelled.status_code == 204
    assert await _read_weights(session_factory, guest_id) == {NewsTopic.ENERGY: 1}


async def test_profiles_have_independent_ratings_and_weights(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Отметки и веса одного профиля не меняются от действий другого на той же статье."""
    owner = await new_client()
    other = await new_client()
    await _start_profile(owner)
    owner_id = issued_guest_ids[-1]
    await _start_profile(other)
    other_id = issued_guest_ids[-1]
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    path = _rating_path(article_id)

    assert (
        await owner.put(
            path, json={"value": NewsRatingValue.INTERESTING}, headers={"Origin": _ORIGIN}
        )
    ).status_code == 204
    assert await _read_weights(session_factory, other_id) == {}
    assert (
        await other.put(
            path, json={"value": NewsRatingValue.NOT_INTERESTING}, headers={"Origin": _ORIGIN}
        )
    ).status_code == 204

    assert await _read_weights(session_factory, owner_id) == {NewsTopic.ENERGY: 1}
    assert await _read_weights(session_factory, other_id) == {NewsTopic.ENERGY: -1}
    ratings = await _read_ratings(session_factory)
    assert ratings[(owner_id, article_id)].value == NewsRatingValue.INTERESTING
    assert ratings[(other_id, article_id)].value == NewsRatingValue.NOT_INTERESTING


async def test_parallel_ratings_for_one_profile_are_serialized(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Параллельные PUT разных статей одного профиля не теряют отметки при пересчёте веса."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_ids = [
        await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
        for _ in range(3)
    ]
    values = [
        NewsRatingValue.INTERESTING,
        NewsRatingValue.INTERESTING,
        NewsRatingValue.NOT_INTERESTING,
    ]

    responses = await asyncio.gather(
        *(
            client.put(
                _rating_path(article_id),
                json={"value": value},
                headers={"Origin": _ORIGIN},
            )
            for article_id, value in zip(article_ids, values, strict=True)
        )
    )

    assert [response.status_code for response in responses] == [204, 204, 204]
    ratings = await _read_ratings(session_factory)
    assert set(ratings) == {(guest_id, article_id) for article_id in article_ids}
    for article_id, value in zip(article_ids, values, strict=True):
        assert ratings[(guest_id, article_id)].value == value
    assert await _read_weights(session_factory, guest_id) == {NewsTopic.ENERGY: 1}


async def test_removing_rating_recalculates_weights_from_remaining_ratings(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Снятие отметки после насыщения точно пересчитывает веса и идемпотентно."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    first = await _store_article(
        session_factory, article_urls, topics=[NewsTopic.ENERGY, NewsTopic.EDUCATION]
    )
    second = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    third = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    for article_id in (first, second, third):
        response = await client.put(
            _rating_path(article_id),
            json={"value": NewsRatingValue.INTERESTING},
            headers={"Origin": _ORIGIN},
        )
        assert response.status_code == 204
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 2,
        NewsTopic.EDUCATION: 1,
    }

    removed = await client.delete(_rating_path(third), headers={"Origin": _ORIGIN})
    assert removed.status_code == 204
    assert removed.content == b""
    assert removed.headers["cache-control"] == "no-store"
    ratings = await _read_ratings(session_factory)
    assert set(ratings) == {(guest_id, first), (guest_id, second)}
    # Остаются две отметки по energy: вес остаётся 2, а не 1 от вычитания из насыщенного.
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 2,
        NewsTopic.EDUCATION: 1,
    }

    repeated = await client.delete(_rating_path(third), headers={"Origin": _ORIGIN})
    assert repeated.status_code == 204
    assert set(await _read_ratings(session_factory)) == {(guest_id, first), (guest_id, second)}
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 2,
        NewsTopic.EDUCATION: 1,
    }

    removed_second = await client.delete(_rating_path(second), headers={"Origin": _ORIGIN})
    assert removed_second.status_code == 204
    assert await _read_weights(session_factory, guest_id) == {
        NewsTopic.ENERGY: 1,
        NewsTopic.EDUCATION: 1,
    }

    removed_first = await client.delete(_rating_path(first), headers={"Origin": _ORIGIN})
    assert removed_first.status_code == 204
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


async def test_removing_rating_affects_only_own_profile(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Снятие отметки одним профилем не меняет отметки и веса другого профиля."""
    owner = await new_client()
    other = await new_client()
    await _start_profile(owner)
    owner_id = issued_guest_ids[-1]
    await _start_profile(other)
    other_id = issued_guest_ids[-1]
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    path = _rating_path(article_id)
    for client in (owner, other):
        rated = await client.put(
            path, json={"value": NewsRatingValue.INTERESTING}, headers={"Origin": _ORIGIN}
        )
        assert rated.status_code == 204

    removed = await owner.delete(path, headers={"Origin": _ORIGIN})

    assert removed.status_code == 204
    assert set(await _read_ratings(session_factory)) == {(other_id, article_id)}
    assert await _read_weights(session_factory, owner_id) == {}
    assert await _read_weights(session_factory, other_id) == {NewsTopic.ENERGY: 1}


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"value": "neutral"}, id="unknown-value"),
        pytest.param({}, id="missing-value"),
        pytest.param({"value": NewsRatingValue.INTERESTING, "extra": True}, id="extra-field"),
    ],
)
async def test_invalid_rating_payload_is_rejected_without_saving(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    payload: dict[str, object],
) -> None:
    """Неизвестное значение, отсутствие value и лишнее поле дают 422 без записи отметки."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.put(_rating_path(article_id), json=payload, headers={"Origin": _ORIGIN})

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


async def test_rating_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без гостевой cookie запись отклоняется с 401 и ничего не сохраняет."""
    client = await new_client()
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.put(
        _rating_path(article_id),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Требуется гостевая сессия"}
    assert response.headers["www-authenticate"] == "GuestSession"
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}


async def test_rating_rejects_cross_origin_write_without_saving(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Чужой Origin даёт 403 и не создаёт отметку или веса."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.put(
        _rating_path(article_id),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": "https://other.example"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Недопустимый источник запроса"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


async def test_rating_requires_saved_profile(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без сохранённого профиля отметка отклоняется с 404 и не сохраняется."""
    client = await new_client()
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.put(
        _rating_path(article_id),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Профиль не найден"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}


async def test_removing_rating_requires_guest_session(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без гостевой cookie снятие отметки отклоняется с 401 и ничего не меняет."""
    client = await new_client()
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.delete(_rating_path(article_id), headers={"Origin": _ORIGIN})

    assert response.status_code == 401
    assert response.json() == {"detail": "Требуется гостевая сессия"}
    assert response.headers["www-authenticate"] == "GuestSession"
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}


async def test_removing_rating_rejects_cross_origin_write_without_changes(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Чужой Origin даёт 403 и не удаляет существующую отметку или веса."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    path = _rating_path(article_id)
    rated = await client.put(
        path, json={"value": NewsRatingValue.INTERESTING}, headers={"Origin": _ORIGIN}
    )
    assert rated.status_code == 204

    response = await client.delete(path, headers={"Origin": "https://other.example"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Недопустимый источник запроса"}
    assert response.headers["cache-control"] == "no-store"
    assert set(await _read_ratings(session_factory)) == {(guest_id, article_id)}
    assert await _read_weights(session_factory, guest_id) == {NewsTopic.ENERGY: 1}


async def test_removing_rating_requires_saved_profile(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Без сохранённого профиля снятие отметки отклоняется с 404."""
    client = await new_client()
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])

    response = await client.delete(_rating_path(article_id), headers={"Origin": _ORIGIN})

    assert response.status_code == 404
    assert response.json() == {"detail": "Профиль не найден"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}


async def test_removing_rating_rejects_unknown_article(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Снятие отметки с неизвестной статьи даёт 404 и ничего не меняет."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids

    response = await client.delete(_rating_path(uuid4()), headers={"Origin": _ORIGIN})

    assert response.status_code == 404
    assert response.json() == {"detail": "Статья не найдена"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


async def test_rating_rejects_unknown_article(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Неизвестный UUID статьи даёт 404 и не сохраняет отметку."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids

    response = await client.put(
        _rating_path(uuid4()),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Статья не найдена"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


@pytest.mark.parametrize("topics", [None, _NO_TOPICS], ids=["unmarked", "empty"])
async def test_rating_rejects_article_without_topics(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
    topics: list[NewsTopic] | None,
) -> None:
    """Статья с news_topics null или [] даёт 409 и не сохраняет отметку."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(session_factory, article_urls, topics=topics)

    response = await client.put(
        _rating_path(article_id),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": _ORIGIN},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Нельзя оценить статью без тем"}
    assert response.headers["cache-control"] == "no-store"
    assert await _read_ratings(session_factory) == {}
    assert await _read_weights(session_factory, guest_id) == {}


async def test_reset_adaptation_clears_only_own_ratings_and_weights(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Сброс сохраняет интересы и данные другого профиля, повторный сброс безопасен."""
    owner = await new_client()
    other = await new_client()
    await _start_profile(owner, interests=(NewsTopic.EDUCATION,))
    await _start_profile(other)
    owner_id, other_id = issued_guest_ids
    energy = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    education = await _store_article(session_factory, article_urls, topics=[NewsTopic.EDUCATION])
    for client, article_id, value in (
        (owner, energy, NewsRatingValue.INTERESTING),
        (owner, education, NewsRatingValue.NOT_INTERESTING),
        (other, energy, NewsRatingValue.NOT_INTERESTING),
    ):
        rated = await client.put(
            _rating_path(article_id), json={"value": value}, headers={"Origin": _ORIGIN}
        )
        assert rated.status_code == 204
    assert await _read_weights(session_factory, owner_id) == {
        NewsTopic.ENERGY: 1,
        NewsTopic.EDUCATION: -1,
    }

    for _ in range(2):
        response = await owner.delete(_ADAPTATION_PATH, headers={"Origin": _ORIGIN})

        assert response.status_code == 204
        assert response.content == b""
        assert response.headers["cache-control"] == "no-store"
        ratings = await _read_ratings(session_factory)
        assert set(ratings) == {(other_id, energy)}
        assert ratings[(other_id, energy)].value == NewsRatingValue.NOT_INTERESTING
        assert await _read_weights(session_factory, owner_id) == {}
        assert await _read_weights(session_factory, other_id) == {NewsTopic.ENERGY: -1}
        profile = await owner.get(_PROFILE_PATH)
        assert profile.status_code == 200
        assert profile.json()["interests"] == [NewsTopic.EDUCATION]


@pytest.mark.parametrize(
    ("start_session", "status_code", "detail", "challenge"),
    [
        (False, 401, "Требуется гостевая сессия", "GuestSession"),
        (True, 404, "Профиль не найден", None),
    ],
    ids=["no-session", "no-profile"],
)
async def test_reset_adaptation_requires_saved_guest_profile(
    new_client: OpenClient,
    start_session: bool,
    status_code: int,
    detail: str,
    challenge: str | None,
) -> None:
    """Без сессии и без профиля API возвращает разные ошибки."""
    client = await new_client()
    if start_session:
        started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
        assert started.status_code == 204

    response = await client.delete(_ADAPTATION_PATH, headers={"Origin": _ORIGIN})

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert response.headers.get("www-authenticate") == challenge
    assert response.headers["cache-control"] == "no-store"


async def test_reset_adaptation_rejects_cross_origin_without_changes(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
    article_urls: set[str],
) -> None:
    """Сброс с чужим Origin сохраняет отметки и веса профиля."""
    client = await new_client()
    await _start_profile(client)
    (guest_id,) = issued_guest_ids
    article_id = await _store_article(session_factory, article_urls, topics=[NewsTopic.ENERGY])
    rated = await client.put(
        _rating_path(article_id),
        json={"value": NewsRatingValue.INTERESTING},
        headers={"Origin": _ORIGIN},
    )
    assert rated.status_code == 204

    response = await client.delete(_ADAPTATION_PATH, headers={"Origin": "https://other.example"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Недопустимый источник запроса"}
    assert response.headers["cache-control"] == "no-store"
    ratings = await _read_ratings(session_factory)
    assert set(ratings) == {(guest_id, article_id)}
    assert ratings[(guest_id, article_id)].value == NewsRatingValue.INTERESTING
    assert await _read_weights(session_factory, guest_id) == {NewsTopic.ENERGY: 1}


async def test_rating_openapi_documents_contract(new_client: OpenClient) -> None:
    """OpenAPI описывает тело и статусы PUT, а также статусы DELETE отметки."""
    client = await new_client()

    schema = (await client.get("/openapi.json")).json()

    operations = schema["paths"][f"{_NEWS_PATH}/{{article_id}}/rating"]
    operation = operations["put"]
    assert set(operation["responses"]) == {"204", "401", "403", "404", "409", "422"}
    assert operation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/NewsRatingWrite"
    }
    assert schema["components"]["schemas"]["NewsRatingValue"]["enum"] == [
        value.value for value in NewsRatingValue
    ]
    delete_operation = operations["delete"]
    assert set(delete_operation["responses"]) == {"204", "401", "403", "404", "422"}
    assert "requestBody" not in delete_operation


async def test_reset_adaptation_openapi_documents_contract(new_client: OpenClient) -> None:
    """OpenAPI описывает сброс без тела запроса и ответа 204."""
    client = await new_client()
    schema = (await client.get("/openapi.json")).json()

    operation = schema["paths"][_ADAPTATION_PATH]["delete"]
    assert set(operation["responses"]) == {"204", "401", "403", "404"}
    assert "requestBody" not in operation
    assert "content" not in operation["responses"]["204"]
