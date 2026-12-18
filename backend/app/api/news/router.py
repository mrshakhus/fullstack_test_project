from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query, Response

from app.api.news.rss import create_rss_client
from app.api.news.schemas import FeedStatus, NewsRead, NewsView
from app.api.news.service import load_news

router = APIRouter(prefix="/news", tags=["news"])


async def _news_client() -> AsyncIterator[httpx.AsyncClient]:
    async with create_rss_client() as client:
        yield client


@router.get(
    "", responses={503: {"model": NewsRead, "description": "Ни одна новостная лента недоступна"}}
)
async def list_news(
    response: Response,
    view: Annotated[
        NewsView,
        Query(
            description="Режим выдачи: recent — до 20 всего, candidates — до 20 из каждой ленты."
        ),
    ] = NewsView.RECENT,
    client: httpx.AsyncClient = Depends(_news_client),
) -> NewsRead:
    news = await load_news(client, view=view)
    response.headers["Cache-Control"] = "no-store"
    if not any(feed.status is FeedStatus.OK for feed in news.feeds):
        response.status_code = 503
    return news
