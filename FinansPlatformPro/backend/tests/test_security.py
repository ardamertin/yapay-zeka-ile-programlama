import pytest
from sqlalchemy import create_engine, text

from backend.core import security
from backend.core.rate_limit import SlidingWindowLimiter
from backend.core.config import normalize_database_url
from backend.services.portfolio_db import PortfolioError, PortfolioService, engine_options


@pytest.fixture
def svc():
    return PortfolioService("sqlite://", lambda s: (100.0, "TRY"), lambda: 34.0)


def make_legacy(svc, username: str) -> dict:
    """PIN zorunluluğundan önce açılmış (pin_hash boş) eski bir hesabı taklit eder."""
    user = svc.create_user(username, pin="7316")
    with svc.engine.begin() as conn:
        conn.execute(text("UPDATE users SET pin_hash = NULL WHERE id = :id"), {"id": user["id"]})
    return {**user, "has_pin": False}


def test_pin_hash_roundtrip():
    stored = security.hash_pin("4826", iterations=1000)
    assert stored.startswith("pbkdf2_sha256$1000$") and "4826" not in stored
    assert security.verify_pin("4826", stored) and not security.verify_pin("4827", stored)
    assert not security.verify_pin("4826", "bozuk-deger")
    assert security.is_valid_pin("1234") and security.is_valid_pin("123456")
    assert not any(security.is_valid_pin(p) for p in ("123", "1234567", "12a4", "", None))


def test_token_sign_and_expiry():
    token = security.create_token(7, ttl_hours=1, key="k", now=1000)
    assert security.verify_token(token, 7, key="k", now=2000)
    assert not security.verify_token(token, 8, key="k", now=2000)
    assert not security.verify_token(token, 7, key="baska", now=2000)
    assert not security.verify_token(token, 7, key="k", now=1000 + 3601)
    assert not security.verify_token("7.9999999999.sahte", 7, key="k") and not security.verify_token(None, 7)


def test_signup_pin_is_mandatory(svc):
    for pin in (None, "", "123", "1234567", "12a4"):
        with pytest.raises(PortfolioError, match="PIN") as exc:
            svc.create_user("zorunlu_pin", pin=pin)
        assert exc.value.status_code == 422
    assert svc.list_users() == []


def test_pin_login_and_legacy_accounts(svc):
    legacy = make_legacy(svc, "eski_hesap")
    assert svc.pin_status(legacy["id"]) is False and svc.pin_status(999) is None
    assert svc.authenticate("ESKI_HESAP")["has_pin"] is False  # giriş yapıp PIN belirleyebilmesi için

    secured = svc.create_user("korumali", pin="2468")
    assert secured["has_pin"] is True and svc.has_pin(secured["id"]) and not svc.has_pin(999)
    with pytest.raises(PortfolioError, match="PIN ile korunuyor"):
        svc.authenticate("korumali")
    with pytest.raises(PortfolioError, match="PIN hatalı"):
        svc.authenticate("korumali", "1111")
    assert svc.authenticate("korumali", "2468")["username"] == "korumali"
    with pytest.raises(PortfolioError, match="4–6 haneli"):
        svc.create_user("hatali_pin", pin="12")
    with pytest.raises(PortfolioError, match="bulunamadı"):
        svc.authenticate("olmayan")


def test_pin_lockout_after_failed_attempts(svc):
    svc.create_user("kilitli", pin="1357")
    for _ in range(5):
        with pytest.raises(PortfolioError):
            svc.authenticate("kilitli", "0000")
    with pytest.raises(PortfolioError, match="Çok sayıda hatalı PIN") as exc:
        svc.authenticate("kilitli", "1357")
    assert exc.value.status_code == 429


def test_set_pin_for_legacy_and_change(svc):
    uid = make_legacy(svc, "pinsiz")["id"]
    assert svc.set_pin(uid, "4831")["has_pin"] is True
    with pytest.raises(PortfolioError, match="Mevcut PIN hatalı"):
        svc.set_pin(uid, "5927", current_pin="0000")
    svc.set_pin(uid, "5927", current_pin="4831")
    assert svc.authenticate("pinsiz", "5927")["id"] == uid


def test_legacy_database_gets_pin_column(tmp_path):
    db = tmp_path / "eski.db"
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50) UNIQUE, display_name VARCHAR(100), "
                          "try_balance NUMERIC(20,2), usd_balance NUMERIC(20,2), created_at DATETIME)"))
        conn.execute(text("INSERT INTO users (username, display_name, try_balance, usd_balance) VALUES ('eski', 'Eski', 5, 5)"))
    engine.dispose()
    svc = PortfolioService(f"sqlite:///{db.as_posix()}", lambda s: (1.0, "TRY"), lambda: 34.0)
    assert svc.authenticate("eski")["has_pin"] is False
    svc.engine.dispose()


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
