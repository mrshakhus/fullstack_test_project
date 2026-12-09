from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.config.base import Settings


class DatabaseTargetError(ValueError):
    """Подключение не соответствует явно выбранным имени БД и роли."""


async def verify_database_target(connection: AsyncConnection, settings: Settings) -> None:
    """Сверяет имя БД и текущую роль только читающим запросом.

    Проверка подтверждает соответствие конфигурации, но не изоляцию сервера.
    Рабочие credentials нельзя переиспользовать в тестовой среде.
    """
    result = await connection.execute(text("SELECT current_database(), current_user"))
    database, user = result.one()
    if database != settings.postgres_db or user != settings.postgres_user:
        raise DatabaseTargetError("Connected database or user does not match test settings.")


@asynccontextmanager
async def checked_connection(settings: Settings) -> AsyncGenerator[AsyncConnection]:
    """Выдаёт проверенное соединение внутри транзакции, затем освобождает engine.

    До yield выполняется только проверка цели. При ошибке транзакция откатывается;
    при успешном завершении изменения вызывающего кода фиксируются.
    """
    engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        connect_args={"timeout": 10, "command_timeout": 600},
    )
    try:
        async with engine.begin() as connection:
            await verify_database_target(connection, settings)
            yield connection
    finally:
        await engine.dispose()
