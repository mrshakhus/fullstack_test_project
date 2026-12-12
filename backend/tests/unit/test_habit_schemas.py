from datetime import date

import pytest
from pydantic import ValidationError

from app.api.habits.schemas import HabitCreate, HabitHistoryQuery, HabitListQuery


@pytest.mark.parametrize(
    "value", ["2026-2-03", "2026-02-30", "1796860800", "2026-12-10T00:00:00", 0]
)
def test_habit_queries_require_an_actual_iso_calendar_date(value: object) -> None:
    with pytest.raises(ValidationError) as error:
        HabitListQuery.model_validate({"date": value})

    assert error.value.errors()[0]["loc"] == ("date",)


def test_habit_queries_keep_the_selected_date_and_bound_the_page() -> None:
    query = HabitListQuery.model_validate({"date": "2028-02-29"})

    assert query.date == date(2028, 2, 29)
    assert (query.limit, query.offset) == (50, 0)


@pytest.mark.parametrize("last_day", ["2026-01-01", "2026-01-31"])
def test_history_allows_one_day_and_the_full_31_day_range(last_day: str) -> None:
    query = HabitHistoryQuery.model_validate({"from_date": "2026-01-01", "to_date": last_day})

    assert query.from_date == date(2026, 1, 1)
    assert query.to_date == date.fromisoformat(last_day)


@pytest.mark.parametrize(
    ("last_day", "message"),
    [
        ("2025-12-31", "Конец периода не может быть раньше начала"),
        ("2026-02-01", "История доступна не более чем за 31 день"),
    ],
)
def test_history_rejects_reversed_or_oversized_ranges(last_day: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        HabitHistoryQuery.model_validate({"from_date": "2026-01-01", "to_date": last_day})


def test_create_habit_trims_before_applying_the_name_length_limit() -> None:
    name = "я" * 100

    habit = HabitCreate.model_validate({"name": f" {name} "})

    assert habit.name == name
