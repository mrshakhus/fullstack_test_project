import argparse
import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util.exc import CommandError
from pydantic import ValidationError
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.config.base import Settings
from tests.utils.config import load_test_settings
from tests.utils.database import DatabaseTargetError, checked_connection


def _upgrade(connection: Connection) -> None:
    config = Config(Path(__file__).parents[1] / "app" / "alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


async def migrate_test_database(settings: Settings) -> None:
    """Применяет существующие Alembic revision через проверенное соединение."""
    async with checked_connection(settings) as connection:
        await connection.run_sync(_upgrade)


def main() -> int:
    """Читает только тестовую конфигурацию и запускает изменяющую БД команду."""
    parser = argparse.ArgumentParser(
        description="Apply Alembic head to explicitly configured test PostgreSQL."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Explicit test dotenv file; omitted means TEST_POSTGRES_* environment only.",
    )
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        settings = load_test_settings(arguments.env_file)
    except ValidationError as error:
        logging.error("Invalid test database settings: %s", error)
        return 1
    except (OSError, UnicodeError):
        logging.error("Cannot read the requested test dotenv file.")
        return 1

    try:
        asyncio.run(migrate_test_database(settings))
    except DatabaseTargetError as error:
        logging.error("%s", error)
        return 1
    except (SQLAlchemyError, OSError, CommandError) as error:
        # Сообщение драйвера/SQL может содержать credentials: выводим только тип ошибки.
        logging.error("Test database migrations failed (%s).", type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
