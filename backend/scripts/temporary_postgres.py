"""Общий жизненный цикл одноразовой PostgreSQL для локальных CLI."""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from uuid import uuid4

_WAIT_TIMEOUT_SECONDS = 150


class TemporaryPostgresError(Exception):
    """Не удалось безопасно запустить или убрать временную БД."""


def run_command(
    command: Sequence[str], *, cwd: Path, env: dict[str, str] | None = None, capture: bool = False
) -> str:
    """Запускает команду без shell, при необходимости возвращает stdout."""
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else ""


def _local_docker(backend_dir: Path) -> tuple[list[str], dict[str, str]]:
    """Фиксирует локальный Unix-сокет Docker; TCP и SSH не допускаются."""
    executable = shutil.which("docker")
    if executable is None:
        raise TemporaryPostgresError("Docker was not found.")
    env = os.environ.copy()
    context = env.pop("DOCKER_CONTEXT", "")
    host = env.pop("DOCKER_HOST", "")
    if context or not host:
        context = context or run_command(
            [executable, "context", "show"], cwd=backend_dir, env=env, capture=True
        )
        host = run_command(
            [executable, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", context],
            cwd=backend_dir,
            env=env,
            capture=True,
        )
    if not host.startswith("unix:///"):
        raise TemporaryPostgresError(
            "A local Docker daemon accessed via a Unix socket is required."
        )
    return [executable, "--host", host], env


@contextmanager
def temporary_postgres(
    backend_dir: Path,
    *,
    project_prefix: str,
    env_file: Path,
    expected_endpoint: str | None = None,
    postgres_env: dict[str, str] | None = None,
) -> Generator[int]:
    """Поднимает только postgres_test, возвращает loopback-порт и убирает свой проект."""
    project = f"{project_prefix}-{uuid4().hex}"
    docker, env = _local_docker(backend_dir)
    if postgres_env is not None:
        env = {name: value for name, value in env.items() if not name.startswith("COMPOSE_")}
        env.update(postgres_env)
    compose = [
        *docker,
        "compose",
        "--project-name",
        project,
        "--env-file",
        str(env_file),
        "-f",
        "compose.test.yml",
    ]

    def run(*args: str, capture: bool = False) -> str:
        return run_command([*compose, *args], cwd=backend_dir, env=env, capture=capture)

    print(f"Starting PostgreSQL ({project})", flush=True)
    run("config", "--quiet")
    try:
        # Даже неудачный up может оставить ресурсы.
        run("up", "-d", "--wait", "--wait-timeout", str(_WAIT_TIMEOUT_SECONDS), "postgres_test")
        endpoint = run("port", "postgres_test", "5432", capture=True)
        match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", endpoint)
        if match is None or int(match[1]) > 65535:
            raise TemporaryPostgresError("Docker did not publish PostgreSQL on a loopback port.")
        if expected_endpoint is not None and endpoint != expected_endpoint:
            raise TemporaryPostgresError(
                "The published Docker port does not match the pytest settings."
            )
        yield int(match[1])
    finally:
        original_error = sys.exception()
        print(f"Cleaning up ({project})", flush=True)
        try:
            run("down")
        except (OSError, subprocess.CalledProcessError):
            message = f"Could not clean up the {project} test environment."
            if original_error is None:
                raise TemporaryPostgresError(message) from None
            print(message, file=sys.stderr)


def exit_on_sigterm(signum: int, _frame: FrameType | None) -> None:
    """Преобразует SIGTERM в выход Python, чтобы выполнились блоки finally."""
    raise SystemExit(128 + signum)
