from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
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
    HabitUpdate,
)
from app.api.habits.service import HabitNotFoundError, HabitService
from app.api.openapi_responses import GUEST_SESSION_REQUIRED, ORIGIN_FORBIDDEN
from app.db.session import get_async_session

router = APIRouter(
    prefix="/habits",
    tags=["habits"],
    responses={401: GUEST_SESSION_REQUIRED},
)

_HABIT_NOT_FOUND = {"description": HabitNotFoundError.public_message}


@router.post(
    "",
    status_code=201,
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN},
)
async def create_habit(
    data: HabitCreate,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> HabitRead:
    return await HabitService(session).create(guest_id, data.name, commit=True)


@router.get("")
async def list_habits(
    query: Annotated[HabitListQuery, Query()],
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> HabitListRead:
    return await HabitService(session).list_for_day(
        guest_id, query.date, limit=query.limit, offset=query.offset
    )


@router.patch(
    "/{habit_id}",
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN, 404: _HABIT_NOT_FOUND},
)
async def rename_habit(
    habit_id: UUID,
    data: HabitUpdate,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> HabitRead:
    try:
        return await HabitService(session).rename(guest_id, habit_id, data.name, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.put(
    "/{habit_id}/completions/{date}",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN, 404: _HABIT_NOT_FOUND},
)
async def mark_habit_day(
    habit_id: UUID,
    date: CalendarDate,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await HabitService(session).mark_day(guest_id, habit_id, date, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete(
    "/{habit_id}/completions/{date}",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN, 404: _HABIT_NOT_FOUND},
)
async def unmark_habit_day(
    habit_id: UUID,
    date: CalendarDate,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await HabitService(session).unmark_day(guest_id, habit_id, date, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete(
    "/{habit_id}",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN, 404: _HABIT_NOT_FOUND},
)
async def delete_habit(
    habit_id: UUID,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await HabitService(session).delete(guest_id, habit_id, commit=True)
    except HabitNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/{habit_id}/completions", responses={404: _HABIT_NOT_FOUND})
async def habit_history(
    habit_id: UUID,
    query: Annotated[HabitHistoryQuery, Query()],
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> HabitHistoryRead:
    try:
        return await HabitService(session).history(
            guest_id, habit_id, query.from_date, query.to_date
        )
    except HabitNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
