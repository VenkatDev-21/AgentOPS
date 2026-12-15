"""Pure ASGI middleware that attaches a request id and emits access logs.

Implemented as raw ASGI (instead of ``BaseHTTPMiddleware``) so that context
variables propagate into endpoints and exception handlers keep working.
"""

from __future__ import annotations

import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.logging import get_logger, request_id_var

logger = get_logger("agentops.access")

# Paths that would otherwise flood the access log.
_QUIET_PATHS = {"/health", "/api/v1/health", "/favicon.ico"}

# Applied to every response. API responses are JSON or file downloads, so a
# denying CSP is safe there; the generated docs page needs its own policy and
# is left to the framework defaults.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


if settings.is_production:
    # Managed platforms terminate TLS at their edge and redirect HTTP to HTTPS,
    # so the API is only ever reached over HTTPS there. Sent in production only:
    # a development server speaks plain HTTP, where browsers ignore the header
    # anyway. No includeSubDomains/preload -- the host is not owned by this
    # deployment and neither is meaningful for an API origin.
    _SECURITY_HEADERS["Strict-Transport-Security"] = "max-age=31536000"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                elapsed_ms = (time.perf_counter() - started) * 1000
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Request-ID"] = request_id
                response_headers["X-Process-Time-Ms"] = f"{elapsed_ms:.1f}"
                for name, value in _SECURITY_HEADERS.items():
                    response_headers[name] = value
                if scope.get("path", "").startswith("/api/"):
                    response_headers["Content-Security-Policy"] = _API_CSP
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            path = scope.get("path", "")
            if path not in _QUIET_PATHS:
                logger.info(
                    "request",
                    extra={
                        "ctx": {
                            "method": scope.get("method"),
                            "path": path,
                            "status": status_code,
                            "duration_ms": round(duration_ms, 1),
                        }
                    },
                )
            request_id_var.reset(token)
