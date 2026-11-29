import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.core.config import APP_NAME


@pytest.fixture
def client():
    main._ai_cache.clear()
    main.app.state.portfolio = main.create_portfolio_service("sqlite://")
    with TestClient(main.app) as c:
        yield c
    del main.app.state.portfolio


def test_config_exposes_brand(client):
    r = client.get("/api/v1/config")
    assert r.status_code == 200 and r.json()["app_name"] == APP_NAME
    assert client.get("/").json()["status"] == "çalışıyor"


def test_cors_header(client):
    r = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") in ("*", "http://localhost:3000")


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


def test_portfolio_flow(client):
    u1 = client.post("/api/v1/users", json={"username": "lider"}).json()["user"]["id"]
    u2 = client.post("/api/v1/users", json={"username": "takipci"}).json()["user"]["id"]
    assert client.post(f"/api/v1/users/{u1}/buy", json={"symbol": "thyao.is", "amount": 30000}).status_code == 200
    assert client.post(f"/api/v1/users/{u1}/fx-swap", json={"from_currency": "TRY", "amount": 1000}).status_code == 200
    assert client.post(f"/api/v1/users/{u1}/sell", json={"symbol": "THYAO.IS", "quantity": 0.5}).status_code == 200
    r = client.post(f"/api/v1/users/{u2}/copy", json={"leader_id": u1})
    assert r.status_code == 200, r.json()
    board = client.get("/api/v1/leaderboard").json()
    assert board["title"] == "Yatırımcı Ligi" and board["count"] == 2
    assert len(client.get(f"/api/v1/users/{u1}/transactions").json()) == 3


def test_turkish_errors(client):
    r = client.post("/api/v1/users", json={})
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    assert r.json()["errors"][0]["message"] == "Bu alan zorunludur."
    r = client.post("/api/v1/users/1/fx-swap", json={"from_currency": "EUR", "amount": -5})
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


def test_pin_protected_account_requires_token(client):
    created = client.post("/api/v1/users", json={"username": "pinli", "pin": "4826"}).json()
    uid, token = created["user"]["id"], created["token"]
    assert created["user"]["has_pin"] is True and "PIN ile korunuyor" in created["message"]
    trade = {"symbol": "THYAO.IS", "quantity": 1}
    r = client.post(f"/api/v1/users/{uid}/buy", json=trade)
    assert r.status_code == 401 and "yeniden giriş" in r.json()["detail"]
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade, headers={"Authorization": "Bearer sahte.123.x"}).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade, headers={"Authorization": f"Bearer {token}"}).status_code == 200

    assert client.post("/api/v1/auth/login", json={"username": "pinli"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "pinli", "pin": "0000"}).json()["detail"] == "PIN hatalı. Lütfen tekrar deneyin."
    login = client.post("/api/v1/auth/login", json={"username": "pinli", "pin": "4826"}).json()
    assert login["message"].startswith("Hoş geldiniz") and login["token"]


def test_legacy_account_without_pin_and_set_pin(client):
    uid = client.post("/api/v1/users", json={"username": "pinsiz_hesap"}).json()["user"]["id"]
    assert client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "TRY", "amount": 340}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "pinsiz_hesap"}).status_code == 200
    r = client.post(f"/api/v1/users/{uid}/pin", json={"pin": "12"})
    assert r.status_code == 422
    r = client.post(f"/api/v1/users/{uid}/pin", json={"pin": "5555"}).json()
    assert r["user"]["has_pin"] is True
    assert client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "TRY", "amount": 340}).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "TRY", "amount": 340},
                       headers={"Authorization": f"Bearer {r['token']}"}).status_code == 200


def test_health_reports_database(client):
    h = client.get("/api/v1/health").json()
    assert h["status"] == "sağlıklı" and h["database"] == "bağlı" and h["database_engine"] in {"sqlite", "postgresql"}
