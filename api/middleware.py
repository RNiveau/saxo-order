from typing import Sequence

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from utils.logger import Logger

logger = Logger.get_logger("api_middleware")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class ForeignOriginMiddleware:
    """Refuse state-changing requests sent by another website.

    CORS only stops a page from reading the response: a "simple" cross-site
    POST is still executed. Browsers always attach an Origin to those
    requests, so a missing one means a non-browser client.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Sequence[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            origins = Headers(scope=scope).getlist("origin")
            if any(origin not in self.allowed_origins for origin in origins):
                logger.warning(
                    f"Refused {scope['method']} {scope['path']} "
                    f"from origin {origins!r}"
                )
                response = JSONResponse(
                    status_code=403, content={"detail": "Origin not allowed"}
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
