from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config.base import Settings, load_settings
from app.db.session import create_database


def create_app(settings: Settings | None = None) -> FastAPI:
    """Создаёт приложение без чтения dotenv и создания engine при импорте.

    Без переданных настроек рабочая конфигурация загружается в lifespan.
    Изолированный запуск требует полного набора явно переданных настроек.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
        active_settings = settings if settings is not None else load_settings()
        database = create_database(active_settings)
        application.state.settings = active_settings
        application.state.database = database
        try:
            yield
        finally:
            del application.state.database
            del application.state.settings
            await database.engine.dispose()

    return FastAPI(title="Project Template API", lifespan=lifespan)


app = create_app()
