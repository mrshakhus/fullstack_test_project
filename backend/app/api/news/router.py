from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Response

from app.api.news.schemas import NewsRead
from app.api.news.service import FEED_TIMEOUT_SECONDS, load_news

router = APIRouter(prefix="/news", tags=["news"])
_MAX_FEED_CONNECTIONS = 3


async def _news_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        timeout=FEED_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=_MAX_FEED_CONNECTIONS),
        verify=True,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        yield client


@router.get("", responses={503: {"model": NewsRead, "description": "All feeds are unavailable"}})
async def list_news(
    response: Response, client: Annotated[httpx.AsyncClient, Depends(_news_client)]
) -> NewsRead:
    news = await load_news(client)
    response.headers["Cache-Control"] = "no-store"
    if not any(feed.status == "ok" for feed in news.feeds):
        response.status_code = 503
    return news
