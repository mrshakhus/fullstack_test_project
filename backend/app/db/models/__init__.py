"""Import application models here to register them in Alembic metadata."""

from app.db.models.profile import Profile

__all__ = ["Profile"]
