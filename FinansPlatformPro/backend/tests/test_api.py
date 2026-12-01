import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import main
from backend.core.config import APP_NAME

PIN = "4826"


@pytest.fixture
def client():
    main._ai_cache.clear()
    main.rate_limiter.reset()
    main.app.state.portfolio = main.create_portfolio_service("sqlite://")
    with TestClient(main.app) as c:
        yield c
    del main.app.state.portfolio
    main.rate_limiter.reset()


def human(client) -> dict:
    """İnsan doğrulama sorusunu alır ve çözer (ör. "4 + 3 kaç eder?")."""
    ch = client.get("/api/v1/auth/challenge").json()
    a, op, b = re.match(r"(\d+) ([+−]) (\d+)", ch["question"]).groups()
    return {"challenge_token": ch["token"], "challenge_answer": int(a) + int(b) if op == "+" else int(a) - int(b)}


def signup(client, username: str, pin: str = PIN) -> tuple[int, dict[str, str]]:
    body = client.post("/api/v1/users", json={"username": username, "pin": pin, **human(client)}).json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['token']}"}


def test_config_exposes_brand(client):
    r = client.get("/api/v1/config")
    assert r.status_code == 200 and r.json()["app_name"] == APP_NAME
    assert client.get("/").json()["status"] == "çalışıyor"


def test_cors_header(client):
    r = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_market_endpoints(client):
    chart = client.get("/api/v1/market/chart/ASELS.IS?period=6mo").json()
    assert chart["candles"] and chart["indicators"]["ema21"]
    assert client.get("/api/v1/market/quote/GRAM-ALTIN").json()["currency"] == "TRY"
    assert "bist" in client.get("/api/v1/market/overview?category=bist").json()
    assert client.get("/api/v1/market/search?q=garanti").json()["results"][0]["symbol"] == "GARAN.IS"


def test_ai_endpoints(client):
    f = client.get("/api/v1/ai/forecast/NVDA?horizon=20&investment=10000").json()
    assert len(f["risk_cone"]) == 20 and f["risk"]["var_95_amount"] > 0
    a = client.get("/api/v1/ai/anomalies/THYAO.IS").json()
    assert a["model"] == "Isolation Forest"
    x = client.get("/api/v1/ai/explain/GARAN.IS").json()
    assert x["decision"] in {"AL", "SAT", "TUT"} and sum(b["weight_pct"] for b in x["breakdown"]) == 100
    o = client.post("/api/v1/ai/optimize", json={"symbols": ["THYAO.IS", "NVDA", "BTC-USD"], "budget": 250000, "risk_profile": "dusuk"})
    assert o.status_code == 200 and o.json()["currency"] == "TRY"


def test_ai_radar_scans_catalog_in_one_request(client):
    r = client.get("/api/v1/ai/radar?limit=5").json()
    assert r["scanned"] >= 30 and r["scored"] > 0 and len(r["rankings"]) == 5
    scores = [row["ai_score"] for row in r["rankings"]]
    assert scores == sorted(scores, reverse=True) and all(0 <= s <= 100 for s in scores)
    assert r["rankings"][0]["decision"] in {"AL", "SAT", "TUT"} and r["disclaimer"]


def test_portfolio_flow(client):
    u1, h1 = signup(client, "lider")
    u2, h2 = signup(client, "takipci")
    assert client.post(f"/api/v1/users/{u1}/buy", json={"symbol": "thyao.is", "amount": 30000}, headers=h1).status_code == 200
    assert client.post(f"/api/v1/users/{u1}/fx-swap", json={"from_currency": "TRY", "amount": 1000}, headers=h1).status_code == 200
    assert client.post(f"/api/v1/users/{u1}/sell", json={"symbol": "THYAO.IS", "quantity": 0.5}, headers=h1).status_code == 200
    r = client.post(f"/api/v1/users/{u2}/copy", json={"leader_id": u1}, headers=h2)
    assert r.status_code == 200, r.json()
    board = client.get("/api/v1/leaderboard").json()
    assert board["title"] == "Yatırımcı Ligi" and board["count"] == 2
    assert len(client.get(f"/api/v1/users/{u1}/transactions").json()) == 3


