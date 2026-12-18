"""Запускает тесты с отдельной временной PostgreSQL через Docker Compose."""

import argparse
import os
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from scripts.temporary_postgres import (
    TemporaryPostgresError,
    exit_on_sigterm,
    run_command,
    temporary_postgres,
)
from tests.utils.config import load_test_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = BACKEND_DIR / "tests" / "integration"
ENV_FILE = BACKEND_DIR / ".env.test"
PROJECT_PREFIX = "project-template-test"


class TestRunError(Exception):
    """Невозможно безопасно выполнить полный или интеграционный прогон."""


def _integration_targets(selectors: Sequence[str]) -> list[str]:
    """Проверяет пути до запуска Docker и сохраняет часть node ID после `::`.

    Пути разрешаются относительно backend, включая симлинки. В pytest передаются
    только пути внутри tests/integration; сам node ID проверяет pytest.
    """
    if not selectors:
        return ["tests/integration"]

    targets: list[str] = []
    for selector in selectors:
        path, separator, node_id = selector.partition("::")
        try:
            target = (BACKEND_DIR / path).resolve(strict=True)
        except OSError as error:
            raise TestRunError(f"Test path does not exist: {path}") from error
        if not target.is_relative_to(INTEGRATION_DIR) or (separator and not node_id):
            raise TestRunError(f"Select a path or node ID under tests/integration: {selector}")
        targets.append(f"{target.relative_to(BACKEND_DIR)}{separator}{node_id}")
    return targets


def _expected_endpoint() -> str:
    """Возвращает адрес, который pytest получит из тестовых настроек.

    Общий загрузчик учитывает приоритет переменных окружения. Принимаем только
    loopback и не выводим содержимое настроек при ошибке валидации.
    """
    try:
        settings = load_test_settings(ENV_FILE)
    except (OSError, UnicodeError, ValidationError):
        raise TestRunError("Could not load test settings from backend/.env.test.") from None
    if settings.postgres_host != "127.0.0.1":
        raise TestRunError("TEST_POSTGRES_HOST must be 127.0.0.1.")
    return f"127.0.0.1:{settings.postgres_port}"


def _parse_args() -> tuple[str, list[str]]:
    """Разбирает режим и селекторы; режим all не допускает выбор отдельных тестов."""
    parser = argparse.ArgumentParser(
        description="Run tests with an isolated, temporary PostgreSQL instance in Docker Compose."
    )
    parser.add_argument("mode", nargs="?", choices=("all", "integration"), default="all")
    parser.add_argument("selectors", nargs="*", metavar="PATH[::TEST]")
    args = parser.parse_args()
    mode: str = args.mode
    selectors: list[str] = args.selectors
    if mode == "all" and selectors:
        parser.error("The all mode does not accept test selectors.")
    return mode, selectors


def main() -> int:
    """Запускает pytest на временной БД и возвращает код завершения для CLI.

    В режиме all unit-тесты идут первыми. Интеграционный набор идёт двумя
    отдельными процессами pytest с теми же аргументами и на той же БД: так
    второй проход проверяет повторяемость без ручной очистки или миграций.
    """
    mode, selectors = _parse_args()
    python = sys.executable
    pytest_cmd = [python, "-m", "pytest"]
    pytest_env = os.environ.copy()
    pytest_env.pop("PYTEST_ADDOPTS", None)
    try:
        targets = _integration_targets(selectors)
        if mode == "all":
            print("Running unit tests", flush=True)
            run_command([*pytest_cmd, "tests/unit"], cwd=BACKEND_DIR, env=pytest_env)

        with temporary_postgres(
            BACKEND_DIR,
            project_prefix=PROJECT_PREFIX,
            env_file=ENV_FILE,
            expected_endpoint=_expected_endpoint(),
        ):
            print("Applying test database migrations", flush=True)
            run_command(
                [python, "-m", "scripts.migrate_test_db", "--env-file", str(ENV_FILE)],
                cwd=BACKEND_DIR,
            )
            integration_cmd = [*pytest_cmd, *targets, "--test-env-file", str(ENV_FILE)]
            for attempt in (1, 2):
                print(f"Integration run {attempt}/2", flush=True)
                run_command(integration_cmd, cwd=BACKEND_DIR, env=pytest_env)
    except (TestRunError, TemporaryPostgresError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except OSError as error:
        print(f"Could not run a command ({type(error).__name__}).", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, exit_on_sigterm)
    raise SystemExit(main())
