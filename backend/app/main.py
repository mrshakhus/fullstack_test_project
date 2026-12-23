from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.guest_session.router import router as guest_session_router
from app.api.habits.router import router as habits_router
from app.api.news.router import router as news_router
from app.api.profile.router import router as profile_router
from app.config.base import ApiSettings, load_api_settings
from app.core.cache_control import NoStoreMiddleware
from app.db.session import create_database

API_PREFIX = "/api"


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """Создаёт приложение без чтения dotenv и создания engine при импорте.

    Без переданных настроек рабочая конфигурация загружается в lifespan.
    Изолированный запуск требует полного набора явно переданных настроек.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
        active_settings = settings if settings is not None else load_api_settings()
        database = create_database(active_settings)
        application.state.settings = active_settings
        application.state.database = database
        try:
            yield
        finally:
            del application.state.database
            del application.state.settings
            await database.engine.dispose()

    application = FastAPI(title="DaySpace API", lifespan=lifespan)
    application.add_middleware(
        NoStoreMiddleware,
        paths=frozenset({f"{API_PREFIX}{profile_router.prefix}"}),
        path_prefixes=frozenset(
            {
                f"{API_PREFIX}{guest_session_router.prefix}",
                f"{API_PREFIX}{habits_router.prefix}",
                f"{API_PREFIX}{news_router.prefix}",
            }
        ),
    )
    application.include_router(guest_session_router, prefix=API_PREFIX)
    application.include_router(profile_router, prefix=API_PREFIX)
    application.include_router(habits_router, prefix=API_PREFIX)
    application.include_router(news_router, prefix=API_PREFIX)
    return application


app = create_app()
