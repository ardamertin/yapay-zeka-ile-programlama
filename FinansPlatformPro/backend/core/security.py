"""PIN özetleme (PBKDF2-SHA256) ve HMAC imzalı oturum belirteçleri — harici bağımlılık gerektirmez."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time

from backend.core.config import settings

PIN_PATTERN = re.compile(r"^\d{4,6}$")
PBKDF2_ITERATIONS = 240_000


def is_valid_pin(pin: str | None) -> bool:
    return bool(pin) and bool(PIN_PATTERN.fullmatch(pin))


def hash_pin(pin: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _sign(payload: str, key: str) -> str:
    mac = hmac.new(key.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def create_token(user_id: int, ttl_hours: int | None = None, key: str | None = None, now: float | None = None) -> str:
    expires = int((now or time.time()) + 3600 * (ttl_hours or settings.token_ttl_hours))
    payload = f"{user_id}.{expires}"
    return f"{payload}.{_sign(payload, key or settings.secret_key)}"


def verify_token(token: str | None, user_id: int, key: str | None = None, now: float | None = None) -> bool:
    if not token:
        return False
    try:
        uid, expires, signature = token.split(".")
        payload = f"{uid}.{expires}"
        valid_sig = hmac.compare_digest(signature, _sign(payload, key or settings.secret_key))
        return valid_sig and int(uid) == user_id and int(expires) > (now or time.time())
    except ValueError:
        return False
