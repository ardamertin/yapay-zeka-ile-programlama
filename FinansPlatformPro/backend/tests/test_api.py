import dataclasses

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import main
from backend.core import security
from backend.core.config import APP_NAME

PW = "Yildiz7Kule"
NO_AUTH = {"Authorization": ""}  # varsayılan oturum başlığını bu istek için kaldırır


@pytest.fixture
def client():
    """Üyelik duvarı nedeniyle varsayılan olarak geçerli imzalı bir 'gözlemci' oturumuyla gelir.
    Kullanıcıya özel işlemler kendi belirteçleriyle (signup/login) yapılır."""
    main._ai_cache.clear()
    main.rate_limiter.reset()
    main.app.state.portfolio = main.create_portfolio_service("sqlite://")
    with TestClient(main.app) as c:
        c.headers["Authorization"] = f"Bearer {security.create_token(999_999)}"
        yield c
    del main.app.state.portfolio
    main.rate_limiter.reset()


def signup(client, username: str, password: str = PW) -> tuple[int, dict[str, str]]:
    r = client.post("/api/v1/users", json={"username": username, "password": password}, headers=NO_AUTH)
    assert r.status_code == 201, r.json()
    body = r.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['token']}"}


def enable_recaptcha(monkeypatch, valid_token: str = "gecerli-belirtec"):
    monkeypatch.setattr(security, "settings", dataclasses.replace(security.settings, recaptcha_secret_key="test-gizli"))
    monkeypatch.setattr(security, "_recaptcha_request", lambda secret, token, ip: {"success": token == valid_token})


def test_config_exposes_brand_without_login(client):
    r = client.get("/api/v1/config", headers=NO_AUTH)
    assert r.status_code == 200 and r.json()["app_name"] == APP_NAME and r.json()["recaptcha_enabled"] is False
    assert client.get("/", headers=NO_AUTH).json()["status"] == "çalışıyor"


def test_cors_header(client):
    r = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000", **NO_AUTH})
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
    assert len(client.get(f"/api/v1/users/{u1}/transactions", headers=h1).json()) == 3
    assert client.get(f"/api/v1/users/{u1}/portfolio", headers=h2).status_code == 200  # lig için portföyler görünür
    own = client.get(f"/api/v1/users/{u2}/portfolio", headers=h2).json()
    assert own["eur_rate"] > 0  # sahte EURTRY=X kuru (conftest) ile aynı fiyat katmanından gelir
    assert own["totals"]["equity_eur"] == pytest.approx(own["totals"]["equity_try"] / own["eur_rate"], abs=0.01)
    other = client.get(f"/api/v1/users/{u1}/transactions", headers=h2)  # işlem geçmişi yalnızca sahibine açık
    assert other.status_code == 401


def test_turkish_errors(client):
    r = client.post("/api/v1/users", json={}, headers=NO_AUTH)
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    assert r.json()["errors"][0]["message"] == "Bu alan zorunludur."
    uid, headers = signup(client, "hata_kullanici")
    r = client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "EUR", "amount": -5}, headers=headers)
    messages = {e["message"] for e in r.json()["errors"]}
    assert any("Geçersiz seçim" in m for m in messages) and "Değer 0 değerinden büyük olmalıdır." in messages
    assert client.get("/yok-boyle-bir-yol").json()["detail"] == "Aradığınız kaynak bulunamadı."
    assert client.get("/api/v1/users/42/portfolio").json()["detail"] == "Kullanıcı bulunamadı."
    assert "Geçersiz dönem" in client.get("/api/v1/market/chart/AAPL?period=7y").json()["detail"]


def test_sentiment_endpoint_and_xai_integration(client):
    s = client.get("/api/v1/ai/sentiment/thyao.is").json()
    assert s["symbol"] == "THYAO.IS" and s["article_count"] == 3 and s["label"] in {"Olumlu", "Nötr", "Olumsuz"}
    x = client.get("/api/v1/ai/explain/THYAO.IS").json()
    assert x["breakdown"][-1]["label"] == "Haber Duygusu" and x["sentiment"]["article_count"] == 3
    assert len(client.get("/api/v1/ai/explain/THYAO.IS?include_sentiment=false").json()["breakdown"]) == 4


