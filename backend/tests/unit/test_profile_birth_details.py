from datetime import date

import pytest

from app.api.profile.service import ZodiacSign, calculate_birth_details


@pytest.mark.parametrize(
    ("birth_date", "as_of", "expected_age"),
    [
        pytest.param(date(2000, 6, 15), date(2026, 6, 14), 25, id="before-birthday"),
        pytest.param(date(2000, 6, 15), date(2026, 6, 15), 26, id="on-birthday"),
        pytest.param(date(2026, 6, 15), date(2026, 6, 15), 0, id="newborn"),
        pytest.param(date(2000, 2, 29), date(2025, 2, 28), 24, id="non-leap-february-28"),
        pytest.param(date(2000, 2, 29), date(2025, 3, 1), 25, id="non-leap-march-1"),
        pytest.param(date(2000, 2, 29), date(2024, 2, 28), 23, id="leap-february-28"),
        pytest.param(date(2000, 2, 29), date(2024, 2, 29), 24, id="leap-february-29"),
    ],
)
def test_calculate_birth_details_counts_completed_years(
    birth_date: date, as_of: date, expected_age: int
) -> None:
    result = calculate_birth_details(birth_date, as_of=as_of)

    assert result.age == expected_age


def test_calculate_birth_details_rejects_a_future_birth_date() -> None:
    with pytest.raises(ValueError, match="Дата рождения не может быть позже даты расчёта"):
        calculate_birth_details(date(2026, 6, 16), as_of=date(2026, 6, 15))


@pytest.mark.parametrize(
    ("birth_date_iso", "expected_sign"),
    [
        ("2000-01-19", ZodiacSign.CAPRICORN),
        ("2000-01-20", ZodiacSign.AQUARIUS),
        ("2000-02-18", ZodiacSign.AQUARIUS),
        ("2000-02-19", ZodiacSign.PISCES),
        ("2000-02-29", ZodiacSign.PISCES),
        ("2000-03-20", ZodiacSign.PISCES),
        ("2000-03-21", ZodiacSign.ARIES),
        ("2000-04-19", ZodiacSign.ARIES),
        ("2000-04-20", ZodiacSign.TAURUS),
        ("2000-05-20", ZodiacSign.TAURUS),
        ("2000-05-21", ZodiacSign.GEMINI),
        ("2000-06-20", ZodiacSign.GEMINI),
        ("2000-06-21", ZodiacSign.CANCER),
        ("2000-07-22", ZodiacSign.CANCER),
        ("2000-07-23", ZodiacSign.LEO),
        ("2000-08-22", ZodiacSign.LEO),
        ("2000-08-23", ZodiacSign.VIRGO),
        ("2000-09-22", ZodiacSign.VIRGO),
        ("2000-09-23", ZodiacSign.LIBRA),
        ("2000-10-22", ZodiacSign.LIBRA),
        ("2000-10-23", ZodiacSign.SCORPIO),
        ("2000-11-21", ZodiacSign.SCORPIO),
        ("2000-11-22", ZodiacSign.SAGITTARIUS),
        ("2000-12-21", ZodiacSign.SAGITTARIUS),
        ("2000-12-22", ZodiacSign.CAPRICORN),
    ],
)
def test_calculate_birth_details_returns_the_zodiac_sign(
    birth_date_iso: str, expected_sign: ZodiacSign
) -> None:
    result = calculate_birth_details(date.fromisoformat(birth_date_iso), as_of=date(2026, 6, 15))

    assert result.zodiac_sign is expected_sign
