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


# --------------------------------------------------------------------------- girdi doğrulama
USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,24}$")
USERNAME_RULE = "Kullanıcı adı 3–24 karakter olmalı ve yalnızca harf (a–z), rakam, alt çizgi (_) veya tire (-) içermelidir."
UNSAFE_TEXT = re.compile(r"[<>\"'`\\]|[\x00-\x1f\x7f]")
DISPLAY_NAME_RULE = "Görünen ad HTML/JS karakterleri (<, >, \", ', `, \\) veya kontrol karakterleri içeremez."


def is_valid_username(username: str | None) -> bool:
    return bool(username) and bool(USERNAME_PATTERN.fullmatch(username))


def is_safe_text(value: str | None) -> bool:
    return not value or not UNSAFE_TEXT.search(value)


# --------------------------------------------------------------------------- zayıf PIN engeli
WEAK_PIN_RULE = ("Bu PIN kolay tahmin edilebilir (ardışık, tekrar eden veya çok yaygın rakamlar). "
                 "Lütfen daha güçlü bir PIN seçin.")
_COMMON_PINS = {"1212", "1122", "1313", "2580", "0852", "1004", "2000", "2001", "6969", "1010", "1001",
                "112233", "121212", "123123", "696969", "159753", "147258", "102030"}


def is_weak_pin(pin: str) -> bool:
    """Tek rakam tekrarı (1111), ardışık (1234, 9876, 7890), kısa desen tekrarı (1212, 123123) veya yaygın PIN."""
    if pin in _COMMON_PINS:
        return True
    digits = [int(c) for c in pin]
    steps = {(b - a) % 10 for a, b in zip(digits, digits[1:])}
    if steps in ({0}, {1}, {9}):
        return True
    return any(len(pin) % size == 0 and pin == pin[:size] * (len(pin) // size) for size in (1, 2, 3) if size < len(pin))


# --------------------------------------------------------------------------- IP özeti (denetim kaydı)
def hash_ip(ip: str | None, key: str | None = None) -> str | None:
    """IP adresi açık saklanmaz; anahtarlı HMAC-SHA256 özeti (ilk 32 hane) tutulur."""
    if not ip:
        return None
    return hmac.new((key or settings.secret_key).encode(), f"ip:{ip}".encode(), hashlib.sha256).hexdigest()[:32]


# --------------------------------------------------------------------------- insan doğrulama sorusu (bot kalkanı)
CHALLENGE_TTL_SECONDS = 600


class ChallengeError(ValueError):
    pass


def _challenge_mac(nonce: str, exp: int, answer: int, key: str) -> str:
    return _sign(f"insan-dogrulama:{nonce}:{exp}:{answer}", key)


def create_challenge(key: str | None = None, now: float | None = None) -> dict[str, str | int]:
    """Durumsuz toplama/çıkarma sorusu. Belirteç cevabı açıkça içermez; yalnızca imzalı özetini taşır."""
    a, b = secrets.randbelow(9) + 1, secrets.randbelow(9) + 1
    if secrets.randbelow(2) and a != b:
        a, b = max(a, b), min(a, b)
        question, answer = f"{a} − {b} kaç eder?", a - b
    else:
        question, answer = f"{a} + {b} kaç eder?", a + b
    nonce = secrets.token_urlsafe(12)
    exp = int((now or time.time()) + CHALLENGE_TTL_SECONDS)
    token = f"{nonce}.{exp}.{_challenge_mac(nonce, exp, answer, key or settings.secret_key)}"
    return {"question": question, "token": token, "expires_in": CHALLENGE_TTL_SECONDS}


def verify_challenge(token: str | None, answer: str | int | None, key: str | None = None, now: float | None = None) -> str:
    """Doğruysa tek kullanımlık nonce'u döndürür; aksi hâlde Türkçe mesajlı ChallengeError yükseltir."""
    try:
        nonce, exp_text, mac = (token or "").split(".")
        exp = int(exp_text)
        value = int(str(answer).strip())
    except (ValueError, TypeError):
        raise ChallengeError("Doğrulama sorusunu yanıtlayın (yalnızca sayı girin).") from None
    if exp < (now or time.time()):
        raise ChallengeError("Doğrulama sorusunun süresi doldu. Lütfen yeni soruyu yanıtlayın.")
    if not hmac.compare_digest(mac, _challenge_mac(nonce, exp, value, key or settings.secret_key)):
        raise ChallengeError("Doğrulama sorusunun cevabı hatalı. Lütfen yeni soruyu yanıtlayın.")
    return nonce
