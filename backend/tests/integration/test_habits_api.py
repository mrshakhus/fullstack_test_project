import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.guest_session import router as guest_session_router
from app.config.base import ApiSettings, Settings
from app.db.models import Habit, HabitCompletion, Profile
from app.main import create_app

ORIGIN = "https://testserver"
HABITS = "/api/habits"
HISTORY_PATH_TEMPLATE = f"{HABITS}/{{habit_id}}/completions"
DAY = "2026-12-10"
ADJACENT_DAY = "2026-12-11"

type OpenClient = Callable[..., Awaitable[httpx.AsyncClient]]


@pytest_asyncio.fixture
async def new_client(
    test_settings: Settings,
    issued_guest_ids: list[UUID],
) -> AsyncIterator[OpenClient]:
    """Открывает независимые HTTP-клиенты с гостевой сессией или без неё."""
    settings = ApiSettings.model_validate(
        test_settings.model_dump() | {"guest_session_secret": SecretStr("x" * 32)}
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), AsyncExitStack() as stack:

        async def open_client(*, start_session: bool = True) -> httpx.AsyncClient:
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, base_url=ORIGIN)
            )
            if start_session:
                response = await client.post("/api/guest-session", headers={"Origin": ORIGIN})
                assert response.status_code == 204
            return client

        yield open_client


