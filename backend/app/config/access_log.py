import logging
from copy import copy
from ipaddress import IPv4Network, IPv6Network, ip_address

_HTTP_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
)


class SafeAccessLogFilter(logging.Filter):
    """Заменяет сырую запись Uvicorn перед выводом на обработчике access log."""

    def __init__(self, *, paths: list[str]) -> None:
        super().__init__()
        self._paths = frozenset(paths)

    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return False
        client, method, target, _http_version, status = args
        if (
            not isinstance(client, str)
            or not isinstance(method, str)
            or not isinstance(target, str)
            or not isinstance(status, int)
            or not 100 <= status <= 599
        ):
            return False

        path = target.partition("?")[0]
        sanitized = copy(record)
        sanitized.msg = "client_ip=%s method=%s path=%s status=%d"
        sanitized.args = (
            _masked_ip(client),
            method if method in _HTTP_METHODS else "OTHER",
            path if path in self._paths else "<redacted>",
            status,
        )
        sanitized.exc_info = None
        sanitized.exc_text = None
        sanitized.stack_info = None
        return sanitized


def _masked_ip(client: str) -> str:
    host, _, port = client.rpartition(":")
    if not port.isascii() or not port.isdecimal():
        return "-"
    try:
        address = ip_address(host)
    except ValueError:
        return "-"
    if address.version == 4:
        return str(IPv4Network((int(address), 24), strict=False))
    return str(IPv6Network((int(address), 48), strict=False))
