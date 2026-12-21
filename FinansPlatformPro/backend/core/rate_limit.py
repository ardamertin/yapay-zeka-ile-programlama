"""Bağımlılıksız ASGI güvenlik katmanı: IP bazlı hız sınırı, üyelik duvarı, istek gövdesi boyut sınırı, güvenlik başlıkları."""
from __future__ import annotations

import ipaddress
import json
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import anyio

RATE_LIMIT_MESSAGE = "Çok fazla istek gönderdiniz. Lütfen bir süre bekleyip tekrar deneyin."
PAYLOAD_TOO_LARGE_MESSAGE = "İstek gövdesi çok büyük. En fazla {limit} KB veri gönderilebilir."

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
        self._reported: dict[tuple[str, str], float] = {}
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

    def should_report(self, bucket: str, client: str, window: float, now: float | None = None) -> bool:
        """Aşım bildirimi pencere başına (kova, IP) için bir kez — sel saldırısı denetim kaydını şişirmez."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if now - self._reported.get((bucket, client), -1e18) < window:
                return False
            self._reported[(bucket, client)] = now
            if len(self._reported) > self._max_keys:
                self._reported = {k: t for k, t in self._reported.items() if now - t < 3600}
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._reported.clear()


def _client_ip(scope: Scope) -> str:
    client = scope.get("client")
    return client[0] if client else "bilinmiyor"


# --------------------------------------------------------------------------- gerçek istemci IP'si
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _parse_forwarded_ip(entry: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """`1.2.3.4`, `1.2.3.4:5678`, `2001:db8::1` veya `[2001:db8::1]:443` → IP; geçersizse None."""
    entry = entry.strip().strip('"')
    if entry.startswith("["):
        entry = entry[1:entry.find("]")] if "]" in entry else entry
    elif entry.count(":") == 1:
        entry = entry.split(":", 1)[0]
    try:
        return ipaddress.ip_address(entry)
    except ValueError:
        return None


def _is_internal(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Platformun iç ağ atlamaları (özel, döngü, yerel bağlantı, CGNAT) gerçek istemci olamaz."""
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in _CGNAT


def resolve_client_ip(peer: str | None, forwarded_for: list[str], trusted_hops: int) -> str | None:
    """Vekil sunucuların arkasında gerçek istemci IP'si.

    Her vekil, bağlandığı adresi X-Forwarded-For'un SAĞINA ekler; soldaki değerleri istemci istediği gibi yazabilir.
    Bu yüzden liste sağdan okunur, iç ağ atlamaları atlanır ve `trusted_hops`'uncu genel IP istemci sayılır.
    Geçersiz bir değere rastlanırsa (vekilin yazdığı bölüm bozuk) güvenli tarafta kalınır ve bağlantı adresi döner.
    `trusted_hops` 0 ise başlık tamamen yok sayılır."""
    if trusted_hops <= 0 or not forwarded_for:
        return peer
    entries = [e for header in forwarded_for for e in header.split(",") if e.strip()]
    if not entries:
        return peer
    public_seen: list[str] = []
    rightmost: str | None = None
    for entry in reversed(entries):
        ip = _parse_forwarded_ip(entry)
        if ip is None:
            break
        rightmost = rightmost or str(ip)
        if _is_internal(ip):
            continue
        public_seen.append(str(ip))
        if len(public_seen) == trusted_hops:
            return public_seen[-1]
    if public_seen:  # beklenenden az genel atlama: istemciye en yakın olanı al
        return public_seen[-1]
    return rightmost or peer


class ClientIPMiddleware:
    """En dış katman: `scope["client"]` değerini gerçek istemci IP'siyle değiştirir; hız sınırı, denetim kaydı ve
    `request.client` bu değeri kullanır. uvicorn `--forwarded-allow-ips "*"` ile en soldaki (istemcinin yazdığı) değeri
    seçtiği için onun sonucuna güvenilmez; X-Forwarded-For burada sağdan yeniden çözülür."""

    def __init__(self, app: ASGIApp, trusted_hops: int = 1):
        self.app = app
        self.trusted_hops = trusted_hops

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and self.trusted_hops > 0:
            forwarded = [v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"x-forwarded-for"]
            if forwarded:
                peer = scope.get("client")
                ip = resolve_client_ip(peer[0] if peer else None, forwarded, self.trusted_hops)
                if ip:
                    scope = {**scope, "client": (ip, peer[1] if peer else 0)}
        await self.app(scope, receive, send)


