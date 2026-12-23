"""Emir uç noktaları: yetkili oturum, hız sınırı, risk reddi, otomasyon seviyeleri, acil durdurma ve açılış doğrulaması."""
import dataclasses

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.core.config import DISCLAIMER
from backend.services.brokers import TradingConfigError
from backend.tests.test_api import NO_AUTH, client, signup  # noqa: F401  (client: pytest fixture)


def test_order_endpoints_require_own_session(client):
    uid, headers = signup(client, "emir_sahibi")
    _, other = signup(client, "yabanci")
    body = {"symbol": "THYAO.IS", "side": "AL", "amount": 1000}
    assert client.post(f"/api/v1/users/{uid}/orders", json=body, headers=NO_AUTH).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/orders", json=body, headers=other).status_code == 401
    assert client.get(f"/api/v1/users/{uid}/orders", headers=other).status_code == 401
    assert client.get(f"/api/v1/users/{uid}/trading-settings", headers=other).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/kill-switch", json={"active": True}, headers=other).status_code == 401
    assert client.post(f"/api/v1/users/{uid}/orders", json=body, headers=headers).status_code == 200


def test_place_list_and_get_order(client):
    uid, headers = signup(client, "emir_akisi")
    r = client.post(f"/api/v1/users/{uid}/orders",
                    json={"symbol": "thyao.is", "side": "AL", "amount": 3000, "reason": "Uzun vade"}, headers=headers)
    assert r.status_code == 200, r.json()
    order_id = r.json()["order_id"]
    listed = client.get(f"/api/v1/users/{uid}/orders", headers=headers).json()
    assert listed["count"] == 1 and listed["orders"][0]["symbol"] == "THYAO.IS"
    one = client.get(f"/api/v1/users/{uid}/orders/{order_id}", headers=headers).json()
    assert one["status"] == "GERCEKLESTI" and one["reason"] == "Uzun vade" and one["risk_approved"] is True
    bad = client.get(f"/api/v1/users/{uid}/orders?status=YOK", headers=headers)
    assert bad.status_code == 422 and "Geçersiz emir durumu" in bad.json()["detail"]


def test_order_body_is_validated_in_turkish(client):
    uid, headers = signup(client, "dogrulama")
    r = client.post(f"/api/v1/users/{uid}/orders", json={"symbol": "THYAO.IS", "side": "TUT", "amount": 1}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"] == "İstek doğrulanamadı."
    r = client.post(f"/api/v1/users/{uid}/orders",
                    json={"symbol": "THYAO.IS", "side": "AL", "amount": 1, "reason": "<script>"}, headers=headers)
    assert r.status_code == 422


def test_legacy_buy_endpoint_now_passes_risk_engine(client):
    uid, headers = signup(client, "risk_buy")
    r = client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "amount": 150_000}, headers=headers)
    assert r.status_code == 422 and "risk kontrolünden geçemedi" in r.json()["detail"]
    rejected = client.get(f"/api/v1/users/{uid}/orders?status=REDDEDILDI", headers=headers).json()
    assert rejected["count"] == 1


def test_kill_switch_endpoint_blocks_buy_sell_and_copy(client):
    leader, lh = signup(client, "lider_ks")
    client.post(f"/api/v1/users/{leader}/buy", json={"symbol": "THYAO.IS", "amount": 1000}, headers=lh)
    uid, headers = signup(client, "durdur")
    client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers)
    r = client.post(f"/api/v1/users/{uid}/kill-switch", json={"active": True}, headers=headers)
    assert r.status_code == 200 and r.json()["kill_switch"] is True and "etkinleştirildi" in r.json()["message"]
    assert client.get(f"/api/v1/users/{uid}/trading-settings", headers=headers).json()["kill_switch"] is True
    for path, body in (("buy", {"symbol": "THYAO.IS", "amount": 1000}), ("sell", {"symbol": "THYAO.IS", "sell_all": True}),
                       ("copy", {"leader_id": leader})):
        r = client.post(f"/api/v1/users/{uid}/{path}", json=body, headers=headers)
        assert r.status_code == 422 and "acil durdurma etkin" in r.json()["detail"], path
    client.post(f"/api/v1/users/{uid}/kill-switch", json={"active": False}, headers=headers)
    assert client.post(f"/api/v1/users/{uid}/copy", json={"leader_id": leader}, headers=headers).status_code == 200


