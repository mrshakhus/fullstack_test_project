"""Проверки CLI Playwright; процессы Docker подменяются без запуска инфраструктуры."""

import os
import shlex
import signal
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

import pytest

FRONTEND_DIR = Path(__file__).resolve().parents[2]
RUNNER = FRONTEND_DIR / "scripts" / "run_playwright.py"
FAKE_DOCKER_PATH = Path(__file__).with_name("fake_docker.py").resolve()


@pytest.fixture
def docker_stub(tmp_path: Path) -> Path:
    """Единственный docker в PATH дочернего процесса; реальный клиент недоступен."""
    executable = tmp_path / "docker"
    command = shlex.join([sys.executable, "-I", str(FAKE_DOCKER_PATH)])
    _ = executable.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    executable.chmod(0o700)
    return tmp_path


def _run_cli(
    directory: Path, mode: str, **env_overrides: str
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    log = directory / "docker.log"
    log.write_text("", encoding="utf-8")
    socket = f"unix://{directory / 'docker.sock'}"
    result = subprocess.run(
        [sys.executable, "-I", str(RUNNER), mode],
        cwd=directory,
        env={
            "HOME": str(directory),
            "PATH": str(directory),
            "DOCKER_HOST": socket,
            "STUB_SOCKET": socket,
            "STUB_LOG": str(log),
            **env_overrides,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    return result, [shlex.split(line) for line in log.read_text(encoding="utf-8").splitlines()]


def _docker_command(call: list[str]) -> list[str]:
    host_flag, _socket, *command = call
    assert host_flag == "--host"
    assert command, f"Missing Docker command in {call!r}"
    return command


def _flag_value(command: list[str], flag: str) -> str:
    for option, value in pairwise(command):
        if option == flag:
            return value
    pytest.fail(f"Missing value for {flag} in {command!r}")


def _assert_discovery_calls(build: list[str], discovery: list[str]) -> None:
    assert _docker_command(build)[0] == "build"
    command = _docker_command(discovery)
    assert command[0] == "run"
    assert command[-4:] == ["run", "test:e2e", "--", "--list"]
    assert _flag_value(command, "--network") == "none"
    assert _flag_value(command, "--env") == "API_PROXY_TARGET=http://api:8000"


def _e2e_project_and_steps(calls: list[list[str]]) -> tuple[str, list[str]]:
    """Возвращает этапы прогона, проверив изоляцию Compose-проекта."""
    build, discovery, *compose_calls = calls
    _assert_discovery_calls(build, discovery)
    assert compose_calls, "Expected Compose calls after successful discovery"
    project = _flag_value(compose_calls[0], "--project-name")
    assert project.startswith("dayspace-e2e-")
    backend_dir = FRONTEND_DIR.parent / "backend"
    expected_files = [
        str(backend_dir / "compose.test.yml"),
        str(backend_dir / "compose.playwright.yml"),
    ]
    steps: list[str] = []
    for call in compose_calls:
        command = _docker_command(call)
        assert command[0] == "compose"
        assert _flag_value(command, "--project-name") == project
        assert _flag_value(command, "--env-file") == os.devnull
        files = [value for option, value in pairwise(command) if option == "-f"]
        assert files == expected_files
        step, *args = command[command.index(expected_files[-1]) + 1 :]
        if step == "up":
            assert "--wait" in args and args[-1] == "api"
        if step == "run":
            assert "--rm" in args and args[-1] == "playwright"
        steps.append(step)
    return project, steps


def test_invalid_mode_does_not_call_docker(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "invalid")

    assert result.returncode == 2
    assert "invalid choice" in result.stderr
    assert calls == []


def test_remote_docker_is_rejected_before_build(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "e2e", DOCKER_HOST="tcp://remote.invalid:2375")

    assert result.returncode == 2
    assert "local Docker daemon" in result.stderr
    assert calls == []


def test_browser_runs_offline_and_preserves_playwright_status(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "browser", STUB_BROWSER_STATUS="7")

    assert result.returncode == 7, result.stderr
    build, run = map(_docker_command, calls)
    assert build[0] == "build"
    assert run[0] == "run"
    assert _flag_value(run, "--network") == "none"
    assert "--rm" in run
    assert run[-1] == _flag_value(build, "-t")


def test_explicit_context_overrides_docker_host(docker_stub: Path) -> None:
    result, calls = _run_cli(
        docker_stub,
        "browser",
        DOCKER_CONTEXT="local-stub",
        DOCKER_HOST="tcp://ignored.invalid:2375",
    )

    assert result.returncode == 0, result.stderr
    inspect, build, run = calls
    assert inspect[:2] == ["context", "inspect"]
    assert inspect[-1] == "local-stub"
    assert build[:2] == run[:2] == ["--host", f"unix://{docker_stub / 'docker.sock'}"]


def test_e2e_without_scenarios_never_starts_compose(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "e2e", STUB_LIST_STATUS="1")

    assert result.returncode == 1
    assert "No tests found" in result.stderr
    build, discovery = calls
    _assert_discovery_calls(build, discovery)


def test_e2e_success_uses_separate_projects_for_each_run(docker_stub: Path) -> None:
    first_result, first_calls = _run_cli(docker_stub, "e2e")
    second_result, second_calls = _run_cli(docker_stub, "e2e")

    assert first_result.returncode == 0, first_result.stderr
    assert second_result.returncode == 0, second_result.stderr
    first_project, first_steps = _e2e_project_and_steps(first_calls)
    second_project, second_steps = _e2e_project_and_steps(second_calls)
    assert first_steps == second_steps == ["config", "build", "up", "run", "down"]
    assert first_project != second_project


def test_e2e_failed_start_cleans_up_without_running_tests(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "e2e", STUB_UP_STATUS="17")

    assert result.returncode == 17, result.stderr
    _, steps = _e2e_project_and_steps(calls)
    assert steps == ["config", "build", "up", "down"]


@pytest.mark.parametrize(
    ("run_status", "down_status", "exit_code", "reports_cleanup_error"),
    [
        pytest.param("19", "0", 19, False, id="playwright-failure"),
        pytest.param("0", "23", 1, True, id="cleanup-failure"),
        pytest.param("19", "23", 19, True, id="both-fail"),
    ],
)
def test_e2e_reports_failures_without_masking_playwright_status(
    docker_stub: Path,
    run_status: str,
    down_status: str,
    exit_code: int,
    reports_cleanup_error: bool,
) -> None:
    result, calls = _run_cli(
        docker_stub, "e2e", STUB_RUN_STATUS=run_status, STUB_DOWN_STATUS=down_status
    )

    assert result.returncode == exit_code, result.stderr
    project, steps = _e2e_project_and_steps(calls)
    assert steps == ["config", "build", "up", "run", "down"]
    assert (f"Could not clean up the {project}" in result.stderr) == reports_cleanup_error


@pytest.mark.parametrize(
    ("signum", "exit_code"),
    [
        pytest.param(signal.SIGINT, 130, id="sigint"),
        pytest.param(signal.SIGTERM, 143, id="sigterm"),
    ],
)
def test_e2e_cleans_up_when_interrupted(
    docker_stub: Path, signum: signal.Signals, exit_code: int
) -> None:
    result, calls = _run_cli(docker_stub, "e2e", STUB_RUN_SIGNAL=str(signum.value))

    assert result.returncode == exit_code, result.stderr
    _, steps = _e2e_project_and_steps(calls)
    assert steps == ["config", "build", "up", "run", "down"]