def test_turkish_errors(client):
    r = client.post("/api/v1/users", json={})
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    assert r.json()["errors"][0]["message"] == "Bu alan zorunludur."
    _, headers = signup(client, "hata_kullanici")
    r = client.post("/api/v1/users/1/fx-swap", json={"from_currency": "EUR", "amount": -5}, headers=headers)
    messages = {e["message"] for e in r.json()["errors"]}
    assert any("Geçersiz seçim" in m for m in messages) and "Değer 0 değerinden büyük olmalıdır." in messages
    assert client.get("/yok-boyle-bir-yol").json()["detail"] == "Aradığınız kaynak bulunamadı."
    assert client.get("/api/v1/users/42/portfolio").json()["detail"] == "Kullanıcı bulunamadı."
    assert "Geçersiz dönem" in client.get("/api/v1/market/chart/AAPL?period=7y").json()["detail"]


def test_sentiment_endpoint_and_xai_integration(client):
    s = client.get("/api/v1/ai/sentiment/thyao.is").json()
    assert s["symbol"] == "THYAO.IS" and s["article_count"] == 3 and s["label"] in {"Olumlu", "Nötr", "Olumsuz"}
    assert -100 <= s["score"] <= 100 and s["summary_points"] and s["disclaimer"]
    x = client.get("/api/v1/ai/explain/THYAO.IS").json()
    assert x["breakdown"][-1]["label"] == "Haber Duygusu" and x["sentiment"]["article_count"] == 3
    assert sum(b["weight_pct"] for b in x["breakdown"]) == 100
    assert len(client.get("/api/v1/ai/explain/THYAO.IS?include_sentiment=false").json()["breakdown"]) == 4


# --------------------------------------------------------------------------- zorunlu PIN
@pytest.mark.parametrize("payload, message", [
    ({"username": "pinsiz"}, "Hesap oluşturmak için 4–6 haneli bir PIN belirlemelisiniz."),
    ({"username": "pinsiz", "pin": ""}, "Hesap oluşturmak için 4–6 haneli bir PIN belirlemelisiniz."),
    ({"username": "pinsiz", "pin": "123"}, "PIN 4–6 haneli olmalı ve yalnızca rakamlardan oluşmalıdır."),
    ({"username": "pinsiz", "pin": "1234567"}, "PIN 4–6 haneli olmalı ve yalnızca rakamlardan oluşmalıdır."),
    ({"username": "pinsiz", "pin": "12a4"}, "PIN 4–6 haneli olmalı ve yalnızca rakamlardan oluşmalıdır."),
])
def test_signup_requires_valid_pin(client, payload, message):
    r = client.post("/api/v1/users", json={**payload, **human(client)})
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    assert {"field": "pin", "message": message} in r.json()["errors"]
    assert client.get("/api/v1/users").json() == []


def test_pin_protected_account_requires_token(client):
    created = client.post("/api/v1/users", json={"username": "pinli", "pin": PIN, **human(client)}).json()
    uid, token = created["user"]["id"], created["token"]
    assert created["user"]["has_pin"] is True and "PIN ile korunuyor" in created["message"]
    trade = {"symbol": "THYAO.IS", "quantity": 1}
    r = client.post(f"/api/v1/users/{uid}/buy", json=trade)
    assert r.status_code == 401 and "yeniden giriş" in r.json()["detail"]
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade, headers={"Authorization": "Bearer sahte.123.x"}).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade, headers={"Authorization": f"Bearer {token}"}).status_code == 200

    assert client.post("/api/v1/auth/login", json={"username": "pinli"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "pinli", "pin": "0000"}).json()["detail"] == "PIN hatalı. Lütfen tekrar deneyin."
    login = client.post("/api/v1/auth/login", json={"username": "pinli", "pin": PIN}).json()
    assert login["message"].startswith("Hoş geldiniz") and login["token"] and login["pin_setup_required"] is False


