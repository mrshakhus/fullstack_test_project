import os

import pytest
from pydantic import SecretStr

from app.config.base import NewsWorkerSettings, Settings


@pytest.fixture(autouse=True)
def isolated_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Изолирует настройки БД, гостевых сессий и Cloudflare на время unit-теста."""
    prefixes = ("POSTGRES_", "TEST_POSTGRES_", "GUEST_SESSION_", "CLOUDFLARE_")
    for name in tuple(os.environ):
        if name.upper().startswith(prefixes):
            monkeypatch.delenv(name)


@pytest.fixture
def synthetic_settings() -> Settings:
    return Settings(
        postgres_host="database.example.invalid",
        postgres_port=15432,
        postgres_user="synthetic_user",
        postgres_password=SecretStr("synthetic-password@:/"),
        postgres_db="synthetic_database",
    )


@pytest.fixture
def synthetic_worker_settings(synthetic_settings: Settings) -> NewsWorkerSettings:
    return NewsWorkerSettings.model_validate(synthetic_settings.model_dump())
