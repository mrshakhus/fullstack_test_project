from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.guest_session import router as guest_session_router
from app.api.news.schemas import NewsRatingValue
from app.config.base import ApiSettings, Settings
from app.db.models import NewsArticle, NewsRating, NewsTopicWeight, Profile
from app.main import create_app
from app.news_topics import NewsTopic

_ORIGIN = "https://testserver"
_SESSION_PATH = "/api/guest-session"
_PROFILE_PATH = "/api/profile"
_NEWS_PATH = "/api/news"
_DEFAULT_PUBLISHED_AT = datetime(2026, 12, 12, 8, tzinfo=UTC)
_NO_TOPICS: list[NewsTopic] = []

type OpenClient = Callable[[], Awaitable[httpx.AsyncClient]]


@pytest_asyncio.fixture
async def new_client(test_settings: Settings) -> AsyncIterator[OpenClient]:
    """Открывает независимые HTTP-клиенты с раздельными cookie на одном приложении."""
    settings = ApiSettings.model_validate(
        test_settings.model_dump()
        | {"guest_session_secret": SecretStr("synthetic-signing-key-for-integration-only")}
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), AsyncExitStack() as stack:

        async def open_client() -> httpx.AsyncClient:
            client = httpx.AsyncClient(transport=transport, base_url=_ORIGIN)
            return await stack.enter_async_context(client)

        yield open_client


@pytest_asyncio.fixture
async def issued_guest_ids(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[list[UUID]]:
    """Запоминает выданные UUID и удаляет профили с отметками и весами после теста."""
    guest_ids: list[UUID] = []

    def issue_guest_id() -> UUID:
        guest_id = uuid4()
        guest_ids.append(guest_id)
        return guest_id

    monkeypatch.setattr(guest_session_router, "uuid4", issue_guest_id)
    try:
        yield guest_ids
    finally:
        if guest_ids:
            async with session_factory.begin() as cleanup:
                await cleanup.execute(delete(Profile).where(Profile.id.in_(guest_ids)))


@pytest_asyncio.fixture
async def article_urls(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[list[str]]:
    """Удаляет созданные тестом статьи; связанные отметки удаляются каскадом."""
    urls: list[str] = []
    try:
        yield urls
    finally:
        if urls:
            async with session_factory.begin() as cleanup:
                await cleanup.execute(delete(NewsArticle).where(NewsArticle.url.in_(urls)))


async def _start_profile(client: httpx.AsyncClient) -> None:
    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
    assert started.status_code == 204
    saved = await client.put(
        _PROFILE_PATH,
        json={"birth_date": "2000-06-15", "interests": []},
    )
    assert saved.status_code == 201


async def _store_article(
    sessions: async_sessionmaker[AsyncSession],
    urls: list[str],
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
    urls.append(url)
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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
    article_urls: list[str],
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


async def test_rate_article_openapi_documents_contract(new_client: OpenClient) -> None:
    """OpenAPI описывает тело, enum значения и все статусы PUT отметки."""
    client = await new_client()

    schema = (await client.get("/openapi.json")).json()

    operation = schema["paths"][f"{_NEWS_PATH}/{{article_id}}/rating"]["put"]
    assert set(operation["responses"]) == {"204", "401", "403", "404", "409", "422"}
    assert operation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/NewsRatingWrite"
    }
    assert schema["components"]["schemas"]["NewsRatingValue"]["enum"] == [
        value.value for value in NewsRatingValue
    ]
