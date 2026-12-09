import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from alembic.util.exc import CommandError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.config.base import Settings
from scripts import migrate_test_db
from tests.utils.database import DatabaseTargetError


@pytest.fixture(autouse=True)
def command_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["migrate_test_db"])


@pytest.fixture(autouse=True)
def settings_loader(monkeypatch: pytest.MonkeyPatch, synthetic_settings: Settings) -> Mock:
    loader = Mock(spec=migrate_test_db.load_test_settings, return_value=synthetic_settings)
    monkeypatch.setattr(migrate_test_db, "load_test_settings", loader)
    return loader


@pytest.fixture(autouse=True)
def migrate(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    migration = AsyncMock(spec=migrate_test_db.migrate_test_database)
    monkeypatch.setattr(migrate_test_db, "migrate_test_database", migration)
    return migration


@pytest.mark.parametrize("env_file", [None, "synthetic.env"])
def test_success_passes_selected_configuration_and_returns_zero(
    env_file: str | None,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_settings: Settings,
    settings_loader: Mock,
    migrate: AsyncMock,
) -> None:
    if env_file is not None:
        monkeypatch.setattr(sys, "argv", ["migrate_test_db", "--env-file", env_file])

    assert migrate_test_db.main() == 0

    settings_loader.assert_called_once_with(Path(env_file) if env_file is not None else None)
    migrate.assert_awaited_once_with(synthetic_settings)


def test_invalid_settings_stop_before_migration(
    synthetic_settings: Settings,
    settings_loader: Mock,
    migrate: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = synthetic_settings.postgres_password.get_secret_value()
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(synthetic_settings.model_dump() | {"postgres_port": secret})
    assert [item["loc"] for item in error.value.errors()] == [("postgres_port",)]
    assert error.value.errors()[0]["input"] == secret
    settings_loader.side_effect = error.value

    assert migrate_test_db.main() == 1

    migrate.assert_not_called()
    assert "Invalid test database settings" in caplog.text
    output = capsys.readouterr()
    assert secret not in caplog.text + output.out + output.err


@pytest.mark.parametrize("error_type", [OSError, UnicodeError])
def test_unreadable_configuration_stops_before_migration(
    error_type: type[Exception],
    settings_loader: Mock,
    migrate: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings_loader.side_effect = error_type("synthetic-sensitive-file-detail")

    assert migrate_test_db.main() == 1

    migrate.assert_not_called()
    assert "Cannot read the requested test dotenv file" in caplog.text
    assert "synthetic-sensitive-file-detail" not in caplog.text


def test_target_mismatch_returns_failure(
    migrate: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    migrate.side_effect = DatabaseTargetError(
        "Connected database or user does not match test settings."
    )

    assert migrate_test_db.main() == 1

    assert "Connected database or user does not match test settings" in caplog.text


@pytest.mark.parametrize("error_type", [SQLAlchemyError, OSError, CommandError])
def test_migration_error_returns_failure_without_disclosing_details(
    error_type: type[Exception],
    migrate: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = "synthetic-driver-secret"
    migrate.side_effect = error_type(f"Driver connection failed: {secret}")

    assert migrate_test_db.main() == 1

    assert f"Test database migrations failed ({error_type.__name__})" in caplog.text
    output = capsys.readouterr()
    assert secret not in caplog.text + output.out + output.err
