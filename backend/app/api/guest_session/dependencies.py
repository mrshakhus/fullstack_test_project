from time import time
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status

from app.api.guest_session.service import verify_guest_session
from app.config.base import ApiSettings

GUEST_SESSION_COOKIE = "guest_session"


def get_guest_settings(request: Request) -> ApiSettings:
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, ApiSettings):
        raise RuntimeError("Guest sessions are unavailable; application lifespan must be running.")
    return settings


def read_guest_id(
    request: Request, settings: ApiSettings = Depends(get_guest_settings)
) -> UUID | None:
    token = request.cookies.get(GUEST_SESSION_COOKIE)
    if token is None:
        return None
    return verify_guest_session(token, key=settings.guest_session_key, now=int(time()))


def require_guest_id(guest_id: UUID | None = Depends(read_guest_id)) -> UUID:
    if guest_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Требуется гостевая сессия",
            headers={"WWW-Authenticate": "GuestSession"},
        )
    return guest_id


def require_same_origin(request: Request) -> None:
    """Отклоняет запись с другого origin; клиенты без Origin могут работать напрямую."""
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недопустимый источник запроса")
