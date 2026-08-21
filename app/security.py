from __future__ import annotations

import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import config


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        # Allow inline config bootstrapping + same-origin assets.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'",
        )
        if config.FORCE_HTTPS or config.IS_PUBLIC:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized Content-Length before reading the body."""

    async def dispatch(self, request: Request, call_next) -> Response:
        cl = request.headers.get("content-length")
        if cl is not None:
            try:
                length = int(cl)
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
            path = request.url.path
            limit = (
                config.MAX_UPLOAD_BYTES
                if path.startswith("/api/from-image")
                else config.MAX_JSON_BYTES
            )
            if path.startswith("/api/") and length > limit:
                return JSONResponse(
                    {"detail": f"Request too large (max {limit} bytes)"},
                    status_code=413,
                )
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window per-IP limiter for /api/* (in-memory; single-process)."""

    def __init__(self, app, per_minute: int):
        super().__init__(app)
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _client_ip(self, request: Request) -> str:
        # With uvicorn --proxy-headers, request.client is already the real client
        # when the connection comes from FORWARDED_ALLOW_IPS. Do not trust
        # X-Forwarded-For from arbitrary clients.
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request: Request, call_next) -> Response:
        if self.per_minute <= 0 or not request.url.path.startswith("/api/"):
            return await call_next(request)

        now = time.monotonic()
        ip = self._client_ip(request)
        window = self._hits[ip]
        cutoff = now - 60.0
        while window and window[0] < cutoff:
            window.popleft()
        if len(window) >= self.per_minute:
            return JSONResponse(
                {"detail": "Rate limit exceeded — try again in a minute"},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        window.append(now)
        return await call_next(request)


class AccessTokenMiddleware(BaseHTTPMiddleware):
    """Optional shared secret for /api/* when ACCESS_TOKEN is set."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if not config.ACCESS_TOKEN or not request.url.path.startswith("/api/"):
            return await call_next(request)

        auth = request.headers.get("authorization", "")
        header_token = request.headers.get("x-pixel-stitcher-token", "")
        bearer = ""
        if auth.lower().startswith("bearer "):
            bearer = auth[7:].strip()

        if bearer == config.ACCESS_TOKEN or header_token == config.ACCESS_TOKEN:
            return await call_next(request)

        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
