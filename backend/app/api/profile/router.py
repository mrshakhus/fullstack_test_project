from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.guest_session.dependencies import require_guest_id, require_same_origin
from app.api.profile.schemas import ProfileRead, ProfileWrite
from app.api.profile.service import ProfileService, calculate_birth_details
from app.db.session import get_async_session

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get(
    "",
    responses={401: {"description": "Нет действующей сессии"}, 404: {"description": "Нет профиля"}},
)
async def get_profile(
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> ProfileRead:
    profile = await ProfileService(session).get_profile(guest_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Профиль не найден")
    details = calculate_birth_details(profile.birth_date, as_of=datetime.now(UTC).date())
    return ProfileRead(
        birth_date=profile.birth_date,
        interests=profile.interests,
        age=details.age,
        zodiac_sign=details.zodiac_sign,
    )


@router.put(
    "",
    dependencies=[Depends(require_same_origin)],
    responses={
        201: {"model": ProfileRead, "description": "Профиль создан"},
        401: {"description": "Нет действующей сессии"},
        403: {"description": "Недопустимый источник запроса"},
    },
)
async def save_profile(
    data: ProfileWrite,
    response: Response,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> ProfileRead:
    try:
        details = calculate_birth_details(data.birth_date, as_of=datetime.now(UTC).date())
    except ValueError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "birth_date"], "msg": str(error), "type": "value_error"}],
        ) from error

    created = await ProfileService(session).save_profile(
        guest_id, data.birth_date, data.interests, commit=True
    )
    if created:
        response.status_code = status.HTTP_201_CREATED
    return ProfileRead(
        birth_date=data.birth_date,
        interests=list(data.interests),
        age=details.age,
        zodiac_sign=details.zodiac_sign,
    )
