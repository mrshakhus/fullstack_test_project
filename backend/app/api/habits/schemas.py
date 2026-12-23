import re
from datetime import date
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

MAX_HISTORY_DAYS = 31


def _require_calendar_date(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("Укажите календарную дату в формате YYYY-MM-DD")
    return value


# Pydantic проверяет существование дня; валидатор исключает timestamp и сокращённые формы.
type CalendarDate = Annotated[date, BeforeValidator(_require_calendar_date)]


HabitName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"),
]


class HabitCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: HabitName


class HabitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: HabitName


class HabitRead(BaseModel):
    id: UUID
    name: str


class HabitForDay(HabitRead):
    completed: bool
    completed_dates: list[date]


class HabitListQuery(BaseModel):
    date: CalendarDate
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)


class HabitListRead(BaseModel):
    date: date
    items: list[HabitForDay]
    next_offset: int | None


class HabitHistoryQuery(BaseModel):
    from_date: CalendarDate
    to_date: CalendarDate

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if self.to_date < self.from_date:
            raise ValueError("Конец периода не может быть раньше начала")
        if (self.to_date - self.from_date).days >= MAX_HISTORY_DAYS:
            raise ValueError(f"История доступна не более чем за {MAX_HISTORY_DAYS} день")
        return self


class HabitHistoryRead(BaseModel):
    completed_dates: list[date]
