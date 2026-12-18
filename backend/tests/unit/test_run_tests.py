import runpy
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.config.base import Settings
from scripts import run_tests, temporary_postgres

DOCKER_BIN = "/synthetic/bin/docker"
LOCAL_UNIX_SOCKET = "unix:///synthetic/docker.sock"
REMOTE_HOST = "tcp://remote.example.invalid:2375"
PUBLISHED_POSTGRES_ADDRESS = "127.0.0.1:15432"
INTEGRATION_DIR = "tests/integration"
INTEGRATION_TEST_FILE = f"{INTEGRATION_DIR}/test_example.py"
UNIT_TEST_FILE = "tests/unit/test_example.py"
INTEGRATION_TEST_NODE_ID = f"{INTEGRATION_TEST_FILE}::test_example[case]"
FIRST_COMPOSE_ID = UUID(int=1)
SECOND_COMPOSE_ID = UUID(int=2)
FIRST_COMPOSE_PROJECT = f"project-template-test-{FIRST_COMPOSE_ID.hex}"
SECOND_COMPOSE_PROJECT = f"project-template-test-{SECOND_COMPOSE_ID.hex}"

type Command = tuple[str, ...]
type CommandOutcomes = dict[Command, str | BaseException]


def _expected_compose_command(*args: str, project: str = FIRST_COMPOSE_PROJECT) -> Command:
    # Собираем ожидаемую команду независимо от истории мока: так тест увидит
    # неверный сокет, Compose-файл или имя проекта, а не примет их за эталон.
    return (
        DOCKER_BIN,
        "--host",
        LOCAL_UNIX_SOCKET,
        "compose",
        "--project-name",
        project,
        "--env-file",
        str(run_tests.ENV_FILE),
        "-f",
        "compose.test.yml",
        *args,
    )


def _expected_pytest_command(target: str, *args: str) -> Command:
    # Проверяем запуск pytest тем же интерпретатором, а не поиск команды в PATH.
    return (sys.executable, "-m", "pytest", target, *args)


def _expected_integration_pytest_command(target: str) -> Command:
    # В отличие от unit-прогона, интеграционному pytest нужен явный тестовый env-файл.
    return _expected_pytest_command(target, "--test-env-file", str(run_tests.ENV_FILE))


def _expected_test_db_migration_command() -> Command:
    # У CLI миграций свой флаг --env-file; --test-env-file относится к pytest.
    return (sys.executable, "-m", "scripts.migrate_test_db", "--env-file", str(run_tests.ENV_FILE))


@pytest.fixture
def synthetic_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Файлы должны существовать для resolve(strict=True), но их содержимое не нужно:
    # дочерний pytest подменён. Unit-файл даёт существующий путь вне integration.
    for relative_path in (INTEGRATION_TEST_FILE, UNIT_TEST_FILE):
        path = tmp_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    monkeypatch.setattr(run_tests, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(run_tests, "INTEGRATION_DIR", tmp_path / INTEGRATION_DIR)
    monkeypatch.setattr(run_tests, "ENV_FILE", tmp_path / ".env.test")
    return tmp_path


@pytest.fixture
def command_outcomes(synthetic_backend: Path) -> CommandOutcomes:
    # Только `compose port` получает адрес БД; любой другой захват stdout
    # сценарий должен настроить явно, например для `docker context inspect`.
    return {_expected_compose_command("port", "postgres_test", "5432"): PUBLISHED_POSTGRES_ADDRESS}


@pytest.fixture
def subprocess_run_mock(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_settings: Settings,
    synthetic_backend: Path,
    command_outcomes: CommandOutcomes,
) -> Mock:
    # Подменяем запуск процессов, а не main() или _run(): решения раннера,
    # включая сверку адреса и обработку ошибок, остаются настоящими.
    def run_command(
        command: Sequence[str],
        *,
        cwd: Path,
        env: dict[str, str] | None,
        check: bool,
        text: bool,
        stdout: int | None,
    ) -> subprocess.CompletedProcess[str]:
        # Эти проверки остаются активны и когда команда настроена на сбой.
        assert cwd == synthetic_backend
        assert check is True
        assert text is True
        # Ключ — вся команда, включая имя проекта и флаги, а не только её этап.
        # Ошибка в аргументах не должна случайно получить ответ другой команды.
        reply = command_outcomes.get(tuple(command))
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, str):
            assert stdout == subprocess.PIPE, command
            return subprocess.CompletedProcess(command, 0, stdout=f"{reply}\n")
        assert stdout is None, command
        return subprocess.CompletedProcess(command, 0)

    # Mock записывает даже те вызовы, которые завершились исключением. Настройки
    # Docker и БД синтетические: настоящий сокет и .env.test не нужны.
    subprocess_run = Mock(spec=subprocess.run, side_effect=run_command)
    monkeypatch.setattr(temporary_postgres.subprocess, "run", subprocess_run)
    monkeypatch.setattr(temporary_postgres.shutil, "which", Mock(return_value=DOCKER_BIN))
    monkeypatch.setattr(temporary_postgres, "uuid4", Mock(return_value=FIRST_COMPOSE_ID))
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", LOCAL_UNIX_SOCKET)
    monkeypatch.setattr(
        run_tests,
        "load_test_settings",
        Mock(return_value=synthetic_settings.model_copy(update={"postgres_host": "127.0.0.1"})),
    )
    return subprocess_run


