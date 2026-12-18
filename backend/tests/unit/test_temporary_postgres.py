import os
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import temporary_postgres


@pytest.mark.parametrize(
    ("endpoint", "invalid"),
    [("127.0.0.1:49153", False), ("0.0.0.0:49153", True)],
    ids=["assigned-port", "not-loopback"],
)
def test_dynamic_port_must_be_published_on_loopback(
    endpoint: str, invalid: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Без фиксированного порта принимаем назначенный Docker порт только на loopback."""
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "unix:///synthetic/docker.sock")
    monkeypatch.setattr(temporary_postgres.shutil, "which", Mock(return_value="/synthetic/docker"))
    run = Mock(side_effect=["", "", endpoint, ""])
    monkeypatch.setattr(temporary_postgres, "run_command", run)
    expected = (
        pytest.raises(temporary_postgres.TemporaryPostgresError, match="loopback port")
        if invalid
        else nullcontext()
    )

    with (
        expected,
        temporary_postgres.temporary_postgres(
            tmp_path,
            project_prefix="dynamic-test",
            env_file=Path(os.devnull),
            postgres_env={"TEST_POSTGRES_PORT": "0"},
        ) as port,
    ):
        assert port == 49153

    port_command = run.call_args_list[2]
    assert port_command.args[0][-3:] == ["port", "postgres_test", "5432"]
    assert port_command.kwargs["env"]["TEST_POSTGRES_PORT"] == "0"
