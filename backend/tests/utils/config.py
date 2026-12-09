import os
from pathlib import Path

from dotenv import dotenv_values

from app.config.base import Settings


def load_test_settings(env_file: Path | None = None) -> Settings:
    """Загружает пять обязательных TEST_POSTGRES_* без рабочего dotenv и defaults.

    Читается только явно переданный файл, окружение имеет приоритет. Подстановки
    ${...} отключены, чтобы файл не подхватывал значения рабочего окружения.
    Пароль администратора не передаётся в настройки приложения. Отсутствующий
    файл или неверное значение останавливают загрузку до создания engine.
    """
    values: dict[str, str | None] = {}
    if env_file is not None:
        with env_file.open(encoding="utf-8") as stream:
            values.update(dotenv_values(stream=stream, interpolate=False))

    names = (
        "TEST_POSTGRES_HOST",
        "TEST_POSTGRES_PORT",
        "TEST_POSTGRES_USER",
        "TEST_POSTGRES_PASSWORD",
        "TEST_POSTGRES_DB",
    )
    for name in names:
        if name in os.environ:
            values[name] = os.environ[name]

    # Явные ключи, включая отсутствующие, исключают default порта и fallback POSTGRES_*.
    return Settings.model_validate(
        {
            "postgres_host": values.get("TEST_POSTGRES_HOST"),
            "postgres_port": values.get("TEST_POSTGRES_PORT"),
            "postgres_user": values.get("TEST_POSTGRES_USER"),
            "postgres_password": values.get("TEST_POSTGRES_PASSWORD"),
            "postgres_db": values.get("TEST_POSTGRES_DB"),
        }
    )
