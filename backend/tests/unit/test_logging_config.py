import json
import os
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
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.info(
        '%s - "%s %s HTTP/%s" %d', "192.0.2.123:1234", "GET", "/api/news?q=query-probe", "1.1", 200
    )
    access_logger.info(
        '%s - "%s %s HTTP/%s" %d', "2001:db8:abcd:9876::1234:4321", "DELETE",
        "/api/habits/private-id-probe/completions/2026-03-01", "1.1", 204,
    )
    access_logger.info(
        '%s - "%s %s HTTP/%s" %d', "invalid-host-probe:1234", "CUSTOM-PROBE",
        "/unknown-path-probe", "1.1", 404,
    )
    access_logger.info("Unexpected access record with raw content")


with patch("uvicorn.main.run", probe):
    sys.path.insert(0, sys.argv[1])
    main(args=sys.argv[2:], standalone_mode=False)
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

    environment = os.environ.copy()
    environment.pop("NO_COLOR", None)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _LOGGING_PROBE, str(_BACKEND), *uvicorn_command[1:]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        env=environment,
    )

    assert result.returncode == 0, result.stderr
    raw_lines = result.stderr.splitlines()
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    lines = [ansi.sub("", line) for line in raw_lines]
    expected_messages = [
        "INFO app.api.news.service: News info probe",
        "WARNING app.api.news.service: News warning probe",
        "INFO app.api.profile.service: Profile info probe",
        "ERROR uvicorn.error: Uvicorn error probe",
        "INFO uvicorn.access: client_ip=192.0.2.0/24 method=GET path=/api/news status=200",
        "INFO uvicorn.access: client_ip=2001:db8:abcd::/48 "
        "method=DELETE path=<redacted> status=204",
        "INFO uvicorn.access: client_ip=- method=OTHER path=<redacted> status=404",
    ]
    assert len(raw_lines) == len(expected_messages), result.stderr
    timestamp = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} "
    for line, message in zip(lines, expected_messages, strict=True):
        assert re.fullmatch(timestamp + re.escape(message), line)
    assert "\x1b[32mINFO\x1b[0m app.api.news.service: News info probe" in result.stderr
    assert "\x1b[33mWARNING\x1b[0m app.api.news.service: News warning probe" in result.stderr
    assert "\x1b[31mERROR\x1b[0m uvicorn.error: Uvicorn error probe" in result.stderr
    assert result.stdout == ""
    assert not (tmp_path / "logs.log").exists()