def _recorded_commands(process: Mock) -> list[Command]:
    # Берём первый позиционный аргумент каждого вызова. Для проверок env тесты
    # обращаются к полной записи вызова, где сохраняются и именованные аргументы.
    return [tuple(call.args[0]) for call in process.call_args_list]


def test_integration_runs_same_node_id_twice(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Проверяем, что суффикс [case] не потерялся: без него pytest мог бы запустить
    # все параметры теста вместо одного выбранного случая.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration", INTEGRATION_TEST_NODE_ID])
    expected = _expected_integration_pytest_command(INTEGRATION_TEST_NODE_ID)

    result = run_tests.main()

    assert result == 0
    assert [
        command for command in _recorded_commands(subprocess_run_mock) if "pytest" in command
    ] == [
        expected,
        expected,
    ]


@pytest.mark.parametrize(
    "failed_stage,expected_stages",
    [
        pytest.param("up", ["config", "up", "down"], id="up-fails"),
        pytest.param("migrate", ["config", "up", "port", "migrate", "down"], id="migration-fails"),
        pytest.param(
            "pytest", ["config", "up", "port", "migrate", "pytest", "down"], id="first-pytest-fails"
        ),
    ],
)
def test_failed_stage_stops_pipeline_and_cleans_up_without_retrying(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    command_outcomes: CommandOutcomes,
    failed_stage: str,
    expected_stages: list[str],
) -> None:
    # Для каждого сбоя таблица задаёт полную историю: лишняя попытка или команда
    # после ошибки сломает сравнение. Даже неудачный up требует попытки down.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    stages = {
        "config": _expected_compose_command("config", "--quiet"),
        "up": _expected_compose_command(
            "up", "-d", "--wait", "--wait-timeout", "150", "postgres_test"
        ),
        "port": _expected_compose_command("port", "postgres_test", "5432"),
        "migrate": _expected_test_db_migration_command(),
        "pytest": _expected_integration_pytest_command(INTEGRATION_DIR),
        "down": _expected_compose_command("down"),
    }
    failed_command = stages[failed_stage]
    command_outcomes[failed_command] = subprocess.CalledProcessError(2, failed_command)

    result = run_tests.main()

    assert result == 2
    assert _recorded_commands(subprocess_run_mock) == [stages[stage] for stage in expected_stages]


def test_each_run_finishes_its_own_compose_project_before_the_next(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch, command_outcomes: CommandOutcomes
) -> None:
    # Оба запуска получают один тестовый адрес, но разные имена проектов.
    # Проверяем чередование up/down, чтобы обнаружить уборку не того проекта.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    monkeypatch.setattr(
        temporary_postgres, "uuid4", Mock(side_effect=[FIRST_COMPOSE_ID, SECOND_COMPOSE_ID])
    )
    command_outcomes[
        _expected_compose_command("port", "postgres_test", "5432", project=SECOND_COMPOSE_PROJECT)
    ] = PUBLISHED_POSTGRES_ADDRESS

    first_result = run_tests.main()
    second_result = run_tests.main()

    assert (first_result, second_result) == (0, 0)
    lifecycle = [
        command
        for command in _recorded_commands(subprocess_run_mock)
        if "compose" in command and ("up" in command or "down" in command)
    ]
    assert lifecycle == [
        _expected_compose_command("up", "-d", "--wait", "--wait-timeout", "150", "postgres_test"),
        _expected_compose_command("down"),
        _expected_compose_command(
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "150",
            "postgres_test",
            project=SECOND_COMPOSE_PROJECT,
        ),
        _expected_compose_command("down", project=SECOND_COMPOSE_PROJECT),
    ]


