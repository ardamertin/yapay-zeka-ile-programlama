"""Bağımlılıksız, bellek içi IP bazlı kayan pencere (sliding window) hız sınırlayıcı ve güvenlik başlıkları (ASGI)."""
from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

RATE_LIMIT_MESSAGE = "Çok fazla istek gönderdiniz. Lütfen bir süre bekleyip tekrar deneyin."

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


@dataclass(frozen=True)
class RateRule:
    bucket: str
    methods: frozenset[str]
    pattern: re.Pattern[str]
    limit: int
    window: float = 60.0

    def matches(self, method: str, path: str) -> bool:
        return method in self.methods and bool(self.pattern.match(path))


def rule(bucket: str, methods: str, pattern: str, limit: int, window: float = 60.0) -> RateRule:
    return RateRule(bucket, frozenset(methods.split(",")), re.compile(pattern), limit, window)


class SlidingWindowLimiter:
    """Her (kova, IP) çifti için son `window` saniyedeki istek zamanlarını tutar."""

    def __init__(self, max_keys: int = 50_000):
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._calls = 0

    def hit(self, bucket: str, client: str, limit: int, window: float, now: float | None = None) -> tuple[bool, int, float]:
        """İsteği kaydeder. (izin, kalan hak, yeniden deneme saniyesi) döndürür."""
        now = time.monotonic() if now is None else now
        key = (bucket, client)
        with self._lock:
            self._calls += 1
            if self._calls % 1000 == 0 or len(self._hits) > self._max_keys:
                self._purge(now)
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= window:
                hits.popleft()
            if len(hits) >= limit:
                return False, 0, max(0.0, window - (now - hits[0]))
            hits.append(now)
            return True, limit - len(hits), 0.0

    def _purge(self, now: float, horizon: float = 3600.0) -> None:
        stale = [k for k, d in self._hits.items() if not d or now - d[-1] >= horizon]
        for k in stale:
            del self._hits[k]
        if len(self._hits) > self._max_keys:  # aşırı yük altında en eski anahtarlar atılır
            for k in sorted(self._hits, key=lambda k: self._hits[k][-1])[: len(self._hits) - self._max_keys]:
                del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _client_ip(scope: Scope) -> str:
    client = scope.get("client")
    return client[0] if client else "bilinmiyor"


async def _send_json(send: Send, status: int, payload: dict[str, Any], headers: list[tuple[bytes, bytes]]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode()), *headers]})
    await send({"type": "http.response.body", "body": body})


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, rules: list[RateRule], limiter: SlidingWindowLimiter, enabled: bool = True):
        self.app = app
        self.rules = rules
        self.limiter = limiter
        self.enabled = enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.enabled:
            await self.app(scope, receive, send)
            return
        method, path = scope["method"], scope["path"]
        matched = next((r for r in self.rules if r.matches(method, path)), None)
        if matched is None:
            await self.app(scope, receive, send)
            return

        allowed, remaining, retry_after = self.limiter.hit(matched.bucket, _client_ip(scope), matched.limit, matched.window)
        limit_headers = [(b"x-ratelimit-limit", str(matched.limit).encode()), (b"x-ratelimit-remaining", str(remaining).encode())]
        if not allowed:
            await _send_json(send, 429, {"detail": RATE_LIMIT_MESSAGE},
                             [*limit_headers, (b"retry-after", str(max(1, math.ceil(retry_after))).encode())])
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *limit_headers]}
            await send(message)

        await self.app(scope, receive, send_with_headers)


SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"x-permitted-cross-domain-policies", b"none"),
]


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool = False):
        self.app = app
        self.headers = SECURITY_HEADERS + ([(b"strict-transport-security", b"max-age=31536000; includeSubDomains")] if hsts else [])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in self.headers if k not in existing]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
