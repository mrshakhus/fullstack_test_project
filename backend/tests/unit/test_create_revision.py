import os
import runpy
import sys
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager, nullcontext
from pathlib import Path
from unittest.mock import ANY, DEFAULT, AsyncMock, Mock, call

import pytest
from alembic import context
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations.ops import CreateTableOp, DowngradeOps, MigrationScript, UpgradeOps
from alembic.script import Script
from alembic.util import CommandError
from sqlalchemy import Column, Integer
from sqlalchemy.engine import Connection

from app.config import base
from app.config.base import Settings
from scripts import create_revision


def test_main_uses_only_temporary_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Порт берётся из Compose, а пароль и конфигурация не наследуются из рабочего окружения."""
    monkeypatch.setattr(sys, "argv", ["create_revision", "-m", "add news articles table"])
    monkeypatch.setenv("POSTGRES_HOST", "production.example.invalid")
    monkeypatch.setenv("TEST_POSTGRES_PASSWORD", "must-not-be-used")
    monkeypatch.setattr(
        create_revision.ScriptDirectory,
        "from_config",
        Mock(return_value=Mock(get_heads=lambda: ["parent"])),
    )
    compose_env: dict[str, str] = {}

    @contextmanager
    def fake_postgres(
        backend_dir: Path, *, project_prefix: str, env_file: Path, postgres_env: dict[str, str]
    ) -> Generator[int]:
        assert backend_dir == create_revision.BACKEND_DIR
        assert project_prefix == "dayspace-revision"
        assert env_file == Path(os.devnull)
        assert postgres_env["TEST_POSTGRES_PORT"] == "0"
        compose_env.update(postgres_env)
        yield 49153

    generated = tmp_path / "revision.py"
    generate = AsyncMock(return_value=generated)
    monkeypatch.setattr(create_revision, "temporary_postgres", fake_postgres)
    monkeypatch.setattr(create_revision, "generate_revision", generate)

    assert create_revision.main() == 0
    await_args = generate.await_args
    assert await_args is not None
    config, settings, parent, message = await_args.args
    assert isinstance(config, Config)
    assert isinstance(settings, Settings)
    assert (settings.postgres_host, settings.postgres_port) == ("127.0.0.1", 49153)
    assert settings.postgres_password.get_secret_value() == compose_env["TEST_POSTGRES_PASSWORD"]
    assert compose_env["TEST_POSTGRES_PASSWORD"] != "must-not-be-used"
    assert (parent, message) == ("parent", "add news articles table")
    assert f"Revision created (not applied): {generated}" in capsys.readouterr().out


@pytest.fixture
def alembic_stubs(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_settings: Settings,
) -> tuple[Mock, Mock]:
    """Подменяет подключение и команды, оставляя выбор действий генератору."""
    connection = Mock()
    sync_connection = Mock(spec=Connection)

    def run_sync(callback: Callable[[Mock], Path | None]) -> Path | None:
        return callback(sync_connection)

    connection.run_sync = AsyncMock(side_effect=run_sync)

    @asynccontextmanager
    async def fake_connection(settings: Settings) -> AsyncGenerator[Mock]:
        assert settings is synthetic_settings
        yield connection

    alembic = Mock()
    migration_context = Mock()
    migration_context.get_current_heads.return_value = ("parent",)
    monkeypatch.setattr(create_revision, "checked_connection", fake_connection)
    monkeypatch.setattr(create_revision, "command", alembic)
    monkeypatch.setattr(MigrationContext, "configure", Mock(return_value=migration_context))
    return alembic, migration_context


async def test_generate_only_upgrades_to_parent(
    alembic_stubs: tuple[Mock, Mock], synthetic_settings: Settings, tmp_path: Path
) -> None:
    """Генератор сохраняет операцию создания таблицы и не применяет новую ревизию."""
    config = Config()
    alembic, migration_context = alembic_stubs
    path = tmp_path / "revision.py"
    alembic.revision.return_value = Mock(spec=Script, path=str(path))
    create_table = CreateTableOp("example", [Column("id", Integer, primary_key=True)])
    directive = MigrationScript(None, UpgradeOps([create_table]), DowngradeOps([]))

    def process_nonempty_revision(
        _config: Config,
        *,
        message: str,
        autogenerate: bool,
        head: str,
        process_revision_directives: Callable[[Mock, str, list[MigrationScript]], None],
    ) -> object:
        assert (message, autogenerate, head) == ("add table", True, "parent")
        directives = [directive]
        process_revision_directives(migration_context, head, directives)
        assert directives == [directive]
        assert [operations.ops for operations in directive.upgrade_ops_list] == [[create_table]]
        return DEFAULT

    alembic.revision.side_effect = process_nonempty_revision

    result = await create_revision.generate_revision(
        config, synthetic_settings, "parent", "add table"
    )
    assert result == path
    assert alembic.mock_calls == [
        call.upgrade(config, "parent"),
        call.revision(
            config,
            message="add table",
            autogenerate=True,
            head="parent",
            process_revision_directives=ANY,
        ),
    ]
    assert isinstance(config.attributes["connection"], Connection)


async def test_generate_stops_if_database_revision_does_not_match_parent(
    alembic_stubs: tuple[Mock, Mock], synthetic_settings: Settings
) -> None:
    """Если временная БД не дошла до исходной ревизии, генерация не начинается."""
    config = Config()
    alembic, migration_context = alembic_stubs
    migration_context.get_current_heads.return_value = ("different",)

    with pytest.raises(create_revision.RevisionError, match="starting revision"):
        await create_revision.generate_revision(config, synthetic_settings, "parent", "add table")
    assert alembic.mock_calls == [call.upgrade(config, "parent")]


async def test_empty_autogenerate_does_not_emit_a_revision(
    alembic_stubs: tuple[Mock, Mock], synthetic_settings: Settings
) -> None:
    """Пустая ревизия удаляется до записи, а генератор возвращает отсутствие файла."""
    alembic, migration_context = alembic_stubs

    def revision(
        _config: Config,
        *,
        message: str,
        autogenerate: bool,
        head: str,
        process_revision_directives: Callable[[Mock, str, list[MigrationScript]], None],
    ) -> list[MigrationScript]:
        assert (message, autogenerate, head) == ("add table", True, "parent")
        directives = [MigrationScript(None, UpgradeOps([]), DowngradeOps([]))]
        process_revision_directives(migration_context, head, directives)
        assert directives == []
        return directives

    alembic.revision.side_effect = revision
    result = await create_revision.generate_revision(
        Config(), synthetic_settings, "parent", "add table"
    )
    assert result is None


@pytest.mark.parametrize("heads", [[], ["left", "right"]], ids=["no-head", "multiple-heads"])
def test_invalid_head_count_stops_before_docker(
    heads: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Без единственной исходной ревизии команда сообщает об ошибке и не запускает БД."""
    monkeypatch.setattr(sys, "argv", ["create_revision", "-m", "add table"])
    monkeypatch.setattr(
        create_revision.ScriptDirectory,
        "from_config",
        Mock(return_value=Mock(get_heads=lambda: heads)),
    )
    postgres = Mock(side_effect=AssertionError("Docker must not start"))
    monkeypatch.setattr(create_revision, "temporary_postgres", postgres)

    assert create_revision.main() == 1
    assert "Exactly one existing Alembic head" in capsys.readouterr().err


