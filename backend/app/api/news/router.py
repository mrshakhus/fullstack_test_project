from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.guest_session.dependencies import read_guest_id, require_guest_id, require_same_origin
from app.api.news.schemas import NewsRatingWrite, NewsRead, NewsSnapshotLoadResult
from app.api.news.service import (
    NewsArticleNotFoundError,
    NewsArticleWithoutTopicsError,
    NewsProfileNotFoundError,
    NewsService,
    NewsSnapshotNotEmptyError,
    NewsSnapshotUnavailableError,
)
from app.api.openapi_responses import GUEST_SESSION_REQUIRED, ORIGIN_FORBIDDEN
from app.db.session import get_async_session

router = APIRouter(prefix="/news", tags=["news"])

_RATING_NOT_FOUND = {"description": "Профиль или статья не найдены"}
_RATING_WITHOUT_TOPICS = {"description": NewsArticleWithoutTopicsError.public_message}


@router.get("")
async def list_news(
    response: Response,
    session: AsyncSession = Depends(get_async_session),
    guest_id: UUID | None = Depends(read_guest_id),
) -> NewsRead:
    news = await NewsService(session).load_news(guest_id)
    response.headers["Cache-Control"] = "no-store"
    return news


@router.put(
    "/{article_id}/rating",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={
        401: GUEST_SESSION_REQUIRED,
        403: ORIGIN_FORBIDDEN,
        404: _RATING_NOT_FOUND,
        409: _RATING_WITHOUT_TOPICS,
    },
)
async def rate_article(
    article_id: UUID,
    data: NewsRatingWrite,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await NewsService(session).rate_article(guest_id, article_id, data.value, commit=True)
    except (NewsProfileNotFoundError, NewsArticleNotFoundError) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except NewsArticleWithoutTopicsError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.delete(
    "/{article_id}/rating",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={
        401: GUEST_SESSION_REQUIRED,
        403: ORIGIN_FORBIDDEN,
        404: _RATING_NOT_FOUND,
    },
)
async def remove_rating(
    article_id: UUID,
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await NewsService(session).remove_rating(guest_id, article_id, commit=True)
    except (NewsProfileNotFoundError, NewsArticleNotFoundError) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete(
    "/adaptation",
    status_code=204,
    dependencies=[Depends(require_same_origin)],
    responses={
        401: GUEST_SESSION_REQUIRED,
        403: ORIGIN_FORBIDDEN,
        404: {"description": NewsProfileNotFoundError.public_message},
    },
)
async def reset_adaptation(
    guest_id: UUID = Depends(require_guest_id),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    try:
        await NewsService(session).reset_adaptation(guest_id, commit=True)
    except NewsProfileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete(
    "/management/articles",
    status_code=204,
    dependencies=[Depends(require_same_origin), Depends(require_guest_id)],
    responses={
        401: GUEST_SESSION_REQUIRED,
        403: ORIGIN_FORBIDDEN,
    },
)
async def delete_all_articles(
    session: AsyncSession = Depends(get_async_session),
) -> None:
    await NewsService(session).delete_all_articles(commit=True)


@router.post(
    "/management/load-snapshot",
    dependencies=[Depends(require_same_origin), Depends(require_guest_id)],
    responses={
        401: GUEST_SESSION_REQUIRED,
        403: ORIGIN_FORBIDDEN,
        409: {"description": NewsSnapshotNotEmptyError.public_message},
        503: {"description": NewsSnapshotUnavailableError.public_message},
    },
)
async def load_news_snapshot(
    session: AsyncSession = Depends(get_async_session),
) -> NewsSnapshotLoadResult:
    try:
        return await NewsService(session).load_snapshot(commit=True)
    except NewsSnapshotNotEmptyError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except NewsSnapshotUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
