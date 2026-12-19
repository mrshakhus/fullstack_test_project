import logging

import pytest

from app.config.color_logging import ColorFormatter


@pytest.fixture(autouse=True)
def _without_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)


def _record(level: int, message: str = "probe %s") -> logging.LogRecord:
    return logging.LogRecord("app.test", level, __file__, 1, message, ("value",), None)


@pytest.mark.parametrize(
    ("level", "label", "color"),
    [
        pytest.param(logging.DEBUG, "DEBUG", "\x1b[36m", id="debug"),
        pytest.param(logging.INFO, "INFO", "\x1b[32m", id="info"),
        pytest.param(logging.WARNING, "WARNING", "\x1b[33m", id="warning"),
        pytest.param(logging.ERROR, "ERROR", "\x1b[31m", id="error"),
        pytest.param(logging.CRITICAL, "CRITICAL", "\x1b[1;31m", id="critical"),
    ],
)
def test_color_formatter_wraps_level_name_without_mutating_record(
    level: int, label: str, color: str
) -> None:
    """Имя уровня окрашивается, при этом исходная запись логгера остаётся без ANSI."""
    record = _record(level)
    formatter = ColorFormatter("%(levelname)s %(message)s")

    assert formatter.format(record) == f"{color}{label}\x1b[0m probe value"
    assert record.levelname == label


def test_color_formatter_leaves_unknown_level_uncolored() -> None:
    """Уровень без заданного цвета выводится как есть."""
    record = _record(25)

    assert ColorFormatter("%(levelname)s %(message)s").format(record) == "Level 25 probe value"


def test_color_formatter_honors_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """При установленной переменной NO_COLOR ANSI-коды не добавляются."""
    monkeypatch.setenv("NO_COLOR", "1")
    record = _record(logging.INFO)

    assert ColorFormatter("%(levelname)s %(message)s").format(record) == "INFO probe value"
