from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config.base import Settings
from tests.utils.config import load_test_settings


@pytest.fixture
def test_environment(synthetic_settings: Settings) -> dict[str, str]:
    return {
        "TEST_POSTGRES_HOST": synthetic_settings.postgres_host,
        "TEST_POSTGRES_PORT": str(synthetic_settings.postgres_port),
        "TEST_POSTGRES_USER": synthetic_settings.postgres_user,
        "TEST_POSTGRES_PASSWORD": synthetic_settings.postgres_password.get_secret_value(),
        "TEST_POSTGRES_DB": synthetic_settings.postgres_db,
    }


def test_loads_all_test_environment_fields(
    monkeypatch: pytest.MonkeyPatch,
    test_environment: dict[str, str],
    synthetic_settings: Settings,
) -> None:
    for name, value in test_environment.items():
        monkeypatch.setenv(name, value)

    assert load_test_settings() == synthetic_settings


def test_environment_overrides_and_complements_explicit_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    test_environment: dict[str, str],
    synthetic_settings: Settings,
) -> None:
    env_file = tmp_path / "synthetic.env"
    file_values = test_environment | {"TEST_POSTGRES_HOST": "file.example.invalid"}
    del file_values["TEST_POSTGRES_PORT"]
    _ = env_file.write_text(
        "\n".join(f"{name}={value}" for name, value in file_values.items()), encoding="utf-8"
    )
    monkeypatch.setenv("TEST_POSTGRES_HOST", synthetic_settings.postgres_host)
    monkeypatch.setenv("TEST_POSTGRES_PORT", str(synthetic_settings.postgres_port))

    assert load_test_settings(env_file) == synthetic_settings


@pytest.mark.parametrize("field", ["host", "port", "user", "password", "db"])
def test_missing_test_field_never_uses_runtime_environment_or_default(
    field: str, monkeypatch: pytest.MonkeyPatch, test_environment: dict[str, str]
) -> None:
    missing = f"TEST_POSTGRES_{field.upper()}"
    for name, value in test_environment.items():
        monkeypatch.setenv(name.removeprefix("TEST_"), value)
        if name != missing:
            monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError) as error:
        load_test_settings()

    assert [item["loc"] for item in error.value.errors()] == [(f"postgres_{field}",)]
