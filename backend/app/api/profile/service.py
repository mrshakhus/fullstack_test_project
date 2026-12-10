from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Profile
from app.db.transactions import transactional


class InterestCode(StrEnum):
    """Коды интересов пользователя."""

    TECHNOLOGY = "technology"
    SCIENCE = "science"
    CULTURE = "culture"
    BUSINESS = "business"
    SPORTS = "sports"
    HEALTH = "health"
    WORLD = "world"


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


class ProfileService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_profile(self, guest_id: UUID) -> Profile | None:
        return await self.session.get(Profile, guest_id)

    @transactional
    async def save_profile(
        self, guest_id: UUID, birth_date: date, interests: list[InterestCode], *, commit: bool
    ) -> bool:
        """Сохраняет профиль под UUID гостя; возвращает True только при создании строки."""
        # Уникальный ключ разрешает конкуренцию без окна между SELECT и INSERT.
        statement = (
            insert(Profile)
            .values(id=guest_id, birth_date=birth_date, interests=interests)
            .on_conflict_do_nothing(index_elements=[Profile.id])
            .returning(Profile.id)
        )
        if await self.session.scalar(statement) is not None:
            return True
        await self.session.execute(
            update(Profile)
            .where(Profile.id == guest_id)
            .values(birth_date=birth_date, interests=interests)
        )
        return False