def test_legacy_account_must_set_pin_before_trading(client):
    uid, _ = signup(client, "eski_hesap")
    with main.app.state.portfolio.engine.begin() as conn:  # PIN'siz eski hesabı taklit et
        conn.execute(text("UPDATE users SET pin_hash = NULL WHERE id = :id"), {"id": uid})

    login = client.post("/api/v1/auth/login", json={"username": "eski_hesap"}).json()
    assert login["pin_setup_required"] is True and "PIN belirleyin" in login["message"]
    headers = {"Authorization": f"Bearer {login['token']}"}
    for path, body in [("buy", {"symbol": "THYAO.IS", "quantity": 1}), ("sell", {"symbol": "THYAO.IS", "sell_all": True}),
                       ("fx-swap", {"from_currency": "TRY", "amount": 340}), ("copy", {"leader_id": 99})]:
        r = client.post(f"/api/v1/users/{uid}/{path}", json=body, headers=headers)
        assert r.status_code == 403 and "PIN belirlemelisiniz" in r.json()["detail"], path

    assert client.post(f"/api/v1/users/{uid}/pin", json={"pin": "7391"}).status_code == 401  # oturum şart
    bad = client.post(f"/api/v1/users/{uid}/pin", json={"pin": "12"}, headers=headers)
    assert bad.status_code == 422 and bad.json()["errors"][0]["message"].startswith("PIN 4–6 haneli")
    r = client.post(f"/api/v1/users/{uid}/pin", json={"pin": "7391"}, headers=headers).json()
    assert r["user"]["has_pin"] is True
    new_headers = {"Authorization": f"Bearer {r['token']}"}
    assert client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "TRY", "amount": 340}, headers=new_headers).status_code == 200


# --------------------------------------------------------------------------- hız sınırı
TOO_MANY = "Çok fazla istek gönderdiniz. Lütfen bir süre bekleyip tekrar deneyin."


def test_rate_limit_signup_3_per_minute(client):
    codes = [client.post("/api/v1/users", json={"username": f"spam_{i}", "pin": PIN, **human(client)}).status_code for i in range(4)]
    assert codes == [201, 201, 201, 429]
    r = client.post("/api/v1/users", json={"username": "spam_x", "pin": PIN, **human(client)})
    assert r.status_code == 429 and r.json()["detail"] == TOO_MANY
    assert int(r.headers["retry-after"]) >= 1 and r.headers["x-ratelimit-remaining"] == "0"
    assert r.headers["x-content-type-options"] == "nosniff"
    # Farklı IP etkilenmez
    other = TestClient(main.app, client=("203.0.113.9", 50000))
    assert other.post("/api/v1/users", json={"username": "baska_ip", "pin": PIN, **human(other)}).status_code == 201


def test_rate_limit_login_10_per_minute(client):
    signup(client, "giris_test")
    codes = [client.post("/api/v1/auth/login", json={"username": "giris_test", "pin": PIN}).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_rate_limit_trades_30_per_minute_shared(client):
    uid, headers = signup(client, "yogun_islem")
    paths = ["buy", "sell", "fx-swap", "copy"]
    codes = [client.post(f"/api/v1/users/{uid}/{paths[i % 4]}", json={}, headers=headers).status_code for i in range(31)]
    assert 429 not in codes[:30] and codes[30] == 429
    assert client.get(f"/api/v1/users/{uid}/portfolio").status_code == 200  # okuma uçları sınırlanmaz


def test_rate_limit_ai_40_per_minute(client):
    codes = [client.get("/api/v1/ai/sentiment/THYAO.IS").status_code for _ in range(41)]
    assert codes[:40] == [200] * 40 and codes[40] == 429
    assert client.get("/api/v1/market/quote/NVDA").status_code == 200


def test_security_headers_on_all_responses(client):
    for r in (client.get("/api/v1/health"), client.get("/yok"), client.post("/api/v1/users", json={})):
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_cors_rejects_unknown_origin(client):
    r = client.get("/api/v1/health", headers={"Origin": "https://kotu-site.example"})
    assert "access-control-allow-origin" not in r.headers
    pre = client.options("/api/v1/users", headers={"Origin": "https://kotu-site.example", "Access-Control-Request-Method": "POST"})
    assert pre.status_code == 400
    ok = client.options("/api/v1/users", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                                   "Access-Control-Request-Headers": "authorization,content-type"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_allowed_origins_env(monkeypatch):
    from backend.core import config
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://finans-platform-pro.vercel.app/, https://alanadi.com.tr")
    assert config._allowed_origins() == ["https://finans-platform-pro.vercel.app", "https://alanadi.com.tr"]
    monkeypatch.delenv("ALLOWED_ORIGINS")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert config._allowed_origins() == ["http://localhost:3000", "http://127.0.0.1:3000"]


def test_health_reports_database(client):
    h = client.get("/api/v1/health").json()
    assert h["status"] == "sağlıklı" and h["database"] == "bağlı" and h["database_engine"] in {"sqlite", "postgresql"}
