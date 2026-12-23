"""Kimlik güvenliği: şifre özeti (PBKDF2-SHA256), güçlü şifre politikası, HMAC imzalı oturum belirteçleri,
girdi doğrulama, IP özeti ve Google reCAPTCHA v2 doğrulaması."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from typing import Any

from backend.core.config import APP_NAME, settings

logger = logging.getLogger(__name__)

# Özetleme iterasyonu (OWASP 2023: PBKDF2-HMAC-SHA256 için ≥ 600.000). Doğrulama, saklanan özetteki sayıyı kullanır;
# böylece eski (daha düşük iterasyonlu) PIN özetleri de doğrulanabilir.
PASSWORD_ITERATIONS = settings.password_hash_iterations

# Aynı anda en fazla bu kadar PBKDF2 hesabı çalışır; fazlası sırada bekler. Paralel şifre denemeleri CPU'yu
# tüketip diğer istekleri durduramaz.
_HASH_SLOTS = threading.BoundedSemaphore(max(1, settings.password_hash_concurrency))


def _pbkdf2(password: str, salt: bytes, rounds: int) -> bytes:
    with _HASH_SLOTS:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)


# --------------------------------------------------------------------------- şifre özeti
def hash_password(password: str, iterations: int | None = None) -> str:
    rounds = iterations or PASSWORD_ITERATIONS
    salt = secrets.token_bytes(16)
    digest = _pbkdf2(password, salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = _pbkdf2(password, bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


# --------------------------------------------------------------------------- güçlü şifre politikası
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
PASSWORD_RULE = "Şifre en az 8 karakter olmalı; en az 1 büyük harf, 1 küçük harf ve 1 rakam içermelidir."
PASSWORD_TOO_LONG = "Şifre en fazla 128 karakter olabilir."
PASSWORD_COMMON = "Bu şifre çok yaygın ve kolay tahmin edilebilir. Lütfen daha özgün bir şifre seçin."
PASSWORD_HAS_USERNAME = "Şifre kullanıcı adınızı içeremez."

_COMMON_PASSWORDS = {
    "password1", "password12", "password123", "password1234", "passw0rd", "passw0rd1", "p@ssw0rd", "p@ssword1",
    "12345678aa", "123456789aa", "aa12345678", "aa123456", "abc12345", "abcd1234", "abcd12345", "qwerty123",
    "qwerty1234", "qwe12345", "asdf1234", "zxcv1234", "1q2w3e4r", "1q2w3e4r5t", "q1w2e3r4", "welcome1",
    "welcome123", "admin123", "admin1234", "letmein1", "iloveyou1", "changeme1", "sifre123", "parola123",
}
_COMMON_BASE_WORDS = {
    "password", "pass", "passwd", "parola", "sifre", "şifre", "qwerty", "qwertyuiop", "qwertz", "asdf", "asdfgh",
    "zxcvbn", "admin", "administrator", "welcome", "letmein", "iloveyou", "changeme", "abc", "abcd", "abcdef",
    "test", "deneme", "user", "kullanici", "login", "giris", "master", "dragon", "monkey", "football", "sunshine",
    "princess", "galatasaray", "fenerbahce", "fenerbahçe", "besiktas", "beşiktaş", "trabzonspor", "ataturk",
    "atatürk", "istanbul", "ankara", "izmir", "turkiye", "türkiye", "merhaba", "sevgilim", "askim", "aşkım",
    "borsa", "finans", APP_NAME.lower(),
}
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})


def _is_digit_sequence(digits: str) -> bool:
    steps = {(int(b) - int(a)) % 10 for a, b in zip(digits, digits[1:])}
    return len(digits) >= 4 and steps in ({0}, {1}, {9})


def is_common_password(password: str) -> bool:
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS:
        return True
    # Baştaki/sondaki rakam ve sembolleri at, leetspeak'i çöz: "Passw0rd123!" → "password"
    core = re.sub(r"^[\d\W_]+|[\d\W_]+$", "", lowered).translate(_LEET)
    if re.sub(r"[^a-zçğıöşü]", "", core) in _COMMON_BASE_WORDS:
        return True
    # "12345678Aa" türü: harfler önemsiz (≤ 2 farklı), rakamlar ardışık/tekrar
    letters = re.sub(r"[^a-zçğıöşü]", "", lowered)
    return len(set(letters)) <= 2 and _is_digit_sequence(re.sub(r"\D", "", password))


def password_problem(password: str | None, username: str | None = None) -> str | None:
    """Şifre politikaya uymuyorsa Türkçe açıklamayı, uyuyorsa None döndürür."""
    if not password:
        return PASSWORD_RULE
    if len(password) > PASSWORD_MAX_LENGTH:
        return PASSWORD_TOO_LONG
    if (len(password) < PASSWORD_MIN_LENGTH or not any(c.isupper() for c in password)
            or not any(c.islower() for c in password) or not any(c.isdigit() for c in password)):
        return PASSWORD_RULE
    if username and len(username) >= 3 and username.lower() in password.lower():
        return PASSWORD_HAS_USERNAME
    if is_common_password(password):
        return PASSWORD_COMMON
    return None


# --------------------------------------------------------------------------- oturum belirteci
def _sign(payload: str, key: str) -> str:
    mac = hmac.new(key.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def create_token(user_id: int, ttl_hours: int | None = None, key: str | None = None, now: float | None = None,
                 version: int = 0) -> str:
    """Biçim: `kullanıcı.sürüm.bitiş.imza`. Sürüm, kullanıcının şifre değişince artan belirteç sürümüdür."""
    expires = int((now or time.time()) + 3600 * (ttl_hours or settings.token_ttl_hours))
    payload = f"{user_id}.{version}.{expires}"
    return f"{payload}.{_sign(payload, key or settings.secret_key)}"


def decode_token_claims(token: str | None, key: str | None = None, now: float | None = None) -> tuple[int, int] | None:
    """İmzası ve süresi geçerliyse (kullanıcı kimliği, belirteç sürümü) döndürür. Sürüm alanı olmayan eski biçim
    (`kullanıcı.bitiş.imza`) sürüm 0 sayılır; böylece yayına alındığında açık oturumlar kapanmaz."""
    if not token:
        return None
    try:
        parts = token.split(".")
        if len(parts) == 4:
            uid, version, expires, signature = parts
            payload = f"{uid}.{version}.{expires}"
        elif len(parts) == 3:
            uid, expires, signature = parts
            version, payload = "0", f"{uid}.{expires}"
        else:
            return None
        if not hmac.compare_digest(signature, _sign(payload, key or settings.secret_key)):
            return None
        return (int(uid), int(version)) if int(expires) > (now or time.time()) else None
    except ValueError:
        return None


def decode_token(token: str | None, key: str | None = None, now: float | None = None) -> int | None:
    """Yalnızca imza ve süre denetimi. Şifre değişikliğiyle geçersizleşen belirteçleri ayıklamak için
    sürüm de karşılaştırılmalıdır (bkz. main.token_owner)."""
    claims = decode_token_claims(token, key, now)
    return claims[0] if claims else None


def verify_token(token: str | None, user_id: int, key: str | None = None, now: float | None = None) -> bool:
    return decode_token(token, key, now) == user_id


# --------------------------------------------------------------------------- girdi doğrulama
USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,24}$")
USERNAME_RULE = "Kullanıcı adı 3–24 karakter olmalı ve yalnızca harf (a–z), rakam, alt çizgi (_) veya tire (-) içermelidir."
UNSAFE_TEXT = re.compile(r"[<>\"'`\\]|[\x00-\x1f\x7f]")
DISPLAY_NAME_RULE = "Görünen ad HTML/JS karakterleri (<, >, \", ', `, \\) veya kontrol karakterleri içeremez."
DISPLAY_NAME_MAX_LENGTH = 100
DISPLAY_NAME_LENGTH_RULE = f"Görünen ad 1–{DISPLAY_NAME_MAX_LENGTH} karakter olmalıdır."


def is_valid_username(username: str | None) -> bool:
    return bool(username) and bool(USERNAME_PATTERN.fullmatch(username))


def is_safe_text(value: str | None) -> bool:
    return not value or not UNSAFE_TEXT.search(value)


# --------------------------------------------------------------------------- IP özeti (denetim kaydı)
def hash_ip(ip: str | None, key: str | None = None) -> str | None:
    """IP adresi açık saklanmaz; anahtarlı HMAC-SHA256 özeti (ilk 32 hane) tutulur."""
    if not ip:
        return None
    return hmac.new((key or settings.secret_key).encode(), f"ip:{ip}".encode(), hashlib.sha256).hexdigest()[:32]


# --------------------------------------------------------------------------- Google reCAPTCHA v2
RECAPTCHA_VERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"
RECAPTCHA_MISSING = "Lütfen “Ben robot değilim” doğrulamasını tamamlayın."
RECAPTCHA_FAILED = "Robot doğrulaması başarısız oldu veya süresi doldu. Lütfen doğrulamayı yeniden yapın."
RECAPTCHA_UNAVAILABLE = "Robot doğrulama hizmetine şu anda ulaşılamıyor. Lütfen biraz sonra tekrar deneyin."


def recaptcha_enabled() -> bool:
    return bool(settings.recaptcha_secret_key)


def _recaptcha_request(secret: str, token: str, ip: str | None) -> dict[str, Any]:
    """reCAPTCHA için tek dış çağrı noktası (testlerde monkeypatch edilir)."""
    import httpx

    data = {"secret": secret, "response": token, **({"remoteip": ip} if ip else {})}
    resp = httpx.post(RECAPTCHA_VERIFY_URL, data=data, timeout=5.0)
    resp.raise_for_status()
    return resp.json()


def verify_recaptcha(token: str | None, ip: str | None = None) -> str | None:
    """Doğrulama kapalıysa veya başarılıysa None; aksi hâlde kullanıcıya gösterilecek Türkçe hata mesajı.
    Google'a ulaşılamazsa güvenli tarafta kalınır (istek reddedilir)."""
    if not recaptcha_enabled():
        return None
    if not token:
        return RECAPTCHA_MISSING
    try:
        result = _recaptcha_request(settings.recaptcha_secret_key or "", token, ip)
    except Exception as exc:
        logger.warning("reCAPTCHA doğrulama isteği başarısız: %s", exc)
        return RECAPTCHA_UNAVAILABLE
    if not result.get("success"):
        return RECAPTCHA_FAILED
    allowed = settings.recaptcha_allowed_hostnames
    if allowed and result.get("hostname") not in allowed:
        return RECAPTCHA_FAILED
    return None
