import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from http.cookies import SimpleCookie
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.guest_session import dependencies
from app.api.guest_session import router as guest_session_router
from app.api.profile import router as profile_router
from app.api.profile.service import ZodiacSign
from app.config.base import ApiSettings, Settings
from app.db.models import Profile
from app.main import create_app
from app.news_topics import NewsTopic

_ORIGIN = "https://testserver"
_COOKIE = "guest_session"
_SESSION_PATH = "/api/guest-session"
_PROFILE_PATH = "/api/profile"
_SESSION_LIFETIME = 2_592_000

type OpenClient = Callable[[], Awaitable[httpx.AsyncClient]]


@dataclass(frozen=True)
class Guest:
    client: httpx.AsyncClient
    profile_id: UUID


type OpenGuest = Callable[[], Awaitable[Guest]]


@pytest.fixture(autouse=True)
def freeze_profile_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """API считает возраст на фиксированную дату, независимо от дня запуска."""
    fixed = datetime(2026, 6, 15, 12, tzinfo=UTC)

    def fixed_now(tz: tzinfo | None = None) -> datetime:
        return fixed.replace(tzinfo=None) if tz is None else fixed.astimezone(tz)

    monkeypatch.setattr(profile_router, "datetime", SimpleNamespace(now=fixed_now))


@pytest_asyncio.fixture
async def issued_guest_ids(
    monkeypatch: pytest.MonkeyPatch, session_factory: async_sessionmaker[AsyncSession]
) -> AsyncIterator[list[UUID]]:
    """Запоминает выданные в тесте UUID, не разбирая внутренний формат cookie."""
    issued: list[UUID] = []

    def issue_uuid() -> UUID:
        guest_id = uuid4()
        issued.append(guest_id)
        return guest_id

    monkeypatch.setattr(guest_session_router, "uuid4", issue_uuid)
    try:
        yield issued
    finally:
        if issued:
            async with session_factory.begin() as cleanup:
                await cleanup.execute(delete(Profile).where(Profile.id.in_(issued)))


@pytest_asyncio.fixture
async def new_client(
    test_settings: Settings, issued_guest_ids: list[UUID]
) -> AsyncIterator[OpenClient]:
    """Открывает клиенты с раздельными cookie на одном тестовом приложении."""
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


@pytest.fixture
def new_guest(new_client: OpenClient, issued_guest_ids: list[UUID]) -> OpenGuest:
    """Открывает новую сессию; профиль не создаётся до вызова PUT в тесте."""

    async def open_guest() -> Guest:
        client = await new_client()
        before = len(issued_guest_ids)
        response = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})
        assert response.status_code == 204
        assert client.cookies.get(_COOKIE) is not None
        assert len(issued_guest_ids) == before + 1
        return Guest(client=client, profile_id=issued_guest_ids[-1])

    return open_guest


