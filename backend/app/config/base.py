from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

_ENV_FILE = Path(__file__).parents[2] / ".env"


class Settings(BaseSettings):
    """Проверяемые настройки БД; dotenv читается только явным загрузчиком."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    postgres_user: str = Field(min_length=1)
    postgres_password: SecretStr = Field(min_length=1)
    postgres_host: str = Field(min_length=1)
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = Field(min_length=1)

    @property
    def database_url(self) -> URL:
        """Строит asyncpg URL, передавая адрес хоста и порт отдельно."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


class _CloudflareSettings(Settings):
    """Настройки БД с необязательными параметрами Workers AI."""

    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None

    @field_validator("cloudflare_account_id")
    @classmethod
    def empty_cloudflare_account_id_is_unset(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value

    @field_validator("cloudflare_api_token")
    @classmethod
    def empty_cloudflare_token_is_unset(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            return None
        return value


class ApiSettings(_CloudflareSettings):
    """Конфигурация API: настройки БД и параметры гостевых сессий."""

    guest_session_secret: SecretStr = Field(min_length=32)
    guest_session_secure: bool = True

    @property
    def guest_session_key(self) -> bytes:
        return self.guest_session_secret.get_secret_value().encode("utf-8")


class NewsWorkerSettings(_CloudflareSettings):
    """Конфигурация воркера новостей: настройки БД и необязательные параметры Workers AI."""


class _RuntimeSettings(Settings):
    """Рабочая конфигурация dotenv; чтение отложено до загрузки настроек."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE)


class _RuntimeApiSettings(ApiSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE)


class _RuntimeNewsWorkerSettings(NewsWorkerSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE)


def load_settings() -> Settings:
    """Читает настройки БД из backend/.env и окружения, не изменяя os.environ.

    Переменные окружения имеют приоритет. Тесты должны передавать полный
    набор значений в Settings и не вызывать этот рабочий загрузчик.
    """
    return _RuntimeSettings.model_validate({})


def load_api_settings() -> ApiSettings:
    """Читает и проверяет настройки API при запуске приложения."""
    return _RuntimeApiSettings.model_validate({})


def load_news_worker_settings() -> NewsWorkerSettings:
    """Читает настройки БД и Workers AI для ручного запуска воркера."""
    return _RuntimeNewsWorkerSettings.model_validate({})
