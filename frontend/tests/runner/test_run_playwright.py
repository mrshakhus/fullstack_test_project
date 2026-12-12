"""Проверки CLI Playwright; процессы Docker подменяются без запуска инфраструктуры."""

import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
RUNNER_RELATIVE_PATH = Path("frontend/scripts/run_playwright.py")
FAKE_DOCKER_PATH = Path(__file__).with_name("fake_docker.py").resolve()
RESULT_MARKER = "playwright-result.marker"


@pytest.fixture
def docker_stub(tmp_path: Path) -> Path:
    """Временный проект с копией раннера и подставным Docker вместо реального клиента."""
    sandbox_runner = tmp_path / RUNNER_RELATIVE_PATH
    sandbox_runner.parent.mkdir(parents=True)
    _ = shutil.copyfile(REPO_ROOT / RUNNER_RELATIVE_PATH, sandbox_runner)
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
        [sys.executable, "-I", str(directory / RUNNER_RELATIVE_PATH), mode],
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


def _e2e_project_and_steps(calls: list[list[str]], directory: Path) -> tuple[str, list[str]]:
    """Возвращает этапы прогона, проверив изоляцию Compose-проекта."""
    build, discovery, *compose_calls = calls
    _assert_discovery_calls(build, discovery)
    assert compose_calls, "Expected Compose calls after successful discovery"
    project = _flag_value(compose_calls[0], "--project-name")
    assert project.startswith("dayspace-e2e-")
    backend_dir = directory / "backend"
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


def _assert_reported_results_directory(
    result: subprocess.CompletedProcess[str], directory: Path, mode: str
) -> Path:
    reported_paths = [
        Path(line.removeprefix("Playwright artifacts: "))
        for line in result.stdout.splitlines()
        if line.startswith("Playwright artifacts: ")
    ]
    assert len(reported_paths) == 1, result.stdout
    (results_dir,) = reported_paths
    assert results_dir.parent == directory / "frontend" / "test-results"
    assert results_dir.name.startswith(f"{mode}-")
    assert results_dir.is_dir()
    assert stat.S_IMODE(results_dir.stat().st_mode) == (stat.S_ISGID | 0o770)
    return results_dir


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


def test_browser_mounts_results_directory_with_its_host_group(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "browser")

    assert result.returncode == 0, result.stderr
    build, run = map(_docker_command, calls)
    results_dir = _assert_reported_results_directory(result, docker_stub, "browser")
    assert _flag_value(run, "--group-add") == str(results_dir.stat().st_gid)
    assert _flag_value(run, "--mount") == f"type=bind,source={results_dir},target=/artifacts"
    image = _flag_value(build, "-t")
    assert run[run.index(image) + 1 :] == [
        "sh",
        "-c",
        "umask 007; exec npm run test:browser -- --output=/artifacts/results",
    ]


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
    assert not (docker_stub / "frontend" / "test-results").exists()


def test_e2e_runs_use_separate_projects_and_results_directories(docker_stub: Path) -> None:
    first_result, first_calls = _run_cli(docker_stub, "e2e")
    second_result, second_calls = _run_cli(docker_stub, "e2e")

    assert first_result.returncode == 0, first_result.stderr
    assert second_result.returncode == 0, second_result.stderr
    first_project, first_steps = _e2e_project_and_steps(first_calls, docker_stub)
    second_project, second_steps = _e2e_project_and_steps(second_calls, docker_stub)
    assert first_steps == second_steps == ["config", "build", "up", "run", "down"]
    assert first_project != second_project
    first_results_dir = _assert_reported_results_directory(first_result, docker_stub, "e2e")
    second_results_dir = _assert_reported_results_directory(second_result, docker_stub, "e2e")
    assert first_results_dir != second_results_dir
    assert (first_results_dir / RESULT_MARKER).is_file()
    assert (second_results_dir / RESULT_MARKER).is_file()


def test_e2e_failed_start_cleans_up_without_running_tests(docker_stub: Path) -> None:
    result, calls = _run_cli(docker_stub, "e2e", STUB_UP_STATUS="17")

    assert result.returncode == 17, result.stderr
    _, steps = _e2e_project_and_steps(calls, docker_stub)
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
    project, steps = _e2e_project_and_steps(calls, docker_stub)
    assert steps == ["config", "build", "up", "run", "down"]
    assert (f"Could not clean up the {project}" in result.stderr) == reports_cleanup_error
    results_dir = _assert_reported_results_directory(result, docker_stub, "e2e")
    assert (results_dir / RESULT_MARKER).is_file()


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
    _, steps = _e2e_project_and_steps(calls, docker_stub)
    assert steps == ["config", "build", "up", "run", "down"]
