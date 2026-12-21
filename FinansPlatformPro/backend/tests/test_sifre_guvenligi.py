"""Şifre değiştirme güvenliği: belirteç sürümü (eski oturumlar geçersiz), hız sınırı ve özetleme maliyeti."""
import threading
import time

import pytest

from backend.core import security
from backend.services import portfolio_db
from backend.tests.test_api import NO_AUTH, PW, TOO_MANY, client, signup  # noqa: F401 (fikstür)

NEW_PW = "Mavi3Deniz"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def change_password(client, uid, headers, password=NEW_PW, current=PW):
    return client.post(f"/api/v1/users/{uid}/password", json={"password": password, "current_password": current},
                       headers=headers)


def test_password_change_revokes_old_tokens_and_new_token_works(client):
    uid, old = signup(client, "oturum_sahibi")
    other_device = bearer(client.post("/api/v1/auth/login", json={"username": "oturum_sahibi", "password": PW},
                                      headers=NO_AUTH).json()["token"])
    r = change_password(client, uid, old)
    assert r.status_code == 200 and "Diğer cihazlardaki oturumlar kapatıldı" in r.json()["message"]
    new = bearer(r.json()["token"])

    for headers in (old, other_device):
        assert client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).status_code == 401
        gated = client.get("/api/v1/market/catalog", headers=headers)
        assert gated.status_code == 401 and gated.json()["detail"] == "Bu içeriğe erişmek için giriş yapmanız gerekiyor."
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=new).status_code == 200
    assert client.get("/api/v1/market/catalog", headers=new).status_code == 200

    # Yeni şifreyle giriş yapılır ve verilen belirteç güncel sürümü taşır; eski şifre artık çalışmaz.
    login = client.post("/api/v1/auth/login", json={"username": "oturum_sahibi", "password": NEW_PW}, headers=NO_AUTH)
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=bearer(login.json()["token"])).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "oturum_sahibi", "password": PW},
                       headers=NO_AUTH).status_code == 401


def test_failed_password_change_keeps_sessions(client):
    uid, headers = signup(client, "yanlis_deneme")
    r = change_password(client, uid, headers, current="Yanlis9Sifre")
    assert r.status_code == 401 and r.json()["detail"] == "Mevcut şifre (veya eski PIN) hatalı."
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).status_code == 200


def test_legacy_token_format_counts_as_version_zero(client):
    """Yayına alındığında açık oturumlar kapanmaz: sürümsüz eski biçim sürüm 0 sayılır, şifre değişince reddedilir."""
    uid, headers = signup(client, "eski_bicim")
    payload = f"{uid}.{int(time.time()) + 3600}"
    legacy = bearer(f"{payload}.{security._sign(payload, security.settings.secret_key)}")
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=legacy).status_code == 200
    assert change_password(client, uid, headers).status_code == 200
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=legacy).status_code == 401


def test_password_endpoint_rate_limit_is_strict_and_turkish(client):
    uid, headers = signup(client, "sifre_seli")
    codes = [change_password(client, uid, headers, password="zayif").status_code for _ in range(5)]
    assert codes == [422] * 5
    r = change_password(client, uid, headers)
    assert r.status_code == 429 and r.json()["detail"] == TOO_MANY
    assert int(r.headers["retry-after"]) >= 1
    # Ayrı kova: işlem kotası etkilenmez
    assert client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Yeni Ad"}, headers=headers).status_code == 200


# --------------------------------------------------------------------------- servis: özetleme maliyeti
def make_service():
    return portfolio_db.PortfolioService("sqlite://", lambda s: (100.0, "TRY"), lambda: 34.0)


def test_wrong_current_password_does_not_compute_new_hash(monkeypatch):
    svc = make_service()
    uid = svc.create_user("maliyet", password=PW)["id"]
    monkeypatch.setattr(portfolio_db, "hash_password", lambda *a, **k: pytest.fail("yeni özet hesaplanmamalı"))
    with pytest.raises(portfolio_db.PortfolioError) as exc:
        svc.set_password(uid, NEW_PW, "Yanlis9Sifre")
    assert exc.value.status_code == 401


def test_locked_account_skips_hashing_entirely(monkeypatch):
    svc = make_service()
    uid = svc.create_user("kilitli", password=PW)["id"]
    for _ in range(security.settings.login_max_attempts):
        with pytest.raises(portfolio_db.PortfolioError):
            svc.set_password(uid, NEW_PW, "Yanlis9Sifre")
    monkeypatch.setattr(portfolio_db, "verify_password", lambda *a: pytest.fail("kilitliyken PBKDF2 çalışmamalı"))
    with pytest.raises(portfolio_db.PortfolioError) as exc:
        svc.set_password(uid, NEW_PW, PW)
    assert exc.value.status_code == 429 and "hatalı giriş denemesi" in exc.value.message


def test_password_change_bumps_token_version():
    svc = make_service()
    uid = svc.create_user("surum", password=PW)["id"]
    assert svc.token_version(uid) == 0 and svc.token_version(987_654) is None
    svc.set_password(uid, NEW_PW, PW)
    assert svc.token_version(uid) == 1
    svc._token_versions.clear()  # önbellek boşken de veritabanından okunur
    assert svc.token_version(uid) == 1


def test_concurrent_password_change_is_rejected(monkeypatch):
    svc = make_service()
    uid = svc.create_user("yaris", password=PW)["id"]
    original = portfolio_db.hash_password

    def hash_while_other_request_wins(password, iterations=None):
        monkeypatch.setattr(portfolio_db, "hash_password", original)
        svc.set_password(uid, "Baska4Sifre", PW)  # doğrulama ile yazma arasında başka istek şifreyi değiştirir
        return original(password)

    monkeypatch.setattr(portfolio_db, "hash_password", hash_while_other_request_wins)
    with pytest.raises(portfolio_db.PortfolioError) as exc:
        svc.set_password(uid, NEW_PW, PW)
    assert exc.value.status_code == 409 and "başka bir oturumda" in exc.value.message
    assert svc.authenticate("yaris", "Baska4Sifre")["id"] == uid


def test_hashing_concurrency_is_capped(monkeypatch):
    running = peak = 0
    lock = threading.Lock()

    def slow_pbkdf2(*_):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return b"\x00" * 32

    monkeypatch.setattr(security, "_HASH_SLOTS", threading.BoundedSemaphore(2))
    monkeypatch.setattr(security.hashlib, "pbkdf2_hmac", slow_pbkdf2)
    threads = [threading.Thread(target=security.hash_password, args=("X",)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 2


# --------------------------------------------------------------------------- belirteç biçimi
def test_versioned_token_roundtrip_and_tampering():
    token = security.create_token(7, ttl_hours=1, key="k", now=1000, version=3)
    assert security.decode_token_claims(token, key="k", now=2000) == (7, 3)
    uid, _, expires, sig = token.split(".")
    assert security.decode_token_claims(f"{uid}.0.{expires}.{sig}", key="k", now=2000) is None  # sürüm değiştirilemez
    assert security.decode_token_claims("a.b.c.d.e", key="k") is None
