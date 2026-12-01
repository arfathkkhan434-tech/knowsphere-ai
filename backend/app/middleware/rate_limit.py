"""Fixed-window rate limiting.

The in-memory backend is per-process (fine for one API instance). For multiple
replicas, implement `RateLimitBackend` on Redis (INCR + EXPIRE) and pass it in.
"""
from __future__ import annotations

import hashlib
import threading
import time
from typing import Protocol

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

AUTH_PATHS = ("/auth/login", "/auth/register", "/auth/password-reset", "/invitations/accept")


class RateLimitBackend(Protocol):
    def hit(self, key: str, window_seconds: int) -> int: ...


class InMemoryRateLimitBackend:
    def __init__(self) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, window_seconds: int) -> int:
        window = int(time.time() // window_seconds)
        with self._lock:
            start, count = self._counts.get(key, (window, 0))
            count = count + 1 if start == window else 1
            self._counts[key] = (window, count)
            if len(self._counts) > 50_000:  # crude memory bound
                self._counts = {k: v for k, v in self._counts.items() if v[0] == window}
            return count


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, per_minute: int, auth_per_minute: int, enabled: bool = True,
                 backend: RateLimitBackend | None = None):
        super().__init__(app)
        self.per_minute = per_minute
        self.auth_per_minute = auth_per_minute
        self.enabled = enabled
        self.backend = backend or InMemoryRateLimitBackend()

    async def dispatch(self, request: Request, call_next):
        if not self.enabled or not request.url.path.startswith("/api/"):
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        if any(p in request.url.path for p in AUTH_PATHS):
            key, limit = f"auth:{ip}", self.auth_per_minute
        else:
            auth = request.headers.get("authorization", "")
            ident = hashlib.sha256(auth.encode()).hexdigest()[:16] if auth else ip
            key, limit = f"api:{ident}", self.per_minute
        if self.backend.hit(key, 60) > limit:
            return JSONResponse(
                {"error": {"code": "rate_limited", "message": "Too many requests. Please slow down.",
                           "details": {}}},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        return await call_next(request)
