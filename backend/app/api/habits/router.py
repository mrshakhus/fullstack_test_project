from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.guest_session.dependencies import require_guest_id, require_same_origin
from app.api.habits.schemas import (
    CalendarDate,
    HabitCreate,
    HabitHistoryQuery,
    HabitHistoryRead,
    HabitListQuery,
    HabitListRead,
    HabitRead,
)
from app.api.habits.service import HabitNotFoundError, HabitService
from app.db.session import get_async_session

router = APIRouter(
    prefix="/api/habits",
    tags=["habits"],
    responses={401: {"description": "Нет действующей сессии"}},
)

GuestId = Annotated[UUID, Depends(require_guest_id)]
DatabaseSession = Annotated[AsyncSession, Depends(get_async_session)]
_FORBIDDEN = {"description": "Недопустимый источник запроса"}
_NOT_FOUND = {"description": "Привычка не найдена"}


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_same_origin)],
    responses={403: _FORBIDDEN},
)
async def create_habit(data: HabitCreate, guest_id: GuestId, session: DatabaseSession) -> HabitRead:
    return await HabitService(session).create(guest_id, data.name, commit=True)


@router.get("")
async def list_habits(
    query: Annotated[HabitListQuery, Query()], guest_id: GuestId, session: DatabaseSession
) -> HabitListRead:
    return await HabitService(session).list_for_day(
        guest_id, query.date, limit=query.limit, offset=query.offset
    )


@router.put(
    "/{habit_id}/completions/{date}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_same_origin)],
    responses={403: _FORBIDDEN, 404: _NOT_FOUND},
)
async def mark_habit_day(
    habit_id: UUID, date: CalendarDate, guest_id: GuestId, session: DatabaseSession
) -> None:
    try:
        await HabitService(session).mark_day(guest_id, habit_id, date, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Привычка не найдена") from error


@router.delete(
    "/{habit_id}/completions/{date}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_same_origin)],
    responses={403: _FORBIDDEN, 404: _NOT_FOUND},
)
async def unmark_habit_day(
    habit_id: UUID, date: CalendarDate, guest_id: GuestId, session: DatabaseSession
) -> None:
    try:
        await HabitService(session).unmark_day(guest_id, habit_id, date, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Привычка не найдена") from error


@router.get("/{habit_id}/completions", responses={404: _NOT_FOUND})
async def habit_history(
    habit_id: UUID,
    query: Annotated[HabitHistoryQuery, Query()],
    guest_id: GuestId,
    session: DatabaseSession,
) -> HabitHistoryRead:
    try:
        return await HabitService(session).history(
            guest_id, habit_id, query.from_date, query.to_date
        )
    except HabitNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Привычка не найдена") from error