def test_trading_settings_and_automation_levels(client):
    uid, headers = signup(client, "otomasyon")
    s = client.get(f"/api/v1/users/{uid}/trading-settings", headers=headers).json()
    assert s["trading_mode"] == "demo" and s["broker"] == "paper" and s["is_live"] is False
    assert s["automation_level"] == "oneri" and s["automation_label"] == "Yalnızca öneri"
    assert set(s["automation_levels"]) == {"oneri", "onayli", "otomatik"} and s["limits"]["max_position_pct"] > 0
    r = client.post(f"/api/v1/users/{uid}/automation", json={"level": "onayli"}, headers=headers)
    assert r.status_code == 200 and "Onaylı emir" in r.json()["message"]
    assert client.post(f"/api/v1/users/{uid}/automation", json={"level": "tam"}, headers=headers).status_code == 422


def test_ai_order_respects_level_and_keeps_disclaimer(client, monkeypatch):
    uid, headers = signup(client, "yapay_emir")
    decision = {"decision": "AL", "decision_label": "AL", "confidence_pct": 70.0, "summary": "Model AL sinyali verdi; sinyal gücü 70/100 (olasılık değildir)."}
    monkeypatch.setattr(main, "_explain", lambda sym: decision)
    url = f"/api/v1/users/{uid}/ai-order"

    proposal = client.post(url, json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers).json()
    assert proposal["status"] == "ONERI" and proposal["disclaimer"] == DISCLAIMER and proposal["summary"]

    client.post(f"/api/v1/users/{uid}/automation", json={"level": "onayli"}, headers=headers)
    pending = client.post(url, json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers).json()
    assert pending["status"] == "ONAY_BEKLIYOR" and pending["disclaimer"] == DISCLAIMER
    approved = client.post(f"/api/v1/users/{uid}/orders/{pending['order_id']}/approve", headers=headers)
    assert approved.status_code == 200 and approved.json()["quantity"] > 0
    again = client.post(f"/api/v1/users/{uid}/orders/{pending['order_id']}/approve", headers=headers)
    assert again.status_code == 409 and "onay bekleyen" in again.json()["detail"]

    second = client.post(url, json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers).json()
    assert client.post(f"/api/v1/users/{uid}/orders/{second['order_id']}/cancel", headers=headers).status_code == 200

    client.post(f"/api/v1/users/{uid}/automation", json={"level": "otomatik"}, headers=headers)
    auto = client.post(url, json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers).json()
    assert auto["status"] == "GERCEKLESTI" and auto["disclaimer"] == DISCLAIMER
    statuses = [o["status"] for o in client.get(f"/api/v1/users/{uid}/orders", headers=headers).json()["orders"]]
    assert statuses == ["GERCEKLESTI", "IPTAL", "GERCEKLESTI", "ONERI"]


def test_ai_order_uses_real_explain_offline(client):
    uid, headers = signup(client, "gercek_xai")
    r = client.post(f"/api/v1/users/{uid}/ai-order", json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers)
    assert r.status_code == 200 and r.json()["decision"] in ("AL", "SAT", "TUT") and r.json()["disclaimer"] == DISCLAIMER


def test_admin_kill_switch_requires_token_and_halts_platform(client, monkeypatch):
    uid, headers = signup(client, "platform")
    assert client.post("/api/v1/admin/kill-switch", json={"active": True}, headers=NO_AUTH).status_code == 404
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, admin_token="yonetici-anahtari"))
    wrong = client.post("/api/v1/admin/kill-switch", json={"active": True}, headers={**NO_AUTH, "X-Admin-Token": "yanlis"})
    assert wrong.status_code == 404
    ok = client.post("/api/v1/admin/kill-switch", json={"active": True},
                     headers={**NO_AUTH, "X-Admin-Token": "yonetici-anahtari"})
    assert ok.status_code == 200 and ok.json()["global_kill_switch"] is True
    r = client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "amount": 1000}, headers=headers)
    assert r.status_code == 422 and "Platform genelinde" in r.json()["detail"]
    assert any(e["event"] == "ACIL_DURDURMA" for e in main.app.state.portfolio.security_logs())


def test_order_endpoints_are_rate_limited(client, monkeypatch):
    uid, headers = signup(client, "hizli_emir")
    codes = [client.post(f"/api/v1/users/{uid}/orders", json={"symbol": "THYAO.IS", "side": "SAT", "quantity": 1},
                         headers=headers).status_code for _ in range(main.settings.rate_limit_trade + 1)]
    assert codes[-1] == 429 and 429 not in codes[:-1]


def test_public_config_exposes_trading_mode(client):
    assert client.get("/api/v1/config", headers=NO_AUTH).json()["trading_mode"] == "demo"


def test_app_refuses_to_start_in_live_mode_without_real_broker(monkeypatch):
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, trading_mode="live"))
    main.app.state.portfolio = main.create_portfolio_service("sqlite://")
    try:
        with pytest.raises(TradingConfigError, match="gerçek broker yok"):
            with TestClient(main.app):
                pass
    finally:
        del main.app.state.portfolio
