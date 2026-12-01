"""Faz 5 — Zero-Trust & Anti-Abuse: çift harcama, girdi doğrulama, bot kalkanı, payload sınırı, denetim kaydı."""
import dataclasses
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend import main
from backend.core import security
from backend.services.portfolio_db import PortfolioError, PortfolioService
from backend.tests.test_api import PIN, client, human, signup  # noqa: F401  (client: pytest fixture)

PRICES = {"THYAO.IS": (100.0, "TRY"), "NVDA": (100.0, "USD")}
PARALLEL = 20


@pytest.fixture
def file_svc(tmp_path):
    svc = PortfolioService(f"sqlite:///{(tmp_path / 'yaris.db').as_posix()}", lambda s: PRICES[s], lambda: 34.0)
    yield svc
    svc.engine.dispose()


def run_parallel(fn, n: int = PARALLEL) -> tuple[list, list]:
    """n iş parçacığını bir bariyerde bekletip aynı anda serbest bırakır."""
    barrier = threading.Barrier(n)

    def task(i):
        barrier.wait()
        try:
            return "ok", fn(i)
        except PortfolioError as exc:
            return "hata", exc

    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(task, range(n)))
    return [r for s, r in results if s == "ok"], [r for s, r in results if s == "hata"]


# --------------------------------------------------------------------------- 1) yarış durumu / çift harcama
def test_parallel_buys_cannot_overdraw(file_svc):
    uid = file_svc.create_user("yaris_alis", pin=PIN)["id"]
    ok, errors = run_parallel(lambda i: file_svc.buy(uid, "THYAO.IS", amount=10_000))  # bakiye ancak 10 alıma yeter
    portfolio = file_svc.get_portfolio(uid)
    assert len(ok) == 10 and len(errors) == 10
    assert all("Yetersiz TRY bakiyesi" in e.message for e in errors)
    assert portfolio["user"]["balances"]["TRY"] == 0.0
    assert portfolio["holdings"][0]["quantity"] == 1000.0
    assert len(file_svc.transactions(uid, 100)) == 10


def test_parallel_fx_swaps_cannot_double_spend(file_svc):
    uid = file_svc.create_user("yaris_fx", pin=PIN)["id"]
    ok, errors = run_parallel(lambda i: file_svc.fx_swap(uid, "USD", 1_000))  # 10.000 USD → yalnızca 10 takas
    balances = file_svc.get_portfolio(uid)["user"]["balances"]
    assert len(ok) == 10 and len(errors) == 10 and balances["USD"] == 0.0
    assert balances["TRY"] == pytest.approx(100_000 + 10 * 1_000 * 34)  # testlerde makas 0


def test_mixed_parallel_operations_keep_ledger_consistent(file_svc):
    uid = file_svc.create_user("yaris_karma", pin=PIN)["id"]
    ops = [lambda: file_svc.buy(uid, "THYAO.IS", amount=15_000), lambda: file_svc.fx_swap(uid, "TRY", 15_000)]
    ok, errors = run_parallel(lambda i: ops[i % 2]())
    spent = sum(Decimal(str(t["amount"])) for t in file_svc.transactions(uid, 100) if t["currency"] == "TRY")
    final_try = Decimal(str(file_svc.get_portfolio(uid)["user"]["balances"]["TRY"]))
    assert final_try >= 0 and final_try + spent == Decimal("100000")
    assert len(ok) == 6 and len(errors) == PARALLEL - 6


def test_parallel_copy_and_sell_are_atomic(file_svc):
    leader = file_svc.create_user("yaris_lider", pin=PIN)["id"]
    file_svc.buy(leader, "THYAO.IS", amount=50_000)
    follower = file_svc.create_user("yaris_takip", pin=PIN)["id"]
    ok, _ = run_parallel(lambda i: file_svc.copy_portfolio(follower, leader), n=10)
    balances = file_svc.get_portfolio(follower)["user"]["balances"]
    assert ok and balances["TRY"] >= 0 and balances["USD"] >= 0
    held = file_svc.get_portfolio(follower)["holdings"][0]["quantity"]
    ok, errors = run_parallel(lambda i: file_svc.sell(follower, "THYAO.IS", quantity=held / 4), n=10)
    assert len(ok) == 4 and len(errors) == 6  # elde olandan fazlası satılamaz
    assert all("Yetersiz lot" in e.message or "bulunmuyor" in e.message for e in errors)
    remaining = file_svc.get_portfolio(follower)["holdings"]
    assert not remaining or remaining[0]["quantity"] < 1e-5  # yalnızca yuvarlama artığı kalabilir


