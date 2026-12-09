"""Запускает тесты с отдельной временной PostgreSQL через Docker Compose."""

import argparse
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from uuid import uuid4

from pydantic import ValidationError

from tests.utils.config import load_test_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = BACKEND_DIR / "tests" / "integration"
ENV_FILE = BACKEND_DIR / ".env.test"
PROJECT_PREFIX = "project-template-test"
WAIT_TIMEOUT_SECONDS = 150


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


def _run(
    command: Sequence[str], *, env: dict[str, str] | None = None, capture: bool = False
) -> str:
    """Выполняет команду из backend без shell; ненулевой код прерывает этап.

    Вывод обычно виден сразу. Только для команд, чей stdout нужен вызывающему коду
    (например, определение порта), возвращаем его как текст; stderr не перехватываем.
    """
    result = subprocess.run(
        command,
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else ""


def _local_docker() -> tuple[list[str], dict[str, str]]:
    """Выбирает Unix-сокет Docker и фиксирует его для всех действий с проектом.

    Явный DOCKER_CONTEXT имеет приоритет над DOCKER_HOST. После выбора убираем
    обе переменные из окружения дочерних Docker-команд, чтобы адрес задавал `--host`.
    TCP и SSH не подходят: pytest ожидает локально опубликованный порт.
    """
    executable = shutil.which("docker")
    if executable is None:
        raise TestRunError("Docker was not found.")
    env = os.environ.copy()
    context = env.pop("DOCKER_CONTEXT", "")
    host = env.pop("DOCKER_HOST", "")
    if context or not host:
        context = context or _run([executable, "context", "show"], env=env, capture=True)
        host = _run(
            [executable, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", context],
            env=env,
            capture=True,
        )
    if not host.startswith("unix:///"):
        raise TestRunError("A local Docker daemon accessed via a Unix socket is required.")
    return [executable, "--host", host], env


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


@contextmanager
def _test_database(expected_endpoint: str) -> Generator[None]:
    """Поднимает отдельный Compose-проект на время миграций и обоих прогонов.

    Случайное имя отделяет ресурсы запуска от ручного проекта и других прогонов.
    Порт при этом по-прежнему берётся из тестовых настроек: если порт занят,
    `up` падает, а `down` убирает только ресурсы нового проекта.
    """
    project = f"{PROJECT_PREFIX}-{uuid4().hex}"
    docker, env = _local_docker()
    compose = [
        *docker,
        "compose",
        "--project-name",
        project,
        "--env-file",
        str(ENV_FILE),
        "-f",
        "compose.test.yml",
    ]
    print(f"Starting PostgreSQL ({project})", flush=True)
    _run([*compose, "config", "--quiet"], env=env)
    try:
        # Даже неудачный up может оставить ресурсы, поэтому он внутри try.
        _run(
            [
                *compose,
                "up",
                "-d",
                "--wait",
                "--wait-timeout",
                str(WAIT_TIMEOUT_SECONDS),
                "postgres_test",
            ],
            env=env,
        )
        actual_endpoint = _run([*compose, "port", "postgres_test", "5432"], env=env, capture=True)
        if actual_endpoint != expected_endpoint:
            raise TestRunError("The published Docker port does not match the pytest settings.")
        yield
    finally:
        # Не подменяем ошибку миграций или тестов ошибкой уборки.
        original_error = sys.exception()
        print(f"Cleaning up ({project})", flush=True)
        try:
            _run([*compose, "down"], env=env)
        except (OSError, subprocess.CalledProcessError):
            message = f"Could not clean up the {project} test environment."
            if original_error is None:
                raise TestRunError(message) from None
            print(message, file=sys.stderr)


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
            _run([*pytest_cmd, "tests/unit"], env=pytest_env)

        with _test_database(_expected_endpoint()):
            print("Applying test database migrations", flush=True)
            _run([python, "-m", "scripts.migrate_test_db", "--env-file", str(ENV_FILE)])
            integration_cmd = [*pytest_cmd, *targets, "--test-env-file", str(ENV_FILE)]
            for attempt in (1, 2):
                print(f"Integration run {attempt}/2", flush=True)
                _run(integration_cmd, env=pytest_env)
    except TestRunError as error:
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


def _exit_on_sigterm(signum: int, _frame: FrameType | None) -> None:
    """Преобразует SIGTERM в выход Python, чтобы выполнились блоки finally."""
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    raise SystemExit(main())
