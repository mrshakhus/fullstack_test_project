from datetime import date

from sqlalchemy import Date, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDMixin


class Profile(UUIDMixin, Base):
    """Хранит исходные данные отдельного гостевого профиля."""

    __tablename__ = "profiles"

    # Календарная дата для расчёта возраста и знака зодиака.
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)

    # Коды тем для подбора новостей; пустой список означает отсутствие предпочтений.
    interests: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