def test_database_rejects_negative_balance(file_svc):
    uid = file_svc.create_user("kisit", pin=PIN)["id"]
    with pytest.raises(IntegrityError):
        with file_svc.engine.begin() as conn:
            conn.execute(text("UPDATE users SET try_balance = -1 WHERE id = :id"), {"id": uid})


# --------------------------------------------------------------------------- 2) girdi doğrulama & zayıf PIN
@pytest.mark.parametrize("pin", ["0000", "1111", "1234", "123456", "4321", "987654", "7890", "1212", "123123", "2580"])
def test_weak_pins_are_rejected(pin, file_svc):
    assert security.is_weak_pin(pin)
    with pytest.raises(PortfolioError, match="kolay tahmin edilebilir") as exc:
        file_svc.create_user("zayif_pin", pin=pin)
    assert exc.value.status_code == 422


@pytest.mark.parametrize("pin", ["4826", "2468", "1357", "830192", "5927"])
def test_strong_pins_are_accepted(pin):
    assert not security.is_weak_pin(pin)


def test_weak_pin_api_message(client):
    r = client.post("/api/v1/users", json={"username": "zayif", "pin": "123456", **human(client)})
    assert r.status_code == 422
    assert {"field": "pin", "message": security.WEAK_PIN_RULE} in r.json()["errors"]


@pytest.mark.parametrize("username", ["<script>", "ali veli", 'ali"', "o'neil", "ab", "a" * 25, "ayşe", "x.y", "a<b>c"])
def test_strict_username_rejects_unsafe_input(client, username):
    r = client.post("/api/v1/users", json={"username": username, "pin": PIN, **human(client)})
    assert r.status_code == 422
    assert {"field": "username", "message": security.USERNAME_RULE} in r.json()["errors"]


def test_display_name_rejects_html(client, file_svc):
    r = client.post("/api/v1/users", json={"username": "html_test", "display_name": "<img src=x onerror=alert(1)>",
                                           "pin": PIN, **human(client)})
    assert r.status_code == 422 and r.json()["errors"][0]["message"] == security.DISPLAY_NAME_RULE
    with pytest.raises(PortfolioError, match="HTML/JS"):
        file_svc.create_user("html_test", display_name='Ali "Veli"', pin=PIN)


# --------------------------------------------------------------------------- 2b) bot kalkanı
def test_honeypot_blocks_bots_and_is_logged(client):
    r = client.post("/api/v1/users", json={"username": "bot_hesap", "pin": PIN, "website": "http://spam.example", **human(client)})
    assert r.status_code == 400 and r.json()["detail"] == main.BOT_REJECTED
    assert client.get("/api/v1/users").json() == []
    logs = main.app.state.portfolio.security_logs()
    assert logs[0]["event"] == "BOT_ENGELLENDI" and logs[0]["username"] == "bot_hesap"


def test_human_challenge_required_and_single_use(client):
    assert client.post("/api/v1/users", json={"username": "cevapsiz", "pin": PIN}).status_code == 422
    ch = human(client)
    wrong = client.post("/api/v1/users", json={"username": "yanlis", "pin": PIN, **ch, "challenge_answer": ch["challenge_answer"] + 1})
    assert wrong.status_code == 422 and "cevabı hatalı" in wrong.json()["detail"]
    assert client.post("/api/v1/users", json={"username": "dogru", "pin": PIN, **ch}).status_code == 201
    main.rate_limiter.reset()  # kayıt hız sınırı (3/dk) bu testin konusu değil
    replay = client.post("/api/v1/users", json={"username": "tekrar", "pin": PIN, **ch})
    assert replay.status_code == 422 and "zaten kullanıldı" in replay.json()["detail"]


