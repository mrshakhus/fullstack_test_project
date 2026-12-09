from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config.base import Settings
from app.db import models as models
from app.db.base import Base
from app.db.session import Database, create_database
from tests.utils.config import load_test_settings
from tests.utils.database import checked_connection, verify_database_target


@pytest.fixture(scope="session")
def test_settings(pytestconfig: pytest.Config) -> Settings:
    """Читает только явно выбранную тестовую конфигурацию, без рабочего dotenv."""
    if hasattr(pytestconfig, "workerinput"):
        raise pytest.UsageError(
            "Integration tests require sequential execution; no shared DB workers."
        )
    env_file = pytestconfig.getoption("--test-env-file")
    try:
        return load_test_settings(env_file)
    except ValidationError:
        raise pytest.UsageError("Invalid or missing TEST_POSTGRES_* settings.") from None
    except (OSError, UnicodeError):
        raise pytest.UsageError("Cannot read the requested test dotenv file.") from None


@pytest.fixture(scope="session")
def alembic_heads() -> frozenset[str]:
    config = Config(Path(__file__).parents[2] / "app" / "alembic.ini")
    return frozenset(ScriptDirectory.from_config(config).get_heads())


async def _verify_empty_database(settings: Settings, expected_heads: frozenset[str]) -> None:
    """Проверяет пустоту отдельным соединением перед набором и после завершения."""
    try:
        async with checked_connection(settings) as connection:
            version = await connection.scalar(text("SHOW server_version_num"))
            if int(str(version)) // 10000 != 16:
                raise pytest.UsageError("Integration tests require PostgreSQL 16.")
            tables = await connection.run_sync(
                lambda sync: inspect(sync).get_table_names(schema="public")
            )
            application_tables = {table.name for table in Base.metadata.tables.values()}
            if set(tables) != application_tables | {"alembic_version"}:
                raise pytest.UsageError(
                    "Unexpected test schema; prepare it with scripts.migrate_test_db."
                )
            result = await connection.execute(
                text("SELECT version_num FROM public.alembic_version")
            )
            if frozenset(str(value) for value in result.scalars()) != expected_heads:
                raise pytest.UsageError(
                    "Test database is not at Alembic head; apply test migrations."
                )
            for table in Base.metadata.tables.values():
                count = await connection.scalar(select(func.count()).select_from(table))
                if count != 0:
                    raise pytest.UsageError("Test database contains unexpected rows.")
    except (SQLAlchemyError, OSError) as error:
        raise pytest.UsageError(f"Test database audit failed ({type(error).__name__}).") from None


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def integration_database_ready(
    test_settings: Settings, alembic_heads: frozenset[str]
) -> AsyncIterator[None]:
    """Проверяет исходную пустоту и отсутствие остатков после всего набора."""
    await _verify_empty_database(test_settings, alembic_heads)
    yield
    await _verify_empty_database(test_settings, alembic_heads)


@pytest_asyncio.fixture
async def database(
    integration_database_ready: None, test_settings: Settings
) -> AsyncIterator[Database]:
    """Engine принадлежит одному тесту; сессии закрываются до освобождения engine."""
    resources = create_database(test_settings)
    try:
        try:
            async with resources.engine.connect() as connection:
                await verify_database_target(connection, test_settings)
        except (SQLAlchemyError, OSError) as error:
            raise pytest.UsageError(
                f"Test database connection failed ({type(error).__name__})."
            ) from None
        yield resources
    finally:
        await resources.engine.dispose()


@pytest.fixture
def session_factory(database: Database) -> async_sessionmaker[AsyncSession]:
    """Позволяет открыть независимую сессию и транзакцию в том же тесте."""
    return database.session_maker


@pytest_asyncio.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Управление commit остаётся ответственностью теста или проверяемого кода."""
    async with session_factory() as session:
        yield session
