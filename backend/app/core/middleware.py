import time
from urllib.parse import urlencode

from fastapi import Request
from starlette.datastructures import QueryParams
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.logger import logger


class HttpMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start_time = time.time()
        client_host = request.client.host if request.client is not None else "unknown"
        logger.info(f"Start request: {request.method} {request.url} - {client_host}")

        updated_query_params = QueryParams(
            {key: value for key, value in request.query_params.items() if value != "null"}
        )

        # using urlencode for Cyrillic
        query_string = urlencode(updated_query_params, doseq=True)

        # note that request.query_params can't be changed
        # only request.scope["query_string"]
        request.scope["query_string"] = query_string.encode("utf-8")

        response = await call_next(request)
        duration = time.time() - start_time
        logger.info(
            f"Completed request: {request.method} {request.url} - Status: "
            f"{response.status_code} - Duration: {duration:.2f} seconds"
        )
        return response