async def _read_profiles(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[UUID, Profile]:
    async with session_factory() as reader:
        return {profile.id: profile for profile in await reader.scalars(select(Profile))}


async def test_guest_session_issues_cookie_once_without_creating_profile(
    new_client: OpenClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    client = await new_client()

    started = await client.post(_SESSION_PATH, headers={"Origin": _ORIGIN})

    assert started.status_code == 204
    assert started.content == b""
    assert started.headers["cache-control"] == "no-store"
    cookie = SimpleCookie(started.headers["set-cookie"])[_COOKIE]
    assert cookie["httponly"]
    assert cookie["secure"]
    assert cookie["samesite"].lower() == "lax"
    assert cookie["max-age"] == str(_SESSION_LIFETIME)
    assert client.cookies.get(_COOKIE) == cookie.value

    resumed = await client.post(_SESSION_PATH)

    assert resumed.status_code == 204
    assert "set-cookie" not in resumed.headers
    assert client.cookies.get(_COOKIE) == cookie.value
    assert await _read_profiles(session_factory) == {}


async def test_get_profile_without_session_requires_authorization(new_client: OpenClient) -> None:
    client = await new_client()

    response = await client.get(_PROFILE_PATH)

    assert response.status_code == 401
    assert response.json() == {"detail": "Требуется гостевая сессия"}
    assert response.headers["www-authenticate"] == "GuestSession"
    assert response.headers["cache-control"] == "no-store"


async def test_get_profile_before_first_save_returns_not_found(new_guest: OpenGuest) -> None:
    guest = await new_guest()

    response = await guest.client.get(_PROFILE_PATH)

    assert response.status_code == 404
    assert response.json() == {"detail": "Профиль не найден"}
    assert response.headers["cache-control"] == "no-store"


async def test_saves_and_reads_all_interest_codes(
    new_guest: OpenGuest, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    guest = await new_guest()
    codes = list(NewsTopic)
    assert codes
    payload = {"birth_date": "2000-06-15", "interests": codes}
    expected = {**payload, "age": 26, "zodiac_sign": ZodiacSign.GEMINI}

    saved = await guest.client.put(_PROFILE_PATH, json=payload)
    loaded = await guest.client.get(_PROFILE_PATH)

    assert saved.status_code == 201
    assert saved.json() == expected
    assert saved.headers["cache-control"] == "no-store"
    assert loaded.status_code == 200
    assert loaded.json() == expected
    assert loaded.headers["cache-control"] == "no-store"
    profiles = await _read_profiles(session_factory)
    assert set(profiles) == {guest.profile_id}
    assert profiles[guest.profile_id].birth_date == date(2000, 6, 15)
    assert profiles[guest.profile_id].interests == codes


async def test_two_guests_only_read_and_update_their_own_profiles(
    new_guest: OpenGuest, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    first = await new_guest()
    second = await new_guest()
    assert first.profile_id != second.profile_id
    first_data = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    second_data = {"birth_date": "2000-06-15", "interests": [NewsTopic.ENERGY]}
    assert (await first.client.put(_PROFILE_PATH, json=first_data)).status_code == 201
    assert (await second.client.get(_PROFILE_PATH)).status_code == 404
    assert (await second.client.put(_PROFILE_PATH, json=second_data)).status_code == 201

    updated_data = {**first_data, "interests": []}
    updated = await first.client.put(_PROFILE_PATH, json=updated_data)
    first_loaded = await first.client.get(_PROFILE_PATH)
    second_loaded = await second.client.get(_PROFILE_PATH)

    assert updated.status_code == 200
    assert updated.json() == {**updated_data, "age": 26, "zodiac_sign": ZodiacSign.GEMINI}
    assert first_loaded.status_code == second_loaded.status_code == 200
    assert first_loaded.json() == updated.json()
    assert second_loaded.json() == {**second_data, "age": 26, "zodiac_sign": ZodiacSign.GEMINI}

    spoofed = await first.client.put(
        _PROFILE_PATH,
        json={**first_data, "id": str(second.profile_id)},
    )

    assert spoofed.status_code == 422
    profiles = await _read_profiles(session_factory)
    assert {key: value.interests for key, value in profiles.items()} == {
        first.profile_id: [],
        second.profile_id: [NewsTopic.ENERGY],
    }


async def test_concurrent_and_repeated_put_keep_one_profile(
    new_guest: OpenGuest, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    guest = await new_guest()
    payload = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    expected = {**payload, "age": 26, "zodiac_sign": ZodiacSign.GEMINI}

    responses = await asyncio.gather(
        guest.client.put(_PROFILE_PATH, json=payload), guest.client.put(_PROFILE_PATH, json=payload)
    )
    repeated = await guest.client.put(_PROFILE_PATH, json=payload)

    assert sorted(response.status_code for response in responses) == [200, 201]
    assert [response.json() for response in responses] == [expected, expected]
    assert repeated.status_code == 200
    assert repeated.json() == expected
    profiles = await _read_profiles(session_factory)
    assert set(profiles) == {guest.profile_id}
    assert profiles[guest.profile_id].interests == [NewsTopic.SPACE_AND_ASTRONOMY]


@pytest.mark.parametrize(
    ("invalid_fields", "location", "error_type", "message"),
    [
        pytest.param(
            {"birth_date": "2026-06-16"},
            ["body", "birth_date"],
            "value_error",
            "Дата рождения не может быть позже даты расчёта",
            id="future-birth-date",
        ),
        pytest.param(
            {"interests": ["unknown"]},
            ["body", "interests", 0],
            "enum",
            None,
            id="unknown-interest",
        ),
        pytest.param(
            {
                "interests": [
                    NewsTopic.SPACE_AND_ASTRONOMY,
                    NewsTopic.ENERGY,
                    NewsTopic.SPACE_AND_ASTRONOMY,
                ]
            },
            ["body", "interests"],
            "value_error",
            "Коды интересов не должны повторяться",
            id="duplicate-interest",
        ),
        pytest.param(
            {"id": "00000000-0000-4000-8000-000000000001"},
            ["body", "id"],
            "extra_forbidden",
            None,
            id="extra-id",
        ),
    ],
)
async def test_invalid_put_explains_rejection_and_preserves_saved_profile(
    new_guest: OpenGuest,
    session_factory: async_sessionmaker[AsyncSession],
    invalid_fields: dict[str, object],
    location: list[str | int],
    error_type: str,
    message: str | None,
) -> None:
    guest = await new_guest()
    saved = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    assert (await guest.client.put(_PROFILE_PATH, json=saved)).status_code == 201
    changed = {"birth_date": "2001-06-15", "interests": [NewsTopic.ENERGY]}

    response = await guest.client.put(_PROFILE_PATH, json=changed | invalid_fields)

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    errors: list[dict[str, object]] = response.json()["detail"]
    assert [(error["loc"], error["type"]) for error in errors] == [(location, error_type)]
    if message is not None:
        assert message in str(errors[0]["msg"])
    profiles = await _read_profiles(session_factory)
    assert set(profiles) == {guest.profile_id}
    assert profiles[guest.profile_id].birth_date == date(2000, 6, 15)
    assert profiles[guest.profile_id].interests == [NewsTopic.SPACE_AND_ASTRONOMY]


async def test_tampered_cookie_cannot_read_or_change_saved_profile(
    new_guest: OpenGuest, new_client: OpenClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    guest = await new_guest()
    other = await new_client()
    payload = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    assert (await guest.client.put(_PROFILE_PATH, json=payload)).status_code == 201
    token = guest.client.cookies.get(_COOKIE)
    assert token is not None
    other.cookies.set(_COOKIE, token[:-1] + ("0" if token[-1] != "0" else "1"))

    denied_read = await other.get(_PROFILE_PATH)
    denied_write = await other.put(_PROFILE_PATH, json={**payload, "interests": []})

    assert denied_read.status_code == denied_write.status_code == 401
    assert denied_read.json() == denied_write.json() == {"detail": "Требуется гостевая сессия"}
    profiles = await _read_profiles(session_factory)
    assert set(profiles) == {guest.profile_id}
    assert profiles[guest.profile_id].interests == [NewsTopic.SPACE_AND_ASTRONOMY]


async def test_expired_cookie_cannot_read_saved_profile(
    new_guest: OpenGuest, monkeypatch: pytest.MonkeyPatch
) -> None:
    issued_at = 1_800_000_000
    monkeypatch.setattr(guest_session_router, "time", lambda: float(issued_at))
    monkeypatch.setattr(dependencies, "time", lambda: float(issued_at))
    guest = await new_guest()
    payload = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    assert (await guest.client.put(_PROFILE_PATH, json=payload)).status_code == 201

    monkeypatch.setattr(dependencies, "time", lambda: float(issued_at + _SESSION_LIFETIME))
    response = await guest.client.get(_PROFILE_PATH)

    assert response.status_code == 401
    assert response.json() == {"detail": "Требуется гостевая сессия"}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("POST", _SESSION_PATH, id="guest-session"),
        pytest.param("PUT", _PROFILE_PATH, id="profile"),
    ],
)
async def test_cross_origin_write_is_rejected_without_changing_profile(
    new_guest: OpenGuest, session_factory: async_sessionmaker[AsyncSession], method: str, path: str
) -> None:
    guest = await new_guest()
    payload = {"birth_date": "2000-06-15", "interests": [NewsTopic.SPACE_AND_ASTRONOMY]}
    assert (await guest.client.put(_PROFILE_PATH, json=payload)).status_code == 201
    external = {"Origin": "https://other.example"}
    body = {**payload, "interests": []} if method == "PUT" else None

    response = await guest.client.request(method, path, headers=external, json=body)

    assert response.status_code == 403
    assert response.json() == {"detail": "Недопустимый источник запроса"}
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    profiles = await _read_profiles(session_factory)
    assert set(profiles) == {guest.profile_id}
    assert profiles[guest.profile_id].interests == [NewsTopic.SPACE_AND_ASTRONOMY]
