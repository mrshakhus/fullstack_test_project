from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.habits.schemas import HabitForDay, HabitHistoryRead, HabitListRead, HabitRead
from app.db.models import Habit, HabitCompletion
from app.db.transactions import transactional

_WEEK_WINDOW_LOOKBACK_DAYS = 6


class HabitNotFoundError(LookupError):
    """Привычки нет или она принадлежит другому гостю."""

    public_message = "Привычка не найдена"

    def __init__(self) -> None:
        super().__init__(self.public_message)


class HabitService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @transactional
    async def create(self, guest_id: UUID, name: str, *, commit: bool) -> HabitRead:
        habit = Habit(guest_id=guest_id, name=name)
        self.session.add(habit)
        await self.session.flush()
        return HabitRead(id=habit.id, name=habit.name)

    @transactional
    async def rename(self, guest_id: UUID, habit_id: UUID, name: str, *, commit: bool) -> HabitRead:
        habit = await self._require_owned_habit(guest_id, habit_id)
        habit.name = name
        return HabitRead(id=habit.id, name=habit.name)

    async def list_for_day(
        self, guest_id: UUID, day: date, *, limit: int, offset: int
    ) -> HabitListRead:
        completed_on_selected_day = (
            select(HabitCompletion.habit_id)
            .where(HabitCompletion.habit_id == Habit.id, HabitCompletion.day == day)
            .exists()
        )
        statement = (
            select(Habit.id, Habit.name, completed_on_selected_day)
            .where(Habit.guest_id == guest_id)
            .order_by(Habit.created_at, Habit.id)
            .offset(offset)
            .limit(limit + 1)
        )
        rows = (await self.session.execute(statement)).all()
        page_rows = rows[:limit]
        completed_dates_by_habit = await self._completed_dates_by_habit(
            [habit_id for habit_id, _, _ in page_rows], day
        )
        return HabitListRead(
            date=day,
            items=[
                HabitForDay(
                    id=habit_id,
                    name=name,
                    completed=completed_on_day,
                    completed_dates=completed_dates_by_habit[habit_id],
                )
                for habit_id, name, completed_on_day in page_rows
            ],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    async def _completed_dates_by_habit(
        self, habit_ids: list[UUID], day: date
    ) -> dict[UUID, list[date]]:
        completed_dates_by_habit: dict[UUID, list[date]] = {habit_id: [] for habit_id in habit_ids}
        if not habit_ids:
            return completed_dates_by_habit
        window_start = day - timedelta(days=_WEEK_WINDOW_LOOKBACK_DAYS)
        statement = (
            select(HabitCompletion.habit_id, HabitCompletion.day)
            .where(
                HabitCompletion.habit_id.in_(habit_ids),
                HabitCompletion.day.between(window_start, day),
            )
            .order_by(HabitCompletion.habit_id, HabitCompletion.day)
        )
        for completion_habit_id, completion_day in (await self.session.execute(statement)).all():
            completed_dates_by_habit[completion_habit_id].append(completion_day)
        return completed_dates_by_habit

    async def _require_owned_habit(self, guest_id: UUID, habit_id: UUID) -> Habit:
        habit = await self.session.scalar(
            select(Habit).where(Habit.id == habit_id, Habit.guest_id == guest_id)
        )
        if habit is None:
            raise HabitNotFoundError()
        return habit

    @transactional
    async def mark_day(self, guest_id: UUID, habit_id: UUID, day: date, *, commit: bool) -> None:
        await self._require_owned_habit(guest_id, habit_id)
        await self.session.execute(
            insert(HabitCompletion)
            .values(habit_id=habit_id, day=day)
            .on_conflict_do_nothing(index_elements=[HabitCompletion.habit_id, HabitCompletion.day])
        )

    @transactional
    async def unmark_day(self, guest_id: UUID, habit_id: UUID, day: date, *, commit: bool) -> None:
        await self._require_owned_habit(guest_id, habit_id)
        await self.session.execute(
            delete(HabitCompletion).where(
                HabitCompletion.habit_id == habit_id, HabitCompletion.day == day
            )
        )

    @transactional
    async def delete(self, guest_id: UUID, habit_id: UUID, *, commit: bool) -> None:
        await self._require_owned_habit(guest_id, habit_id)
        await self.session.execute(
            delete(Habit).where(Habit.id == habit_id, Habit.guest_id == guest_id)
        )

    async def history(
        self, guest_id: UUID, habit_id: UUID, from_date: date, to_date: date
    ) -> HabitHistoryRead:
        await self._require_owned_habit(guest_id, habit_id)
        statement = (
            select(HabitCompletion.day)
            .where(
                HabitCompletion.habit_id == habit_id,
                HabitCompletion.day.between(from_date, to_date),
            )
            .order_by(HabitCompletion.day)
        )
        return HabitHistoryRead(completed_dates=list(await self.session.scalars(statement)))