# --------------------------------------------------------------------------- tam üyelik duvarı
PROTECTED = [
    ("GET", "/api/v1/market/catalog"), ("GET", "/api/v1/market/overview"), ("GET", "/api/v1/market/quote/NVDA"),
    ("GET", "/api/v1/market/chart/NVDA"), ("GET", "/api/v1/market/search?q=nv"), ("GET", "/api/v1/ai/explain/NVDA"),
    ("GET", "/api/v1/ai/forecast/NVDA"), ("GET", "/api/v1/ai/anomalies/NVDA"), ("GET", "/api/v1/ai/sentiment/NVDA"),
    ("GET", "/api/v1/ai/radar"), ("POST", "/api/v1/ai/optimize"), ("GET", "/api/v1/backtest?symbol=NVDA"),
    ("GET", "/api/v1/leaderboard"),
    ("GET", "/api/v1/users"), ("GET", "/api/v1/users/1/portfolio"), ("GET", "/api/v1/users/1/transactions"),
    ("POST", "/api/v1/users/1/buy"), ("POST", "/api/v1/users/1/sell"), ("POST", "/api/v1/users/1/fx-swap"),
    ("POST", "/api/v1/users/1/copy"), ("POST", "/api/v1/users/1/password"), ("GET", "/api/v1/yok-boyle"),
]


@pytest.mark.parametrize("method, path", PROTECTED)
def test_auth_gate_blocks_anonymous_requests(client, method, path):
    for headers in (NO_AUTH, {"Authorization": "Bearer sahte.123.imza"}, {"Authorization": "Basic YWRtaW46YWRtaW4="}):
        r = client.request(method, path, headers=headers, json={} if method == "POST" else None)
        assert r.status_code == 401, (path, r.status_code)
        assert r.json()["detail"] == "Bu içeriğe erişmek için giriş yapmanız gerekiyor."
        assert r.headers["www-authenticate"] == "Bearer"


