from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class ZodiacSign(StrEnum):
    """Коды знаков западного зодиака."""

    AQUARIUS = "aquarius"
    PISCES = "pisces"
    ARIES = "aries"
    TAURUS = "taurus"
    GEMINI = "gemini"
    CANCER = "cancer"
    LEO = "leo"
    VIRGO = "virgo"
    LIBRA = "libra"
    SCORPIO = "scorpio"
    SAGITTARIUS = "sagittarius"
    CAPRICORN = "capricorn"


# Для каждого знака указана первая дата включительно (месяц, день).
_ZODIAC_STARTS = (
    ((1, 20), ZodiacSign.AQUARIUS),
    ((2, 19), ZodiacSign.PISCES),
    ((3, 21), ZodiacSign.ARIES),
    ((4, 20), ZodiacSign.TAURUS),
    ((5, 21), ZodiacSign.GEMINI),
    ((6, 21), ZodiacSign.CANCER),
    ((7, 23), ZodiacSign.LEO),
    ((8, 23), ZodiacSign.VIRGO),
    ((9, 23), ZodiacSign.LIBRA),
    ((10, 23), ZodiacSign.SCORPIO),
    ((11, 22), ZodiacSign.SAGITTARIUS),
    ((12, 22), ZodiacSign.CAPRICORN),
)


@dataclass(frozen=True, slots=True)
class BirthDetails:
    """Вычисляемые поля профиля, которые не нужно хранить."""

    age: int
    zodiac_sign: ZodiacSign


def calculate_birth_details(birth_date: date, *, as_of: date) -> BirthDetails:
    """Рассчитывает возраст в полных годах на дату `as_of` и знак по дате рождения.

    Для родившихся 29 февраля возраст увеличивается 1 марта в невисокосный год.

    Raises:
        ValueError: Дата рождения позже даты расчёта.
    """
    if birth_date > as_of:
        raise ValueError("Дата рождения не может быть позже даты расчёта")

    birthday = (birth_date.month, birth_date.day)
    age = as_of.year - birth_date.year
    if (as_of.month, as_of.day) < birthday:
        age -= 1

    # До первого перехода в январе продолжается декабрьский знак.
    zodiac_sign = ZodiacSign.CAPRICORN
    for start, sign in reversed(_ZODIAC_STARTS):
        if birthday >= start:
            zodiac_sign = sign
            break

    return BirthDetails(age=age, zodiac_sign=zodiac_sign)
