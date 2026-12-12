from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp


class NoStoreMiddleware(BaseHTTPMiddleware):
    """Запрещает кэширование ответов на выбранных маршрутах."""

    def __init__(
        self, app: ASGIApp, *, paths: frozenset[str], path_prefixes: frozenset[str] = frozenset()
    ) -> None:
        super().__init__(app)
        self._paths = paths
        self._path_prefixes = path_prefixes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        # Учитываем и URL, которые роутер перенаправляет из-за завершающего слеша.
        path = request.url.path.removesuffix("/")
        if path in self._paths or any(
            path == prefix or path.startswith(f"{prefix}/") for prefix in self._path_prefixes
        ):
            response.headers["Cache-Control"] = "no-store"
        return response
