from time import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Response, status

from app.api.guest_session.dependencies import (
    GUEST_SESSION_COOKIE,
    get_guest_settings,
    read_guest_id,
    require_same_origin,
)
from app.api.guest_session.service import GUEST_SESSION_TTL_SECONDS, sign_guest_session
from app.config.base import ApiSettings

router = APIRouter(prefix="/api/guest-session", tags=["guest-session"])


@router.post(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_same_origin)],
    responses={403: {"description": "Недопустимый источник запроса"}},
)
def start_guest_session(
    response: Response,
    guest_id: UUID | None = Depends(read_guest_id),
    settings: ApiSettings = Depends(get_guest_settings),
) -> None:
    if guest_id is None:
        response.set_cookie(
            GUEST_SESSION_COOKIE,
            sign_guest_session(uuid4(), key=settings.guest_session_key, now=int(time())),
            max_age=GUEST_SESSION_TTL_SECONDS,
            httponly=True,
            secure=settings.guest_session_secure,
            samesite="lax",
        )
