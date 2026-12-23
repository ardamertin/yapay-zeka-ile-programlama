import pytest
from sqlalchemy import create_engine, text

from backend.core import security
from backend.core.config import normalize_database_url
from backend.core.rate_limit import SlidingWindowLimiter
from backend.services.portfolio_db import INVALID_CREDENTIALS, PortfolioError, PortfolioService, engine_options

PW = "Yildiz7Kule"
PW2 = "Mavi3Deniz"


@pytest.fixture
def svc():
    return PortfolioService("sqlite://", lambda s: (100.0, "TRY"), lambda: 34.0)


def make_legacy(svc, username: str, pin: str | None = None) -> dict:
    """Faz 6 öncesi hesapları taklit eder: eski PIN özeti (credential_kind boş) veya hiç kimlik bilgisi olmayan hesap."""
    user = svc.create_user(username, password=PW)
    with svc.engine.begin() as conn:
        conn.execute(text("UPDATE users SET pin_hash = :h, credential_kind = NULL WHERE id = :id"),
                     {"h": security.hash_password(pin, iterations=240_000) if pin else None, "id": user["id"]})
    return user


# --------------------------------------------------------------------------- özet ve belirteç
def test_password_hash_roundtrip_and_default_iterations():
    stored = security.hash_password("Yildiz7Kule", iterations=1000)
    assert stored.startswith("pbkdf2_sha256$1000$") and "Yildiz7Kule" not in stored
    assert security.verify_password("Yildiz7Kule", stored) and not security.verify_password("yildiz7kule", stored)
    assert not security.verify_password("Yildiz7Kule", "bozuk-deger")
    from backend.core.config import settings
    assert settings.password_hash_iterations >= 600_000  # üretim varsayılanı (OWASP 2023)


def test_token_sign_decode_and_expiry():
    token = security.create_token(7, ttl_hours=1, key="k", now=1000)
    assert security.decode_token(token, key="k", now=2000) == 7
    assert security.verify_token(token, 7, key="k", now=2000) and not security.verify_token(token, 8, key="k", now=2000)
    assert security.decode_token(token, key="baska", now=2000) is None
    assert security.decode_token(token, key="k", now=1000 + 3601) is None
    assert security.decode_token("7.9999999999.sahte", key="k") is None and security.decode_token(None) is None


# --------------------------------------------------------------------------- şifre politikası
@pytest.mark.parametrize("password, expected", [
    ("Kisa1A", security.PASSWORD_RULE),             # 8 karakterden kısa
    ("tamamenkucuk1", security.PASSWORD_RULE),      # büyük harf yok
    ("TAMAMENBUYUK1", security.PASSWORD_RULE),      # küçük harf yok
    ("RakamYokBurada", security.PASSWORD_RULE),     # rakam yok
    ("Password123", security.PASSWORD_COMMON),
    ("12345678Aa", security.PASSWORD_COMMON),
    ("Passw0rd2024!", security.PASSWORD_COMMON),    # leetspeak + sonek
    ("Qwerty123", security.PASSWORD_COMMON),
    ("Galatasaray1905", security.PASSWORD_COMMON),
    ("Sifre2026", security.PASSWORD_COMMON),
    ("Aa123456", security.PASSWORD_COMMON),
    ("A1" + "b" * 127, security.PASSWORD_TOO_LONG),
    ("", security.PASSWORD_RULE),
])
def test_password_policy_rejects(password, expected):
    assert security.password_problem(password) == expected


@pytest.mark.parametrize("password", ["Yildiz7Kule", "Mavi3Deniz", "Kara8Kutu!", "ŞirinÇiçek42", "x9Y-tPq2#Lm"])
def test_password_policy_accepts_strong(password):
    assert security.password_problem(password) is None


def test_password_cannot_contain_username():
    assert security.password_problem("Arda2026Guclu", "arda") == security.PASSWORD_HAS_USERNAME


# --------------------------------------------------------------------------- servis: kayıt, giriş, kilit
def test_signup_requires_strong_password(svc):
    for password in (None, "", "kisa", "Password123", "12345678Aa"):
        with pytest.raises(PortfolioError) as exc:
            svc.create_user("zayif_sifre", password=password)
        assert exc.value.status_code == 422
    assert svc.list_users() == []
    user = svc.create_user("guclu", password=PW)
    assert user["has_password"] is True and user["password_upgrade_required"] is False


def test_login_uses_generic_error_for_unknown_user_and_wrong_password(svc):
    svc.create_user("korumali", password=PW)
    for username, password in (("korumali", "Yanlis9Sifre"), ("korumali", None), ("olmayan", PW)):
        with pytest.raises(PortfolioError) as exc:
            svc.authenticate(username, password)
        assert exc.value.status_code == 401 and exc.value.message == INVALID_CREDENTIALS
    assert svc.authenticate("KORUMALI", PW)["username"] == "korumali"


def test_lockout_after_failed_attempts(svc):
    svc.create_user("kilitli", password=PW)
    for _ in range(5):
        with pytest.raises(PortfolioError):
            svc.authenticate("kilitli", "Yanlis9Sifre")
    with pytest.raises(PortfolioError, match="Çok sayıda hatalı giriş") as exc:
        svc.authenticate("kilitli", PW)
    assert exc.value.status_code == 429


