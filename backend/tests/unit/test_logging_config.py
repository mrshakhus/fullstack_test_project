import json
import re
import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]
_LOGGING_PROBE = """
import logging
import sys
from unittest.mock import patch

from uvicorn import Config
from uvicorn.main import main


def probe(app, *, log_config, access_log, **_):
    logging.basicConfig()
    Config(app, log_config=log_config, access_log=access_log)

    news_logger = logging.getLogger("app.api.news.service")
    news_logger.debug("Default debug probe")
    news_logger.info("News info probe")
    news_logger.warning("News warning probe")
    logging.getLogger("app.api.profile.service").info("Profile info probe")
    logging.getLogger("uvicorn.error").error("Uvicorn error probe")
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "client-probe", "GET", "/probe?value=access-probe", "1.1", 200
    )


with patch("uvicorn.main.run", probe):
    main(args=sys.argv[1:], standalone_mode=False)
"""


def test_backend_logging_sends_module_messages_to_stderr_without_duplicates(tmp_path: Path) -> None:
    cmd = next(
        line.removeprefix("CMD ")
        for line in (_BACKEND / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("CMD ")
    )
    uvicorn_command: list[str] = json.loads(cmd)
    assert uvicorn_command[0] == "uvicorn"
    if "--log-config" in uvicorn_command:
        path_index = uvicorn_command.index("--log-config") + 1
        uvicorn_command[path_index] = str(_BACKEND / uvicorn_command[path_index])

    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _LOGGING_PROBE, *uvicorn_command[1:]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    lines = result.stderr.splitlines()
    expected_messages = [
        "INFO app.api.news.service: News info probe",
        "WARNING app.api.news.service: News warning probe",
        "INFO app.api.profile.service: Profile info probe",
        "ERROR uvicorn.error: Uvicorn error probe",
    ]
    assert len(lines) == len(expected_messages), result.stderr
    timestamp = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} "
    for line, message in zip(lines, expected_messages, strict=True):
        assert re.fullmatch(timestamp + re.escape(message), line)
    assert result.stdout == ""
    assert not (tmp_path / "logs.log").exists()