def test_challenge_token_cannot_be_forged_or_expired():
    ch = security.create_challenge(key="k", now=1000)
    nonce, exp, mac = ch["token"].split(".")
    answers = [v for v in range(-10, 20) if _ok(ch["token"], v, "k", 1000)]
    assert len(answers) == 1  # tek doğru cevap; belirteç cevabı açıkça içermez
    with pytest.raises(security.ChallengeError, match="süresi doldu"):
        security.verify_challenge(ch["token"], answers[0], key="k", now=1000 + security.CHALLENGE_TTL_SECONDS + 1)
    with pytest.raises(security.ChallengeError, match="hatalı"):
        security.verify_challenge(f"{nonce}.{int(exp) + 9999}.{mac}", answers[0], key="k", now=1000)
    with pytest.raises(security.ChallengeError, match="yalnızca sayı"):
        security.verify_challenge(ch["token"], "yedi", key="k", now=1000)


def _ok(token, answer, key, now) -> bool:
    try:
        security.verify_challenge(token, answer, key=key, now=now)
        return True
    except security.ChallengeError:
        return False


# --------------------------------------------------------------------------- 2c) 64 KB payload sınırı
def test_payload_over_64kb_is_rejected(client):
    big = {"username": "buyuk", "pin": PIN, "display_name": "x" * (70 * 1024)}
    r = client.post("/api/v1/users", json=big)
    assert r.status_code == 413 and r.json()["detail"] == "İstek gövdesi çok büyük. En fazla 64 KB veri gönderilebilir."
    assert r.headers["x-content-type-options"] == "nosniff"


def test_chunked_payload_over_limit_is_rejected(client):
    chunks = (b" " * 1024 for _ in range(70))  # Content-Length olmadan (chunked) gönderilir
    r = client.post("/api/v1/auth/login", content=chunks, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_payload_under_limit_passes_to_validation(client):
    r = client.post("/api/v1/users", json={"username": "kucuk", "pin": PIN, "display_name": "x" * (60 * 1024)})
    assert r.status_code == 422  # sınırın altında: middleware geçirir, doğrulama reddeder


# --------------------------------------------------------------------------- 3) denetim kaydı
def test_security_log_records_pin_failures_lockout_and_hashes_ip(client):
    signup(client, "denetim")
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"username": "denetim", "pin": "9999"})
    logs = main.app.state.portfolio.security_logs()
    events = [entry["event"] for entry in logs]
    assert events.count("PIN_HATALI") == 5 and events.count("HESAP_KILITLENDI") == 1
    entry = next(e for e in logs if e["event"] == "PIN_HATALI")
    assert entry["ip_hash"] and entry["ip_hash"] != "testclient" and len(entry["ip_hash"]) == 32
    assert entry["ip_hash"] == security.hash_ip("testclient")


def test_security_log_records_rate_limit_once_per_window(client):
    for _ in range(14):
        client.post("/api/v1/auth/login", json={"username": "yok_boyle", "pin": PIN})
    events = [e["event"] for e in main.app.state.portfolio.security_logs()]
    assert events.count("HIZ_SINIRI_ASILDI") == 1


def test_security_log_records_high_value_trades(client):
    uid, headers = signup(client, "balina")
    client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "amount": 60_000}, headers=headers)
    client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "amount": 1_000}, headers=headers)
    high = [e for e in main.app.state.portfolio.security_logs() if e["event"] == "YUKSEK_TUTARLI_ISLEM"]
    assert len(high) == 1 and high[0]["user_id"] == uid and "THYAO.IS alımı" in high[0]["detail"]


def test_security_logs_endpoint_requires_admin_token(client, monkeypatch):
    assert client.get("/api/v1/security/logs").status_code == 404
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, admin_token="gizli-yonetici-anahtari"))
    assert client.get("/api/v1/security/logs", headers={"X-Admin-Token": "yanlis"}).status_code == 404
    r = client.get("/api/v1/security/logs", headers={"X-Admin-Token": "gizli-yonetici-anahtari"})
    assert r.status_code == 200 and "logs" in r.json()


# --------------------------------------------------------------------------- 3b) üretim modu
def test_health_is_minimal_in_production(client, monkeypatch):
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, environment="production"))
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert "docs" not in client.get("/").json()


def test_docs_available_in_development(client):
    assert client.get("/docs").status_code == 200 and client.get("/openapi.json").status_code == 200


def test_docs_disabled_in_production():
    code = ("from fastapi.testclient import TestClient; from backend.main import app; c = TestClient(app); "
            "print(c.get('/docs').status_code, c.get('/redoc').status_code, c.get('/openapi.json').status_code)")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "ENV": "production", "DATABASE_URL": "sqlite://"}
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.split() == ["404", "404", "404"], out.stderr[-500:]
