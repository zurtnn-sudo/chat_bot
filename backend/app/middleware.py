"""Pure-ASGI access guard: request-size limit + per-IP rate limiting.

Implemented at the ASGI level (not Starlette BaseHTTPMiddleware) so it passes
streaming responses (SSE /chat/stream) through untouched and only short-circuits
with its own response when a request is rejected. In-memory + per-process — fine
for a single server; with a worker pool the limit is approximate per process.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque


class _RateLimiter:
    """In-memory sliding-window counter keyed by an arbitrary string (here per-IP)."""

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        """Record a hit and return True if `key` is under `limit` within the last
        `window` seconds; False (and no record) once the limit is reached."""
        now = time.monotonic()
        dq = self._hits[key]
        while dq and now - dq[0] > window:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True


class GuardMiddleware:
    """ASGI middleware enforcing request-body size caps and per-IP rate limits."""

    # Routes that accept binary audio uploads get the larger audio cap.
    _AUDIO_PATHS = frozenset({"/stt"})

    def __init__(self, app, *, max_bytes: int, gen_limit: int, auth_limit: int,
                 max_audio_bytes: int = 10 * 1024 * 1024):
        """Store the wrapped ASGI app and the size/rate limits (separate limits for
        generation vs. auth routes; a larger byte cap for audio uploads)."""
        self.app = app
        self.max_bytes = max_bytes
        self.max_audio_bytes = max_audio_bytes
        self.gen_limit = gen_limit
        self.auth_limit = auth_limit
        self.limiter = _RateLimiter()

    async def __call__(self, scope, receive, send):
        """ASGI entry: reject oversized or rate-limited HTTP requests, otherwise pass
        through to the wrapped app untouched (non-HTTP scopes pass straight through)."""
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        headers = dict(scope.get("headers") or [])

        # Request-size limit (by Content-Length). Audio upload routes (/stt) get a
        # larger cap than text routes.
        limit = self.max_audio_bytes if path in self._AUDIO_PATHS else self.max_bytes
        cl = headers.get(b"content-length")
        if cl is not None:
            try:
                if int(cl.decode()) > limit:
                    return await self._reject(send, 413, "request body too large")
            except (ValueError, AttributeError):
                pass

        # Per-IP rate limit. /health is exempt (the desktop app polls it rapidly);
        # OPTIONS is exempt (CORS preflight, no work done).
        client = scope.get("client")
        ip = client[0] if client else "unknown"
        if path != "/health" and scope.get("method") != "OPTIONS":
            if path.startswith("/auth/"):
                allowed = self.limiter.allow(f"auth:{ip}", self.auth_limit)
            else:
                allowed = self.limiter.allow(f"gen:{ip}", self.gen_limit)
            if not allowed:
                return await self._reject(send, 429, "too many requests")

        return await self.app(scope, receive, send)

    @staticmethod
    async def _reject(send, status: int, detail: str):
        """Send a minimal JSON error response and short-circuit the request."""
        body = json.dumps({"detail": detail}).encode()
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
