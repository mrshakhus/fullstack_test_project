from time import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.guest_session.dependencies import (
    GUEST_SESSION_COOKIE,
    read_guest_id,
    require_guest_id,
    require_same_origin,
)
from app.api.guest_session.service import (
    GUEST_SESSION_TTL_SECONDS,
    GuestDataService,
    sign_guest_session,
)
from app.api.openapi_responses import GUEST_SESSION_REQUIRED, ORIGIN_FORBIDDEN
from app.config.base import ApiSettings
from app.db.session import get_api_settings, get_async_session

router = APIRouter(prefix="/guest-session", tags=["guest-session"])


@router.post(
    "",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={403: ORIGIN_FORBIDDEN},
)
def start_guest_session(
    response: Response,
    guest_id: UUID | None = Depends(read_guest_id),
    settings: ApiSettings = Depends(get_api_settings),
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


@router.delete(
    "/data",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={401: GUEST_SESSION_REQUIRED, 403: ORIGIN_FORBIDDEN},
)
async def delete_guest_data(
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    """Сбрасывает все серверные данные гостя; гостевая cookie сохраняется."""
    await GuestDataService(session).delete_all(guest_id, commit=True)