@pytest.mark.parametrize("message", [" ", "x" * 81], ids=["blank", "too-long"])
def test_invalid_message_stops_before_docker(
    message: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Некорректное сообщение ревизии отклоняется с кодом 2 до запуска БД."""
    monkeypatch.setattr(sys, "argv", ["create_revision", "-m", message])
    postgres = Mock(side_effect=AssertionError("Docker must not start"))
    monkeypatch.setattr(create_revision, "temporary_postgres", postgres)

    with pytest.raises(SystemExit) as error:
        create_revision.main()
    assert error.value.code == 2
    assert "Use 1-80" in capsys.readouterr().err


@pytest.fixture
def temporary_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["create_revision", "-m", "add table"])
    monkeypatch.setattr(
        create_revision.ScriptDirectory,
        "from_config",
        Mock(return_value=Mock(get_heads=lambda: ["parent"])),
    )
    monkeypatch.setattr(
        create_revision, "temporary_postgres", Mock(return_value=nullcontext(49153))
    )


def test_cli_reports_no_schema_changes(
    temporary_cli: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Без изменений схемы команда завершается успешно и не сообщает о создании файла."""
    monkeypatch.setattr(create_revision, "generate_revision", AsyncMock(return_value=None))

    assert create_revision.main() == 0
    assert capsys.readouterr().out == "No schema changes; no revision created.\n"


def test_cli_does_not_print_credentials_on_alembic_error(
    temporary_cli: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ошибка Alembic даёт код 1 и диагностику без пароля из текста исключения."""
    secret = "synthetic-password-never-print"
    monkeypatch.setattr(
        create_revision, "generate_revision", AsyncMock(side_effect=CommandError(secret))
    )

    assert create_revision.main() == 1
    output = capsys.readouterr()
    assert "Revision generation failed (CommandError)" in output.err
    assert secret not in output.err
    assert output.out == ""


def test_alembic_env_uses_explicit_connection_without_loading_dotenv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Конфигурация Alembic использует переданное соединение, не загружая рабочие настройки."""
    connection = Mock(spec=Connection)
    config = Config()
    config.attributes["connection"] = connection
    monkeypatch.setattr(context, "config", config, raising=False)
    configure = Mock()
    migrations = Mock()
    forbidden_settings = Mock(side_effect=AssertionError("Working settings must not be loaded"))
    monkeypatch.setattr(context, "configure", configure)
    monkeypatch.setattr(context, "begin_transaction", Mock(return_value=nullcontext()))
    monkeypatch.setattr(context, "run_migrations", migrations)
    monkeypatch.setattr(base, "load_settings", forbidden_settings)

    runpy.run_path(str(create_revision.BACKEND_DIR / "app" / "alembic" / "env.py"))

    configure.assert_called_once_with(connection=connection, target_metadata=ANY, compare_type=True)
    migrations.assert_called_once_with()