@pytest_asyncio.fixture
async def issued_guest_ids(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[list[UUID]]:
    """Запоминает выданные UUID и очищает только данные созданных тестом гостей."""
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
            # Внешний ключ удаляет отметки только у привычек созданных здесь гостей.
            async with session_factory.begin() as cleanup:
                await cleanup.execute(delete(Habit).where(Habit.guest_id.in_(guest_ids)))


async def _create_habit_via_api(client: httpx.AsyncClient) -> str:
    """Сохраняет привычку через HTTP и возвращает её UUID для следующих запросов."""
    response = await client.post(HABITS, json={"name": "Читать"}, headers={"Origin": ORIGIN})
    assert response.status_code == 201
    return str(UUID(response.json()["id"]))


async def test_create_habit_trims_the_name_and_returns_only_public_fields(
    new_client: OpenClient,
) -> None:
    guest = await new_client()

    response = await guest.post(HABITS, json={"name": "  Читать  "}, headers={"Origin": ORIGIN})

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body == {"id": str(UUID(body["id"])), "name": "Читать"}


async def test_guest_without_profile_can_mark_read_and_unmark_a_calendar_day(
    new_client: OpenClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    guest = await new_client()
    empty = await guest.get(HABITS, params={"date": DAY})
    assert empty.status_code == 200
    assert empty.json() == {"date": DAY, "items": [], "next_offset": None}
    habit_id = await _create_habit_via_api(guest)
    history_path = f"{HABITS}/{habit_id}/completions"
    mark_path = f"{history_path}/{DAY}"

    marked = await guest.put(mark_path, headers={"Origin": ORIGIN})
    assert marked.status_code == 204
    assert marked.content == b""
    assert marked.headers["cache-control"] == "no-store"

    for day, expected in ((DAY, True), (ADJACENT_DAY, False)):
        response = await guest.get(HABITS, params={"date": day})
        assert response.status_code == 200
        assert response.json() == {
            "date": day,
            "items": [{"id": habit_id, "name": "Читать", "completed": expected}],
            "next_offset": None,
        }
    async with session_factory() as reader:
        habit = await reader.get(Habit, UUID(habit_id))
        assert habit is not None
        assert await reader.get(Profile, habit.guest_id) is None
        assert await reader.get(HabitCompletion, (habit.id, date.fromisoformat(DAY))) is not None

    for _ in range(2):
        removed = await guest.delete(mark_path, headers={"Origin": ORIGIN})
        assert removed.status_code == 204
        assert removed.content == b""
    history = await guest.get(history_path, params={"from_date": DAY, "to_date": ADJACENT_DAY})
    assert history.status_code == 200
    assert history.json() == {"completed_dates": []}
    async with session_factory() as reader:
        assert await reader.get(HabitCompletion, (UUID(habit_id), date.fromisoformat(DAY))) is None


async def test_parallel_puts_persist_one_mark_for_the_same_day(
    new_client: OpenClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    guest = await new_client()
    habit_id = await _create_habit_via_api(guest)
    mark_path = f"{HABITS}/{habit_id}/completions/{DAY}"

    responses = await asyncio.gather(*(guest.put(mark_path) for _ in range(4)))

    assert [response.status_code for response in responses] == [204] * 4
    async with session_factory() as reader:
        statement = select(HabitCompletion.day).where(HabitCompletion.habit_id == UUID(habit_id))
        assert list(await reader.scalars(statement)) == [date(2026, 12, 10)]


async def test_history_returns_sorted_marks_at_both_inclusive_boundaries(
    new_client: OpenClient,
) -> None:
    guest = await new_client()
    habit_id = await _create_habit_via_api(guest)
    history_path = f"{HABITS}/{habit_id}/completions"
    for day in (ADJACENT_DAY, "2026-12-09", "2026-12-12", DAY):
        assert (await guest.put(f"{history_path}/{day}")).status_code == 204

    history = await guest.get(history_path, params={"from_date": DAY, "to_date": ADJACENT_DAY})

    assert history.status_code == 200
    assert history.json() == {"completed_dates": [DAY, ADJACENT_DAY]}


async def test_habit_pages_are_stable_and_duplicate_names_are_allowed(
    new_client: OpenClient,
) -> None:
    guest = await new_client()
    first = await _create_habit_via_api(guest)
    second = await _create_habit_via_api(guest)
    assert first != second

    for offset, habit_id, expected_next in ((0, first, 1), (1, second, None)):
        page = await guest.get(HABITS, params={"date": DAY, "limit": 1, "offset": offset})
        assert page.status_code == 200
        assert page.json() == {
            "date": DAY,
            "items": [{"id": habit_id, "name": "Читать", "completed": False}],
            "next_offset": expected_next,
        }


async def test_pagination_breaks_creation_time_ties_by_uuid(
    new_client: OpenClient,
    issued_guest_ids: list[UUID],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    guest = await new_client()
    (guest_id,) = issued_guest_ids
    smaller_id = UUID(int=1)
    larger_id = UUID(int=2)
    created_at = datetime(2026, 12, 1, tzinfo=UTC)
    async with session_factory.begin() as writer:
        writer.add_all(
            [
                Habit(id=larger_id, guest_id=guest_id, name="Писать", created_at=created_at),
                Habit(id=smaller_id, guest_id=guest_id, name="Читать", created_at=created_at),
            ]
        )

    first = await guest.get(HABITS, params={"date": DAY, "limit": 1})
    second = await guest.get(HABITS, params={"date": DAY, "limit": 1, "offset": 1})

    assert first.status_code == second.status_code == 200
    assert first.json() == {
        "date": DAY,
        "items": [{"id": str(smaller_id), "name": "Читать", "completed": False}],
        "next_offset": 1,
    }
    assert second.json() == {
        "date": DAY,
        "items": [{"id": str(larger_id), "name": "Писать", "completed": False}],
        "next_offset": None,
    }


async def test_other_guest_cannot_discover_read_or_update_a_habit(new_client: OpenClient) -> None:
    owner = await new_client()
    other = await new_client()
    habit_id = await _create_habit_via_api(owner)
    history_path = f"{HABITS}/{habit_id}/completions"
    params = {"from_date": DAY, "to_date": ADJACENT_DAY}
    assert (await owner.put(f"{history_path}/{DAY}")).status_code == 204

    own_list = await other.get(HABITS, params={"date": DAY})
    assert own_list.status_code == 200
    assert own_list.json()["items"] == []
    for inaccessible_id in (habit_id, str(uuid4())):
        path = f"{HABITS}/{inaccessible_id}/completions"
        responses = [
            await other.get(path, params=params),
            await other.put(f"{path}/{ADJACENT_DAY}"),
            await other.delete(f"{path}/{DAY}"),
        ]
        for response in responses:
            assert response.status_code == 404
            assert response.json() == {"detail": "Привычка не найдена"}
            assert response.headers["cache-control"] == "no-store"
    history = await owner.get(history_path, params=params)
    assert history.status_code == 200
    assert history.json() == {"completed_dates": [DAY]}


@pytest.mark.parametrize(
    ("method", "path_template", "params", "body"),
    [
        pytest.param("GET", HABITS, {"date": DAY}, None, id="list"),
        pytest.param("POST", HABITS, None, {"name": "Писать"}, id="create"),
        pytest.param(
            "GET",
            HISTORY_PATH_TEMPLATE,
            {"from_date": DAY, "to_date": ADJACENT_DAY},
            None,
            id="history",
        ),
        pytest.param("PUT", f"{HISTORY_PATH_TEMPLATE}/{DAY}", None, None, id="mark"),
        pytest.param("DELETE", f"{HISTORY_PATH_TEMPLATE}/{DAY}", None, None, id="unmark"),
    ],
)
async def test_habits_require_a_guest_session(
    new_client: OpenClient,
    method: str,
    path_template: str,
    params: dict[str, str] | None,
    body: dict[str, str] | None,
) -> None:
    owner = await new_client()
    habit_id = await _create_habit_via_api(owner)
    client = await new_client(start_session=False)

    response = await client.request(
        method, path_template.format(habit_id=habit_id), params=params, json=body
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "GuestSession"
    assert response.headers["cache-control"] == "no-store"


async def test_foreign_origin_cannot_create_or_change_habits(new_client: OpenClient) -> None:
    guest = await new_client()
    habit_id = await _create_habit_via_api(guest)
    history_path = f"{HABITS}/{habit_id}/completions"
    assert (await guest.put(f"{history_path}/{DAY}")).status_code == 204
    other_origin = {"Origin": "https://other.invalid"}

    for response in (
        await guest.post(HABITS, json={"name": "Писать"}, headers=other_origin),
        await guest.put(f"{history_path}/{ADJACENT_DAY}", headers=other_origin),
        await guest.delete(f"{history_path}/{DAY}", headers=other_origin),
    ):
        assert response.status_code == 403
        assert response.headers["cache-control"] == "no-store"
    daily = await guest.get(HABITS, params={"date": DAY})
    assert daily.status_code == 200
    assert daily.json()["items"] == [{"id": habit_id, "name": "Читать", "completed": True}]
    history = await guest.get(history_path, params={"from_date": DAY, "to_date": ADJACENT_DAY})
    assert history.status_code == 200
    assert history.json() == {"completed_dates": [DAY]}


def _assert_validation_error(
    response: httpx.Response, location: list[str], *, error_type: str, reason: str | None = None
) -> None:
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    (error,) = response.json()["detail"]
    assert error["loc"] == location
    assert error["type"] == error_type
    if reason is not None:
        assert reason in error["msg"]


@pytest.mark.parametrize(
    ("body", "field", "error_type"),
    [
        pytest.param({"name": "   "}, "name", "string_too_short", id="blank-name"),
        pytest.param({"name": "x" * 101}, "name", "string_too_long", id="long-name"),
        pytest.param({"name": "Читать\u0000"}, "name", "string_pattern_mismatch", id="nul-in-name"),
        pytest.param(
            {"name": "Читать", "guest_id": str(UUID(int=1))},
            "guest_id",
            "extra_forbidden",
            id="owner-id-in-body",
        ),
    ],
)
async def test_create_rejects_invalid_body_without_writing(
    new_client: OpenClient, body: dict[str, str], field: str, error_type: str
) -> None:
    guest = await new_client()
    existing_id = await _create_habit_via_api(guest)

    response = await guest.post(HABITS, json=body)

    _assert_validation_error(response, ["body", field], error_type=error_type)
    daily = await guest.get(HABITS, params={"date": DAY})
    assert daily.status_code == 200
    assert daily.json()["items"] == [{"id": existing_id, "name": "Читать", "completed": False}]


@pytest.mark.parametrize(
    ("params", "field", "error_type"),
    [
        pytest.param(
            {"date": "2026-02-30"}, "date", "date_from_datetime_parsing", id="invalid-day"
        ),
        pytest.param({"date": DAY, "limit": 101}, "limit", "less_than_equal", id="limit-too-high"),
    ],
)
async def test_list_rejects_invalid_query(
    new_client: OpenClient, params: dict[str, str | int], field: str, error_type: str
) -> None:
    guest = await new_client()

    response = await guest.get(HABITS, params=params)

    _assert_validation_error(response, ["query", field], error_type=error_type)


@pytest.mark.parametrize(
    ("path_template", "field", "error_type"),
    [
        pytest.param(
            f"{HISTORY_PATH_TEMPLATE}/1796860800",
            "date",
            "value_error",
            id="timestamp-instead-of-day",
        ),
        pytest.param(
            f"{HABITS}/invalid/completions/{DAY}", "habit_id", "uuid_parsing", id="invalid-habit-id"
        ),
    ],
)
async def test_mark_rejects_invalid_path_without_writing(
    new_client: OpenClient,
    session_factory: async_sessionmaker[AsyncSession],
    path_template: str,
    field: str,
    error_type: str,
) -> None:
    guest = await new_client()
    habit_id = await _create_habit_via_api(guest)

    response = await guest.put(path_template.format(habit_id=habit_id))

    _assert_validation_error(response, ["path", field], error_type=error_type)
    async with session_factory() as reader:
        assert not list(await reader.scalars(select(HabitCompletion.day)))


@pytest.mark.parametrize(
    ("start", "end", "reason"),
    [
        pytest.param(ADJACENT_DAY, DAY, "Конец периода не может быть раньше начала", id="reversed"),
        pytest.param(
            "2026-12-01",
            "2027-01-01",
            "История доступна не более чем за 31 день",
            id="over-31-days",
        ),
    ],
)
async def test_history_explains_why_range_is_invalid(
    new_client: OpenClient, start: str, end: str, reason: str
) -> None:
    guest = await new_client()
    habit_id = await _create_habit_via_api(guest)

    response = await guest.get(
        f"{HABITS}/{habit_id}/completions", params={"from_date": start, "to_date": end}
    )

    _assert_validation_error(response, ["query"], error_type="value_error", reason=reason)