def test_auth_gate_rejects_expired_token(client):
    expired = security.create_token(1, ttl_hours=1, now=1_000)
    assert client.get("/api/v1/market/catalog", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_auth_gate_public_endpoints(client):
    assert client.get("/api/v1/health", headers=NO_AUTH).status_code == 200
    assert client.get("/api/v1/config", headers=NO_AUTH).status_code == 200
    login = client.post("/api/v1/auth/login", json={"username": "olmayan", "password": PW}, headers=NO_AUTH)
    assert login.status_code == 401 and login.json()["detail"] == "Kullanıcı adı veya şifre hatalı."
    assert client.options("/api/v1/market/catalog", headers={**NO_AUTH, "Origin": "http://localhost:3000",
                                                             "Access-Control-Request-Method": "GET"}).status_code == 200


def test_token_from_signup_and_login_opens_the_gate(client):
    _, headers = signup(client, "duvar_test")
    assert client.get("/api/v1/market/catalog", headers=headers).status_code == 200
    login = client.post("/api/v1/auth/login", json={"username": "duvar_test", "password": PW}, headers=NO_AUTH).json()
    assert client.get("/api/v1/leaderboard", headers={"Authorization": f"Bearer {login['token']}"}).status_code == 200


# --------------------------------------------------------------------------- güçlü şifre
@pytest.mark.parametrize("payload, message", [
    ({"username": "sifresiz"}, "Hesap oluşturmak için güçlü bir şifre belirlemelisiniz."),
    ({"username": "sifresiz", "password": ""}, "Hesap oluşturmak için güçlü bir şifre belirlemelisiniz."),
    ({"username": "sifresiz", "password": "Kisa1A"}, security.PASSWORD_RULE),
    ({"username": "sifresiz", "password": "kucukharf123"}, security.PASSWORD_RULE),
    ({"username": "sifresiz", "password": "Password123"}, security.PASSWORD_COMMON),
    ({"username": "sifresiz", "password": "12345678Aa"}, security.PASSWORD_COMMON),
    ({"username": "sifresiz", "password": "Sifresiz2026"}, security.PASSWORD_HAS_USERNAME),
])
def test_signup_requires_strong_password(client, payload, message):
    r = client.post("/api/v1/users", json=payload, headers=NO_AUTH)
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    assert {"field": "password", "message": message} in r.json()["errors"]
    assert client.get("/api/v1/users").json() == []


def test_password_account_requires_own_token(client):
    created = client.post("/api/v1/users", json={"username": "sifreli", "password": PW}, headers=NO_AUTH).json()
    uid, token = created["user"]["id"], created["token"]
    assert created["user"]["has_password"] is True and "güçlü şifreyle" in created["message"]
    trade = {"symbol": "THYAO.IS", "quantity": 1}
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade).status_code == 401  # başka kullanıcının belirteci
    assert client.post(f"/api/v1/users/{uid}/buy", json=trade, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    bad = client.post("/api/v1/auth/login", json={"username": "sifreli", "password": "Yanlis9Sifre"}, headers=NO_AUTH)
    assert bad.status_code == 401 and bad.json()["detail"] == "Kullanıcı adı veya şifre hatalı."
    login = client.post("/api/v1/auth/login", json={"username": "sifreli", "password": PW}, headers=NO_AUTH).json()
    assert login["message"].startswith("Hoş geldiniz") and login["password_upgrade_required"] is False


def test_legacy_pin_account_must_upgrade_to_password(client):
    uid, _ = signup(client, "eski_hesap")
    with main.app.state.portfolio.engine.begin() as conn:  # Faz 6 öncesi PIN'li hesabı taklit et
        conn.execute(text("UPDATE users SET pin_hash = :h, credential_kind = NULL WHERE id = :id"),
                     {"h": security.hash_password("4826", iterations=1000), "id": uid})
    login = client.post("/api/v1/auth/login", json={"username": "eski_hesap", "password": "4826"}, headers=NO_AUTH).json()
    assert login["password_upgrade_required"] is True and "güçlü bir şifre belirleyin" in login["message"]
    headers = {"Authorization": f"Bearer {login['token']}"}
    assert client.get("/api/v1/market/catalog", headers=headers).status_code == 200  # okuma serbest
    for path, body in [("buy", {"symbol": "THYAO.IS", "quantity": 1}), ("sell", {"symbol": "THYAO.IS", "sell_all": True}),
                       ("fx-swap", {"from_currency": "TRY", "amount": 340}), ("copy", {"leader_id": 99})]:
        r = client.post(f"/api/v1/users/{uid}/{path}", json=body, headers=headers)
        assert r.status_code == 403 and "güçlü bir şifre" in r.json()["detail"], path
    weak = client.post(f"/api/v1/users/{uid}/password", json={"password": "Password123", "current_password": "4826"}, headers=headers)
    assert weak.status_code == 422 and weak.json()["errors"][0]["message"] == security.PASSWORD_COMMON
    r = client.post(f"/api/v1/users/{uid}/password", json={"password": "Mavi3Deniz", "current_password": "4826"}, headers=headers).json()
    assert r["user"]["has_password"] is True
    new_headers = {"Authorization": f"Bearer {r['token']}"}
    assert client.post(f"/api/v1/users/{uid}/fx-swap", json={"from_currency": "TRY", "amount": 340}, headers=new_headers).status_code == 200


# --------------------------------------------------------------------------- reCAPTCHA v2 (Google yanıtı sahte)
def test_recaptcha_required_on_signup_and_login_when_enabled(client, monkeypatch):
    enable_recaptcha(monkeypatch)
    assert client.get("/api/v1/config", headers=NO_AUTH).json()["recaptcha_enabled"] is True
    missing = client.post("/api/v1/users", json={"username": "robot_mu", "password": PW}, headers=NO_AUTH)
    assert missing.status_code == 400 and missing.json()["detail"] == security.RECAPTCHA_MISSING
    wrong = client.post("/api/v1/users", json={"username": "robot_mu", "password": PW, "recaptcha_token": "sahte"}, headers=NO_AUTH)
    assert wrong.status_code == 400 and wrong.json()["detail"] == security.RECAPTCHA_FAILED
    assert client.get("/api/v1/users").json() == []
    ok = client.post("/api/v1/users", json={"username": "insan", "password": PW, "recaptcha_token": "gecerli-belirtec"}, headers=NO_AUTH)
    assert ok.status_code == 201
    login_bad = client.post("/api/v1/auth/login", json={"username": "insan", "password": PW, "recaptcha_token": "sahte"}, headers=NO_AUTH)
    assert login_bad.status_code == 400
    login_ok = client.post("/api/v1/auth/login", json={"username": "insan", "password": PW, "recaptcha_token": "gecerli-belirtec"},
                           headers=NO_AUTH)
    assert login_ok.status_code == 200
    events = [e for e in main.app.state.portfolio.security_logs() if e["event"] == "RECAPTCHA_BASARISIZ"]
    assert len(events) == 3 and {e["detail"].split(":")[0] for e in events} == {"Kayıt", "Giriş"}


def test_recaptcha_unreachable_fails_closed(client, monkeypatch):
    enable_recaptcha(monkeypatch)
    monkeypatch.setattr(security, "_recaptcha_request", lambda *a: (_ for _ in ()).throw(TimeoutError()))
    r = client.post("/api/v1/auth/login", json={"username": "kimse", "password": PW, "recaptcha_token": "x"}, headers=NO_AUTH)
    assert r.status_code == 400 and r.json()["detail"] == security.RECAPTCHA_UNAVAILABLE


def test_recaptcha_skipped_when_secret_missing(client, monkeypatch):
    monkeypatch.setattr(security, "_recaptcha_request", lambda *a: pytest.fail("Google çağrılmamalı"))
    signup(client, "gelistirme")  # recaptcha_token olmadan çalışır


# --------------------------------------------------------------------------- hız sınırı
TOO_MANY = "Çok fazla istek gönderdiniz. Lütfen bir süre bekleyip tekrar deneyin."


def test_rate_limit_signup_3_per_minute(client):
    codes = [client.post("/api/v1/users", json={"username": f"spam_{i}", "password": PW}, headers=NO_AUTH).status_code
             for i in range(4)]
    assert codes == [201, 201, 201, 429]
    r = client.post("/api/v1/users", json={"username": "spam_x", "password": PW}, headers=NO_AUTH)
    assert r.status_code == 429 and r.json()["detail"] == TOO_MANY
    assert int(r.headers["retry-after"]) >= 1 and r.headers["x-ratelimit-remaining"] == "0"
    other = TestClient(main.app, client=("203.0.113.9", 50000))
    assert other.post("/api/v1/users", json={"username": "baska_ip", "password": PW}).status_code == 201


def test_rate_limit_login_10_per_minute(client):
    signup(client, "giris_test")
    codes = [client.post("/api/v1/auth/login", json={"username": "giris_test", "password": PW}, headers=NO_AUTH).status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_rate_limit_trades_30_per_minute_shared(client):
    uid, headers = signup(client, "yogun_islem")
    paths = ["buy", "sell", "fx-swap", "copy"]
    codes = [client.post(f"/api/v1/users/{uid}/{paths[i % 4]}", json={}, headers=headers).status_code for i in range(31)]
    assert 429 not in codes[:30] and codes[30] == 429
    assert client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).status_code == 200


def test_rate_limit_ai_40_per_minute(client):
    codes = [client.get("/api/v1/ai/sentiment/THYAO.IS").status_code for _ in range(41)]
    assert codes[:40] == [200] * 40 and codes[40] == 429
    assert client.get("/api/v1/market/quote/NVDA").status_code == 200


# --------------------------------------------------------------------------- CORS & başlıklar
def test_security_headers_on_all_responses(client):
    for r in (client.get("/api/v1/health"), client.get("/yok"), client.post("/api/v1/users", json={}),
              client.get("/api/v1/market/catalog", headers=NO_AUTH)):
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


def test_unauthorized_response_is_readable_cross_origin(client):
    r = client.get("/api/v1/market/catalog", headers={**NO_AUTH, "Origin": "http://localhost:3000"})
    assert r.status_code == 401 and r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_allowed_origins_env(monkeypatch):
    from backend.core import config
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://finans-platform-pro.vercel.app/, https://alanadi.com.tr")
    assert config._allowed_origins() == ["https://finans-platform-pro.vercel.app", "https://alanadi.com.tr"]
    monkeypatch.delenv("ALLOWED_ORIGINS")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert config._allowed_origins() == ["http://localhost:3000", "http://127.0.0.1:3000"]


def test_health_reports_database(client):
    h = client.get("/api/v1/health", headers=NO_AUTH).json()
    assert h["status"] == "sağlıklı" and h["database"] == "bağlı" and h["database_engine"] in {"sqlite", "postgresql"}
