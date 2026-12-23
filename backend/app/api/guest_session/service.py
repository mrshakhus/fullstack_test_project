import hmac
import re
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Habit, Profile
from app.db.transactions import transactional

GUEST_SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
_TOKEN_PATTERN = re.compile(r"([0-9a-f]{32})\.([1-9][0-9]{0,11})\.([0-9a-f]{64})")


def _signature(payload: str, key: bytes) -> str:
    return hmac.digest(key, f"guest-session.v1:{payload}".encode("ascii"), "sha256").hex()


def sign_guest_session(guest_id: UUID, *, key: bytes, now: int) -> str:
    """Подписывает UUID гостя и срок действия; персональные данные в токен не входят."""
    payload = f"{guest_id.hex}.{now + GUEST_SESSION_TTL_SECONDS}"
    return f"{payload}.{_signature(payload, key)}"


def verify_guest_session(token: str, *, key: bytes, now: int) -> UUID | None:
    """Возвращает UUID только для токена с действительной подписью и сроком."""
    match = _TOKEN_PATTERN.fullmatch(token)
    if match is None:
        return None

    guest_hex, expires_at, signature = match.groups()
    if not hmac.compare_digest(signature, _signature(f"{guest_hex}.{expires_at}", key)):
        return None
    if now >= int(expires_at):
        return None
    return UUID(hex=guest_hex)


class GuestDataService:
    """Серверные данные одного гостя, адресуемые по UUID из гостевой сессии."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @transactional
    async def delete_all(self, guest_id: UUID, *, commit: bool) -> None:
        """Удаляет привычки гостя и его профиль в одной транзакции.

        Оценки новостей и веса адаптации связаны с профилем внешними ключами
        с каскадным удалением, поэтому удаляются вместе с ним. Сама cookie
        не изменяется: тот же гость остаётся с пустыми данными.
        """
        await self.session.execute(delete(Habit).where(Habit.guest_id == guest_id))
        await self.session.execute(delete(Profile).where(Profile.id == guest_id))
