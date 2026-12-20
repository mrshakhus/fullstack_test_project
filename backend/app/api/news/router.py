from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.news.schemas import NewsRead, NewsView
from app.api.news.service import NewsService
from app.db.session import get_async_session

router = APIRouter(prefix="/news", tags=["news"])


@router.get("")
async def list_news(
    response: Response,
    view: Annotated[
        NewsView,
        Query(
            description="Режим выдачи: recent — до 20 всего, candidates — до 20 из каждой ленты."
        ),
    ] = NewsView.RECENT,
    session: AsyncSession = Depends(get_async_session),
) -> NewsRead:
    news = await NewsService(session).load_news(view=view)
    response.headers["Cache-Control"] = "no-store"
    return news
