from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp


class NoStoreMiddleware(BaseHTTPMiddleware):
    """Запрещает кэширование ответов на выбранных маршрутах."""

    def __init__(self, app: ASGIApp, *, paths: frozenset[str]) -> None:
        super().__init__(app)
        self._paths = paths

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        # Учитываем и URL, которые роутер перенаправляет из-за завершающего слеша.
        if request.url.path.removesuffix("/") in self._paths:
            response.headers["Cache-Control"] = "no-store"
        return response