def test_legacy_pin_account_logs_in_and_must_upgrade(svc):
    uid = make_legacy(svc, "eski_pinli", pin="4826")["id"]
    assert svc.credential_status(uid) == "legacy" and svc.credential_status(999) is None
    user = svc.authenticate("eski_pinli", "4826")  # eski PIN hâlâ doğrulanır (geriye dönük uyumluluk)
    assert user["password_upgrade_required"] is True and user["has_password"] is False
    with pytest.raises(PortfolioError, match="Mevcut şifre"):
        svc.set_password(uid, PW2, current_password="0000")
    with pytest.raises(PortfolioError) as weak:
        svc.set_password(uid, "Password123", current_password="4826")
    assert weak.value.status_code == 422
    assert svc.set_password(uid, PW2, current_password="4826")["has_password"] is True
    assert svc.credential_status(uid) == "password"
    with pytest.raises(PortfolioError):
        svc.authenticate("eski_pinli", "4826")
    assert svc.authenticate("eski_pinli", PW2)["id"] == uid


def test_account_without_credentials_sets_password(svc):
    uid = make_legacy(svc, "kimliksiz")["id"]
    assert svc.authenticate("kimliksiz")["password_upgrade_required"] is True
    assert svc.set_password(uid, PW2)["has_password"] is True
    with pytest.raises(PortfolioError):
        svc.authenticate("kimliksiz")


def test_change_password_requires_current(svc):
    uid = svc.create_user("degistir", password=PW)["id"]
    with pytest.raises(PortfolioError, match="Mevcut şifre"):
        svc.set_password(uid, PW2)
    svc.set_password(uid, PW2, current_password=PW)
    assert svc.authenticate("degistir", PW2)["id"] == uid


def test_legacy_database_gets_new_columns(tmp_path):
    db = tmp_path / "eski.db"
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50) UNIQUE, display_name VARCHAR(100), "
                          "try_balance NUMERIC(20,2), usd_balance NUMERIC(20,2), created_at DATETIME)"))
        conn.execute(text("INSERT INTO users (username, display_name, try_balance, usd_balance) VALUES ('eski', 'Eski', 5, 5)"))
    engine.dispose()
    svc = PortfolioService(f"sqlite:///{db.as_posix()}", lambda s: (1.0, "TRY"), lambda: 34.0)
    assert svc.authenticate("eski")["password_upgrade_required"] is True
    svc.engine.dispose()


# --------------------------------------------------------------------------- reCAPTCHA (sahte Google yanıtı)
def test_recaptcha_disabled_without_secret(monkeypatch):
    import dataclasses
    monkeypatch.setattr(security, "settings", dataclasses.replace(security.settings, recaptcha_secret_key=None))
    monkeypatch.setattr(security, "_recaptcha_request", lambda *a: pytest.fail("Google çağrılmamalı"))
    assert security.verify_recaptcha(None) is None and not security.recaptcha_enabled()


def test_recaptcha_verification_paths(monkeypatch):
    import dataclasses
    monkeypatch.setattr(security, "settings", dataclasses.replace(
        security.settings, recaptcha_secret_key="gizli", recaptcha_allowed_hostnames=["finans-platform-pro.vercel.app"]))
    calls = []

    def fake(secret, token, ip):
        calls.append((secret, token, ip))
        if token == "ag-hatasi":
            raise TimeoutError
        return {"success": token.startswith("gecerli"), "hostname": "baska.site" if token == "gecerli-yabanci" else
                "finans-platform-pro.vercel.app"}

    monkeypatch.setattr(security, "_recaptcha_request", fake)
    assert security.verify_recaptcha(None) == security.RECAPTCHA_MISSING
    assert security.verify_recaptcha("gecerli", "1.2.3.4") is None
    assert security.verify_recaptcha("sahte") == security.RECAPTCHA_FAILED
    assert security.verify_recaptcha("gecerli-yabanci") == security.RECAPTCHA_FAILED
    assert security.verify_recaptcha("ag-hatasi") == security.RECAPTCHA_UNAVAILABLE  # güvenli tarafta kalır
    assert calls[0] == ("gizli", "gecerli", "1.2.3.4")


# --------------------------------------------------------------------------- altyapı
def test_database_url_normalization_and_pool_options():
    assert normalize_database_url("postgres://u:p@db.supabase.co:5432/postgres") == "postgresql+psycopg://u:p@db.supabase.co:5432/postgres"
    assert normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"
    pg = engine_options("postgresql+psycopg://u:p@h/db")
    assert pg["pool_pre_ping"] is True and pg["pool_size"] >= 1 and pg["connect_args"]["prepare_threshold"] is None
    assert "pool_size" not in engine_options("sqlite:///x.db")


def test_sliding_window_limiter():
    lim = SlidingWindowLimiter()
    results = [lim.hit("kayit", "1.1.1.1", 3, 60, now=100 + i) for i in range(4)]
    assert [r[0] for r in results] == [True, True, True, False]
    assert results[2][1] == 0 and results[3][2] == pytest.approx(57.0)
    assert lim.hit("kayit", "2.2.2.2", 3, 60, now=104)[0]          # başka IP
    assert lim.hit("giris", "1.1.1.1", 3, 60, now=104)[0]          # başka kova
    assert lim.hit("kayit", "1.1.1.1", 3, 60, now=160.5)[0]        # pencere kaydı
    lim.reset()
    assert lim.hit("kayit", "1.1.1.1", 3, 60, now=161)[1] == 2


def test_limiter_purges_stale_keys():
    lim = SlidingWindowLimiter(max_keys=10)
    for i in range(30):
        lim.hit("ai", f"10.0.0.{i}", 40, 60, now=float(i))
    assert len(lim._hits) <= 11