def test_all_runs_unit_then_migrates_once_before_both_integration_runs(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Отсутствие аргументов проверяет режим по умолчанию. Полный список команд
    # исключает повторную миграцию или пересоздание контейнера между прогонами.
    monkeypatch.setattr(sys, "argv", ["run_tests"])
    integration = _expected_integration_pytest_command(INTEGRATION_DIR)

    result = run_tests.main()

    assert result == 0
    assert _recorded_commands(subprocess_run_mock) == [
        _expected_pytest_command("tests/unit"),
        _expected_compose_command("config", "--quiet"),
        _expected_compose_command("up", "-d", "--wait", "--wait-timeout", "150", "postgres_test"),
        _expected_compose_command("port", "postgres_test", "5432"),
        _expected_test_db_migration_command(),
        integration,
        integration,
        _expected_compose_command("down"),
    ]


def test_all_does_not_pass_external_pytest_filters_to_child_runs(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Родительский фильтр мог бы незаметно сузить набор. Проверяем окружение
    # всех трёх дочерних pytest, а не только отсутствие флага в списке аргументов.
    monkeypatch.setattr(sys, "argv", ["run_tests", "all"])
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k something_else")

    result = run_tests.main()

    assert result == 0
    pytest_calls = [call for call in subprocess_run_mock.call_args_list if "pytest" in call.args[0]]
    assert len(pytest_calls) == 3
    assert all("PYTEST_ADDOPTS" not in call.kwargs["env"] for call in pytest_calls)


@pytest.mark.parametrize(
    "error,expected_code",
    [
        pytest.param(OSError(), 1, id="cannot-start-unit-pytest"),
        pytest.param(KeyboardInterrupt(), 130, id="unit-run-interrupted"),
    ],
)
def test_unit_error_stops_before_docker(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    command_outcomes: CommandOutcomes,
    error: BaseException,
    expected_code: int,
) -> None:
    # При ошибке запуска или прерывании ещё на unit-этапе нужен его код выхода,
    # а история из одной команды подтверждает, что Compose не вызывался.
    monkeypatch.setattr(sys, "argv", ["run_tests", "all"])
    command_outcomes[_expected_pytest_command("tests/unit")] = error

    result = run_tests.main()

    assert result == expected_code
    assert _recorded_commands(subprocess_run_mock) == [_expected_pytest_command("tests/unit")]


def test_port_mismatch_cleans_up_before_migrations(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    command_outcomes: CommandOutcomes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Подменяем только адрес, опубликованный Docker. Проект уже запущен, поэтому
    # down обязателен, но ни миграции, ни pytest не должны получить неверный адрес.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    command_outcomes[_expected_compose_command("port", "postgres_test", "5432")] = "127.0.0.1:15433"

    result = run_tests.main()

    assert result == 1
    assert "published Docker port does not match" in capsys.readouterr().err
    assert _recorded_commands(subprocess_run_mock) == [
        _expected_compose_command("config", "--quiet"),
        _expected_compose_command("up", "-d", "--wait", "--wait-timeout", "150", "postgres_test"),
        _expected_compose_command("port", "postgres_test", "5432"),
        _expected_compose_command("down"),
    ]


@pytest.mark.parametrize(
    "pytest_failure,expected_code,expected_runs",
    [
        pytest.param(None, 1, 2, id="cleanup-only"),
        pytest.param(-signal.SIGTERM, 143, 1, id="preserves-sigterm"),
    ],
)
def test_cleanup_failure_reports_error_and_preserves_any_primary_exit_code(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    command_outcomes: CommandOutcomes,
    capsys: pytest.CaptureFixture[str],
    pytest_failure: int | None,
    expected_code: int,
    expected_runs: int,
) -> None:
    # Если прогоны успешны, сбой down делает весь запуск неуспешным. Если первый
    # pytest уже прерван, уборка не должна затереть его код 143 или вызвать повтор.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    cleanup = _expected_compose_command("down")
    integration = _expected_integration_pytest_command(INTEGRATION_DIR)
    command_outcomes[cleanup] = subprocess.CalledProcessError(2, cleanup)
    if pytest_failure is not None:
        command_outcomes[integration] = subprocess.CalledProcessError(pytest_failure, integration)

    result = run_tests.main()

    assert result == expected_code
    assert "Could not clean up" in capsys.readouterr().err
    commands = _recorded_commands(subprocess_run_mock)
    assert [command for command in commands if "pytest" in command] == [integration] * expected_runs
    assert commands[-1] == cleanup


@pytest.mark.parametrize(
    "selector,message",
    [
        pytest.param(
            f"{INTEGRATION_DIR}/missing.py", "Test path does not exist", id="missing-path"
        ),
        pytest.param(
            "tests/integration/../unit/test_example.py",
            "Select a path or node ID",
            id="outside-integration",
        ),
        pytest.param(f"{INTEGRATION_TEST_FILE}::", "Select a path or node ID", id="empty-node-id"),
    ],
)
def test_rejects_bad_integration_selector_before_any_command(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    selector: str,
    message: str,
) -> None:
    # Снаружи integration находится существующий файл: это отличает запрет
    # выхода из каталога от ошибки «файл не найден». Остальные случаи также
    # должны завершиться до первого внешнего вызова.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration", selector])

    with_error = run_tests.main()

    assert with_error == 1
    assert message in capsys.readouterr().err
    subprocess_run_mock.assert_not_called()


def test_all_rejects_selectors_before_any_command(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Сам node ID валиден в режиме integration. Здесь проверяем отказ именно
    # из-за режима all и код 2 от argparse, а не return 1 из main().
    monkeypatch.setattr(sys, "argv", ["run_tests", "all", INTEGRATION_TEST_NODE_ID])

    with pytest.raises(SystemExit) as error:
        run_tests.main()

    assert error.value.code == 2
    assert "The all mode does not accept test selectors" in capsys.readouterr().err
    subprocess_run_mock.assert_not_called()


DOCKER_CONTEXT_SHOW = (DOCKER_BIN, "context", "show")
DOCKER_CONTEXT_INSPECT = (
    DOCKER_BIN,
    "context",
    "inspect",
    "--format",
    "{{.Endpoints.docker.Host}}",
    "synthetic",
)


@pytest.mark.parametrize(
    "docker_env,expected_lookup",
    [
        pytest.param(
            {"DOCKER_CONTEXT": "synthetic", "DOCKER_HOST": REMOTE_HOST},
            [DOCKER_CONTEXT_INSPECT],
            id="explicit-context-overrides-host",
        ),
        pytest.param(
            {}, [DOCKER_CONTEXT_SHOW, DOCKER_CONTEXT_INSPECT], id="current-context-when-unset"
        ),
    ],
)
def test_docker_context_resolves_to_pinned_socket(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    command_outcomes: CommandOutcomes,
    docker_env: dict[str, str],
    expected_lookup: list[Command],
) -> None:
    # Явный контекст перекрывает даже заданный TCP-адрес. Без обеих переменных
    # сначала нужен context show. После выбора up и down используют один сокет.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    monkeypatch.delenv("DOCKER_HOST")
    for name, value in docker_env.items():
        monkeypatch.setenv(name, value)
    command_outcomes[DOCKER_CONTEXT_SHOW] = "synthetic"
    command_outcomes[DOCKER_CONTEXT_INSPECT] = LOCAL_UNIX_SOCKET

    result = run_tests.main()

    assert result == 0
    calls = subprocess_run_mock.call_args_list
    docker_calls = [tuple(call.args[0]) for call in calls if call.args[0][0] == DOCKER_BIN]
    assert docker_calls == [
        *expected_lookup,
        _expected_compose_command("config", "--quiet"),
        _expected_compose_command("up", "-d", "--wait", "--wait-timeout", "150", "postgres_test"),
        _expected_compose_command("port", "postgres_test", "5432"),
        _expected_compose_command("down"),
    ]
    # Точная история выше гарантирует, что команды Compose действительно были.
    for call in calls:
        if "compose" in call.args[0]:
            assert {"DOCKER_HOST", "DOCKER_CONTEXT"}.isdisjoint(call.kwargs["env"])


def test_missing_docker_is_reported_without_starting_a_process(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Сокет настроен фикстурой правильно: единственная причина отказа —
    # поиск Docker в PATH не вернул исполняемый файл.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    monkeypatch.setattr(temporary_postgres.shutil, "which", Mock(return_value=None))

    result = run_tests.main()

    assert result == 1
    assert "Docker was not found" in capsys.readouterr().err
    subprocess_run_mock.assert_not_called()


def test_remote_docker_host_is_rejected_without_starting_a_process(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # В отличие от предыдущего сценария, Docker найден. Раннер должен отказать
    # из-за TCP-адреса ещё до выполнения любой команды Docker.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    monkeypatch.setenv("DOCKER_HOST", REMOTE_HOST)

    result = run_tests.main()

    assert result == 1
    assert "Unix socket is required" in capsys.readouterr().err
    subprocess_run_mock.assert_not_called()


def test_invalid_settings_are_reported_without_starting_docker(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Берём настоящее исключение Pydantic для неверного порта, но подменяем
    # загрузчик: раннер должен обработать ошибку без чтения реального .env.test.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(synthetic_settings.model_dump() | {"postgres_port": "invalid"})
    loader = Mock(side_effect=error.value)
    monkeypatch.setattr(run_tests, "load_test_settings", loader)

    result = run_tests.main()

    assert result == 1
    assert "Could not load test settings" in capsys.readouterr().err
    loader.assert_called_once_with(run_tests.ENV_FILE)
    subprocess_run_mock.assert_not_called()


def test_nonlocal_database_host_is_rejected_without_starting_docker(
    subprocess_run_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
    synthetic_settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Настройки сами по себе валидны. Проверяем дополнительное ограничение
    # раннера: адрес подключения к PostgreSQL должен быть ровно 127.0.0.1.
    monkeypatch.setattr(sys, "argv", ["run_tests", "integration"])
    loader = Mock(
        return_value=synthetic_settings.model_copy(
            update={"postgres_host": "database.example.invalid"}
        )
    )
    monkeypatch.setattr(run_tests, "load_test_settings", loader)

    result = run_tests.main()

    assert result == 1
    assert "TEST_POSTGRES_HOST must be 127.0.0.1" in capsys.readouterr().err
    loader.assert_called_once_with(run_tests.ENV_FILE)
    subprocess_run_mock.assert_not_called()


def test_help_exits_successfully_without_starting_a_process(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # argparse завершает даже успешный --help через SystemExit. Код 0 и
    # отсутствие внешних команд отличают справку от запуска тестов.
    monkeypatch.setattr(sys, "argv", ["run_tests", "--help"])

    with pytest.raises(SystemExit) as error:
        run_tests.main()

    assert error.value.code == 0
    assert "integration" in capsys.readouterr().out
    subprocess_run_mock.assert_not_called()


def test_cli_registers_sigterm_handler_that_exits_with_143(
    subprocess_run_mock: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # runpy заставляет выполниться блок __main__, которого нет при обычном
    # импорте. --help останавливает main() после регистрации обработчика.
    monkeypatch.setattr(sys, "argv", ["run_tests", "--help"])
    registration = Mock(spec=signal.signal)
    monkeypatch.setattr(signal, "signal", registration)

    with pytest.raises(SystemExit):
        runpy.run_path(run_tests.__file__, run_name="__main__")

    registration.assert_called_once()
    signum, handler = registration.call_args.args
    assert signum == signal.SIGTERM
    # Вызываем обработчик напрямую, не отправляя сигнал процессу pytest.
    with pytest.raises(SystemExit) as signal_exit:
        handler(signum, None)
    assert signal_exit.value.code == 143
    subprocess_run_mock.assert_not_called()
