"""Her /api/v1 uç noktasının bir hız kovasına bağlı olduğunu ve okuma kovalarının çalıştığını doğrular (ağsız)."""
import dataclasses
import re

import pytest
from fastapi.routing import APIRoute

from backend import main
from backend.core.config import settings
from backend.tests.test_api import TOO_MANY, client, signup  # noqa: F401  (fikstür)

MONEY_MOVEMENT = {
    ("POST", "/api/v1/users/{user_id}/buy"),
    ("POST", "/api/v1/users/{user_id}/sell"),
    ("POST", "/api/v1/users/{user_id}/fx-swap"),
    ("POST", "/api/v1/users/{user_id}/copy"),
    ("POST", "/api/v1/users/{user_id}/orders"),
    ("POST", "/api/v1/users/{user_id}/ai-order"),
    ("POST", "/api/v1/users/{user_id}/orders/{order_id}/approve"),
}


def _sample_path(template: str) -> str:
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: "1" if m.group(1).endswith("_id") else "THYAO.IS", template)


def _api_routes() -> list[tuple[str, str]]:
    return sorted((method, route.path) for route in main.app.routes if isinstance(route, APIRoute)
                  and route.path.startswith("/api/v1/") for method in route.methods - {"HEAD", "OPTIONS"})


def _bucket(method: str, template: str) -> str | None:
    path = _sample_path(template)
    return next((r.bucket for r in main.RATE_RULES if r.matches(method, path)), None)


def test_route_table_is_not_empty():
    assert len(_api_routes()) > 30


def test_every_api_route_has_a_rate_bucket():
    missing = [f"{m} {p}" for m, p in _api_routes() if (m, p) not in main.RATE_LIMIT_EXEMPT and _bucket(m, p) is None]
    assert not missing, "Hız kovası olmayan uç noktalar (RATE_RULES'a ekleyin): " + ", ".join(missing)


def test_exempt_list_is_explicit_and_current():
    routes = set(_api_routes())
    assert main.RATE_LIMIT_EXEMPT == {("GET", "/api/v1/health"), ("GET", "/api/v1/config")}
    assert main.RATE_LIMIT_EXEMPT <= routes  # silinmiş uç istisnada kalmaz
    assert all(_bucket(m, p) is None for m, p in main.RATE_LIMIT_EXEMPT)


def test_money_movement_routes_use_trade_bucket():
    assert MONEY_MOVEMENT <= set(_api_routes())
    assert {f"{m} {p}": _bucket(m, p) for m, p in MONEY_MOVEMENT} == {f"{m} {p}": "islem" for m, p in MONEY_MOVEMENT}


@pytest.mark.parametrize("method,template,bucket", [
    ("GET", "/api/v1/market/catalog", "piyasa"),
    ("GET", "/api/v1/market/quote/{symbol}", "piyasa"),
    ("GET", "/api/v1/market/chart/{symbol}", "piyasa"),
    ("GET", "/api/v1/users", "okuma"),
    ("GET", "/api/v1/users/{user_id}/portfolio", "okuma"),
    ("GET", "/api/v1/users/{user_id}/transactions", "okuma"),
    ("GET", "/api/v1/leaderboard", "okuma"),
    ("GET", "/api/v1/model-karnesi", "okuma"),
    ("GET", "/api/v1/security/logs", "yonetici"),
    ("POST", "/api/v1/admin/kill-switch", "yonetici"),
    ("DELETE", "/api/v1/admin/users/{user_id}/avatar-image", "yonetici"),
])
def test_read_routes_bucket_mapping(method, template, bucket):
    assert _bucket(method, template) == bucket


def test_default_read_limits_are_generous():
    assert settings.rate_limit_piyasa >= 320 and settings.rate_limit_okuma >= 155
    assert settings.rate_limit_login <= 10  # yönetici kovası düşük limitli kalır


@pytest.fixture
def small_limits(monkeypatch):
    """Okuma kovalarını test için küçültür; ara katman aynı liste nesnesini kullanır."""
    original = list(main.RATE_RULES)
    for i, r in enumerate(main.RATE_RULES):
        if r.bucket in ("piyasa", "okuma", "yonetici"):
            main.RATE_RULES[i] = dataclasses.replace(r, limit=3)
    yield
    main.RATE_RULES[:] = original


def _assert_limited(responses):
    codes = [r.status_code for r in responses]
    assert 429 not in codes[:3] and codes[3] == 429, codes
    last = responses[3]
    assert last.json()["detail"] == TOO_MANY and int(last.headers["retry-after"]) >= 1


def test_market_bucket_limits_and_is_independent(client, small_limits):  # noqa: F811
    _assert_limited([client.get("/api/v1/market/quote/NVDA") for _ in range(4)])
    assert client.get("/api/v1/market/catalog").status_code == 429  # aynı kova: tüm /market/*
    assert client.get("/api/v1/leaderboard").status_code == 200     # okuma kovası ayrı
    assert client.get("/api/v1/health").status_code == 200          # istisna


def test_read_bucket_limits_other_gets(client, small_limits):  # noqa: F811
    uid, headers = signup(client, "okuma_kovasi")
    responses = [client.get(f"/api/v1/users/{uid}/portfolio", headers=headers),
                 client.get("/api/v1/leaderboard"),
                 client.get(f"/api/v1/users/{uid}/transactions", headers=headers),
                 client.get("/api/v1/model-karnesi")]
    _assert_limited(responses)
    assert client.get("/api/v1/market/quote/NVDA").status_code == 200


def test_security_logs_use_admin_bucket(client, small_limits):  # noqa: F811
    _assert_limited([client.get("/api/v1/security/logs") for _ in range(3)] + [client.get("/api/v1/security/logs")])
    # Kayıt/giriş kovası etkilenmez
    assert client.post("/api/v1/users", json={"username": "kova_ayri", "password": "Yildiz7Kule"},
                       headers={"Authorization": ""}).status_code == 201
