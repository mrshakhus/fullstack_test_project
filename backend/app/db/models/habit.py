from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDMixin


class Habit(UUIDMixin, Base):
    """Хранит привычку гостя независимо от наличия профиля."""

    __tablename__ = "habits"
    __table_args__ = (Index("ix_habits_guest_id_created_at_id", "guest_id", "created_at", "id"),)

    # UUID берётся из действующей гостевой сессии, а не из тела запроса.
    guest_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    # Название привычки, которое видит гость в календаре.
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    # Вместе с UUID задаёт стабильный порядок выдачи привычек.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class HabitCompletion(Base):
    """Одна отметка о выполнении привычки за календарный день."""

    __tablename__ = "habit_completions"

    # Отметка принадлежит привычке и удаляется вместе с ней.
    habit_id: Mapped[UUID] = mapped_column(
        ForeignKey("habits.id", ondelete="CASCADE"), primary_key=True
    )

    # Выбранный пользователем день без времени и часового пояса.
    day: Mapped[date] = mapped_column(Date, primary_key=True)
