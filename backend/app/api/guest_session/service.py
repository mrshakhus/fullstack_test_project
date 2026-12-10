import hmac
import re
from uuid import UUID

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