async def _send_json(send: Send, status: int, payload: dict[str, Any], headers: list[tuple[bytes, bytes]]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode()), *headers]})
    await send({"type": "http.response.body", "body": body})


RejectHook = Callable[[str, str, str], None]  # (kova, istemci IP, yol)


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, rules: list[RateRule], limiter: SlidingWindowLimiter, enabled: bool = True,
                 on_reject: RejectHook | None = None):
        self.app = app
        self.rules = rules
        self.limiter = limiter
        self.enabled = enabled
        self.on_reject = on_reject

    async def _report(self, rule_: RateRule, ip: str, path: str) -> None:
        if self.on_reject is None or not self.limiter.should_report(rule_.bucket, ip, rule_.window):
            return
        try:
            await anyio.to_thread.run_sync(self.on_reject, rule_.bucket, ip, path)
        except Exception:  # pragma: no cover - kayıt hatası isteği etkilemez
            pass

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.enabled:
            await self.app(scope, receive, send)
            return
        method, path = scope["method"], scope["path"]
        matched = next((r for r in self.rules if r.matches(method, path)), None)
        if matched is None:
            await self.app(scope, receive, send)
            return

        ip = _client_ip(scope)
        allowed, remaining, retry_after = self.limiter.hit(matched.bucket, ip, matched.limit, matched.window)
        limit_headers = [(b"x-ratelimit-limit", str(matched.limit).encode()), (b"x-ratelimit-remaining", str(remaining).encode())]
        if not allowed:
            await self._report(matched, ip, path)
            await _send_json(send, 429, {"detail": RATE_LIMIT_MESSAGE},
                             [*limit_headers, (b"retry-after", str(max(1, math.ceil(retry_after))).encode())])
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *limit_headers]}
            await send(message)

        await self.app(scope, receive, send_with_headers)


AUTH_REQUIRED_MESSAGE = "Bu içeriğe erişmek için giriş yapmanız gerekiyor."


class AuthGateMiddleware:
    """Tam üyelik duvarı: `prefix` altındaki her istek geçerli bir `Authorization: Bearer <token>` taşımalıdır.
    `public` listesindeki (yöntem, yol deseni) çiftleri ile CORS ön kontrolü (OPTIONS) muaftır."""

    def __init__(self, app: ASGIApp, verify: Callable[[str | None], bool], public: list[tuple[str, str]],
                 prefix: str = "/api/v1/"):
        self.app = app
        self.verify = verify
        self.prefix = prefix
        self.public = [(m, re.compile(p)) for m, p in public]

    def _is_public(self, method: str, path: str) -> bool:
        return any(method == m and pattern.match(path) for m, pattern in self.public)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or not scope["path"].startswith(self.prefix)                 or self._is_public(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return
        token = None
        for name, value in scope.get("headers", []):
            if name == b"authorization":
                raw = value.decode("latin-1")
                if raw[:7].lower() == "bearer ":
                    token = raw[7:].strip()
                break
        # verify veritabanına gidebilir (belirteç sürümü): olay döngüsü bloklanmasın diye iş parçacığında çalışır
        if not token or not await anyio.to_thread.run_sync(self.verify, token):
            await _send_json(send, 401, {"detail": AUTH_REQUIRED_MESSAGE}, [(b"www-authenticate", b"Bearer")])
            return
        await self.app(scope, receive, send)


class BodySizeLimitMiddleware:
    """Belirlenen sınırı aşan istek gövdelerini uygulamaya ulaşmadan 413 ile reddeder.
    Content-Length başlığı yoksa (chunked) gövde okunurken sayılır."""

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes
        self.message = PAYLOAD_TOO_LARGE_MESSAGE.format(limit=max_bytes // 1024)

    async def _reject(self, send: Send) -> None:
        await _send_json(send, 413, {"detail": self.message}, [(b"connection", b"close")])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        await self._reject(send)
                        return
                except ValueError:
                    await _send_json(send, 400, {"detail": "Geçersiz Content-Length başlığı."}, [])
                    return

        messages: list[dict[str, Any]] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                messages.append(message)
                break
            total += len(message.get("body", b""))
            if total > self.max_bytes:
                await self._reject(send)
                return
            messages.append(message)
            if not message.get("more_body", False):
                break

        async def replay() -> dict[str, Any]:
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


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
