"""Генерирует Alembic revision на временной PostgreSQL и не применяет его."""

import argparse
import asyncio
import os
import re
import secrets
import signal
import subprocess
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations.ops import MigrationScript
from alembic.script import Script, ScriptDirectory
from alembic.util import CommandError
from pydantic import SecretStr
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.config.base import Settings
from scripts.temporary_postgres import TemporaryPostgresError, exit_on_sigterm, temporary_postgres
from tests.utils.database import DatabaseTargetError, checked_connection

BACKEND_DIR = Path(__file__).resolve().parents[1]


class RevisionError(Exception):
    """Невозможно безопасно сгенерировать revision."""


def _postgres_environment() -> dict[str, str]:
    """Задаёт одноразовые реквизиты и просит Docker выбрать свободный порт."""
    return {
        "TEST_POSTGRES_HOST": "127.0.0.1",
        "TEST_POSTGRES_PORT": "0",
        "TEST_POSTGRES_USER": "revision_user",
        "TEST_POSTGRES_DB": "revision_db",
        "TEST_POSTGRES_PASSWORD": secrets.token_hex(24),
        "TEST_POSTGRES_ADMIN_PASSWORD": secrets.token_hex(24),
    }


async def generate_revision(
    config: Config, settings: Settings, parent: str, message: str
) -> Path | None:
    """Передаёт Alembic проверенное соединение, не загружая рабочие настройки БД."""

    def discard_empty_revision(
        _context: MigrationContext, _revisions: object, directives: list[MigrationScript]
    ) -> None:
        if len(directives) == 1 and all(
            operations.is_empty() for operations in directives[0].upgrade_ops_list
        ):
            directives.clear()

    def generate_on_connection(connection: Connection) -> Path | None:
        config.attributes["connection"] = connection
        command.upgrade(config, parent)
        if MigrationContext.configure(connection).get_current_heads() != (parent,):
            raise RevisionError("Temporary database did not reach the starting revision.")
        revision = command.revision(
            config,
            message=message,
            autogenerate=True,
            head=parent,
            process_revision_directives=discard_empty_revision,
        )
        if revision == []:
            return None
        if not isinstance(revision, Script):
            raise RevisionError("Alembic did not generate a single revision file.")
        return Path(revision.path)

    async with checked_connection(settings) as connection:
        return await connection.run_sync(generate_on_connection)


def _parse_args() -> str:
    parser = argparse.ArgumentParser(description="Generate a revision on temporary PostgreSQL.")
    parser.add_argument("-m", "--message", required=True, help="English revision message.")
    message = parser.parse_args().message.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,79}", message):
        parser.error("Use 1-80 letters, digits, spaces, underscores or hyphens in the message.")
    return message


def main() -> int:
    """Создаёт временную схему до текущей ревизии и генерирует только новый файл."""
    message = _parse_args()
    config = Config(BACKEND_DIR / "app" / "alembic.ini")
    try:
        heads = ScriptDirectory.from_config(config).get_heads()
        if len(heads) != 1:
            raise RevisionError("Exactly one existing Alembic head is required.")
        postgres_env = _postgres_environment()
        with temporary_postgres(
            BACKEND_DIR,
            project_prefix="dayspace-revision",
            env_file=Path(os.devnull),
            postgres_env=postgres_env,
        ) as port:
            settings = Settings(
                postgres_host=postgres_env["TEST_POSTGRES_HOST"],
                postgres_port=port,
                postgres_user=postgres_env["TEST_POSTGRES_USER"],
                postgres_password=SecretStr(postgres_env["TEST_POSTGRES_PASSWORD"]),
                postgres_db=postgres_env["TEST_POSTGRES_DB"],
            )
            path = asyncio.run(generate_revision(config, settings, heads[0], message))
    except (DatabaseTargetError, RevisionError, TemporaryPostgresError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (CommandError, OSError, SQLAlchemyError, subprocess.CalledProcessError) as error:
        print(f"Revision generation failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if path is None:
        print("No schema changes; no revision created.")
    else:
        print(f"Revision created (not applied): {path}")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, exit_on_sigterm)
    raise SystemExit(main())
