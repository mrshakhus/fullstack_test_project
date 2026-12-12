"""Запускает Playwright с заглушкой API или с временным стеком FastAPI."""

import argparse
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Never

FRONTEND_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = FRONTEND_DIR.parent / "backend"
IMAGE = "dayspace-playwright:local"
ARTIFACTS_MOUNT = "/artifacts"
WAIT_TIMEOUT_SECONDS = 150


class RunError(Exception):
    """Раннер не смог безопасно выполнить или завершить прогон."""

    def __init__(self, message: str, *, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def _run(command: Sequence[str], env: dict[str, str], *, capture: bool = False) -> str:
    """Выполняет команду без shell, обычно не перехватывая вывод Docker."""
    result = subprocess.run(
        command, env=env, check=True, text=True, stdout=subprocess.PIPE if capture else None
    )
    return result.stdout.strip() if capture else ""


def _local_docker() -> tuple[list[str], dict[str, str]]:
    """Фиксирует локальный Unix-сокет; DOCKER_CONTEXT имеет приоритет над DOCKER_HOST."""
    executable = shutil.which("docker")
    if executable is None:
        raise RunError("Docker was not found.")
    env = os.environ.copy()
    context = env.pop("DOCKER_CONTEXT", "")
    host = env.pop("DOCKER_HOST", "")
    if context or not host:
        context = context or _run([executable, "context", "show"], env, capture=True)
        host = _run(
            [executable, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", context],
            env,
            capture=True,
        )
    if not host.startswith("unix:///"):
        raise RunError("A local Docker daemon accessed via a Unix socket is required.", exit_code=2)
    return [executable, "--host", host], env


def _artifacts_dir(mode: str) -> Path:
    """Оставляет отдельный каталог прогона, доступный по группе без запуска от root."""
    parent = FRONTEND_DIR / "test-results"
    parent.mkdir(mode=0o700, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=f"{mode}-", dir=parent))
    # Файлы контейнера должны наследовать группу папки на хосте.
    directory.chmod(stat.S_ISGID | 0o770)
    print(f"Playwright artifacts: {directory}", flush=True)
    return directory


def _run_browser(docker: list[str], env: dict[str, str]) -> Never:
    """Передаёт процесс Docker, чтобы он получал сигналы напрямую."""
    artifacts = _artifacts_dir("browser")
    command = [
        *docker,
        "run",
        "--rm",
        "--init",
        "--network",
        "none",
        "--shm-size",
        "1g",
        "--group-add",
        str(artifacts.stat().st_gid),
        "--mount",
        f"type=bind,source={artifacts},target={ARTIFACTS_MOUNT}",
        IMAGE,
        "sh",
        "-c",
        f"umask 007; exec npm run test:browser -- --output={ARTIFACTS_MOUNT}/results",
    ]
    os.execve(docker[0], command, env)


def _check_e2e_tests_exist(docker: list[str], env: dict[str, str]) -> None:
    """Проверяет, что Playwright обнаружил сценарии, не запуская стек."""
    _run(
        [
            *docker,
            "run",
            "--rm",
            "--network",
            "none",
            "--env",
            "API_PROXY_TARGET=http://api:8000",
            IMAGE,
            "npm",
            "run",
            "test:e2e",
            "--",
            "--list",
        ],
        env,
    )


@contextmanager
def _e2e_stack(
    docker: list[str], env: dict[str, str], artifacts: Path
) -> Generator[tuple[list[str], dict[str, str]], None, None]:
    """Ждёт готовности API и убирает только созданный здесь Compose-проект."""
    project = f"dayspace-e2e-{secrets.token_hex(8)}"
    test_env = {
        **env,
        "PLAYWRIGHT_HOST_RESULTS_DIR": str(artifacts),
        "PLAYWRIGHT_HOST_RESULTS_DIR_GROUP_ID": str(artifacts.stat().st_gid),
        "TEST_POSTGRES_HOST": "postgres_test",
        "TEST_POSTGRES_PORT": "5432",
        "TEST_POSTGRES_USER": "dayspace_e2e_user",
        "TEST_POSTGRES_DB": "dayspace_e2e",
        "TEST_POSTGRES_ADMIN_PASSWORD": secrets.token_hex(32),
        "TEST_POSTGRES_PASSWORD": secrets.token_hex(32),
        "PLAYWRIGHT_GUEST_SESSION_SECRET": secrets.token_hex(32),
    }
    compose = [
        *docker,
        "compose",
        "--project-name",
        project,
        "--env-file",
        os.devnull,
        "-f",
        str(BACKEND_DIR / "compose.test.yml"),
        "-f",
        str(BACKEND_DIR / "compose.playwright.yml"),
    ]
    _run([*compose, "config", "--quiet"], test_env)
    _run([*compose, "build", "api"], test_env)
    try:
        _run(
            [
                *compose,
                "up",
                "-d",
                "--wait",
                "--wait-timeout",
                str(WAIT_TIMEOUT_SECONDS),
                "--no-build",
                "api",
            ],
            test_env,
        )
        yield compose, test_env
    finally:
        # Ошибка уборки не должна затереть сбой запуска или тестов.
        original_error = sys.exception()
        try:
            _run([*compose, "down"], test_env)
        except (OSError, subprocess.CalledProcessError):
            message = f"Could not clean up the {project} test environment."
            if original_error is None:
                raise RunError(message) from None
            print(message, file=sys.stderr)


def _run_e2e(docker: list[str], env: dict[str, str]) -> None:
    _check_e2e_tests_exist(docker, env)
    with _e2e_stack(docker, env, _artifacts_dir("e2e")) as (compose, test_env):
        _run([*compose, "run", "--rm", "--no-deps", "-T", "playwright"], test_env)


def main() -> int:
    """Собирает общий образ и возвращает код выбранного прогона."""
    parser = argparse.ArgumentParser(description="Run Playwright in an isolated Docker container.")
    parser.add_argument("mode", choices=("browser", "e2e"))
    mode: str = parser.parse_args().mode
    try:
        docker, env = _local_docker()
        dockerfile = FRONTEND_DIR / "Dockerfile.playwright"
        _run([*docker, "build", "-f", str(dockerfile), "-t", IMAGE, str(FRONTEND_DIR)], env)
        if mode == "browser":
            _run_browser(docker, env)
        else:
            _run_e2e(docker, env)
    except RunError as error:
        print(f"Error: {error}", file=sys.stderr)
        return error.exit_code
    except subprocess.CalledProcessError as error:
        return error.returncode if error.returncode > 0 else 128 - error.returncode
    except OSError as error:
        print(f"Could not run a command ({type(error).__name__}).", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _exit_on_sigterm(signum: int, _frame: FrameType | None) -> None:
    """Завершает процесс через finally, чтобы убрать запущенный E2E-стек."""
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    raise SystemExit(main())
