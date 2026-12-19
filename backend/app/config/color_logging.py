import logging
import os

_RESET = "\033[0m"
_LEVEL_COLORS = {
    "DEBUG": "\033[36m",
    "INFO": "\033[32m",
    "WARNING": "\033[33m",
    "ERROR": "\033[31m",
    "CRITICAL": "\033[1;31m",
}


class ColorFormatter(logging.Formatter):
    """Добавляет ANSI-цвет к имени уровня при консольном выводе логов."""

    def format(self, record: logging.LogRecord) -> str:
        """Форматирует копию записи, не изменяя исходный уровень и не ломая обработчики."""
        if "NO_COLOR" in os.environ:
            return super().format(record)
        color = _LEVEL_COLORS.get(record.levelname)
        if color is None:
            return super().format(record)
        colored = logging.makeLogRecord(record.__dict__)
        colored.levelname = f"{color}{record.levelname}{_RESET}"
        return super().format(colored)
