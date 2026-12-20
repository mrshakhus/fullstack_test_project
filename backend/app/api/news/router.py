from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.news.schemas import NewsRead
from app.api.news.service import NewsService
from app.db.session import get_async_session

router = APIRouter(prefix="/news", tags=["news"])


@router.get("")
async def list_news(
    response: Response,
    session: AsyncSession = Depends(get_async_session),
) -> NewsRead:
    news = await NewsService(session).load_news()
    response.headers["Cache-Control"] = "no-store"
    return news
