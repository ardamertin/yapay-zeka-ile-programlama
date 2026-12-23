"""Portföy gizliliği, BIST tam lot kuralı, Lig Lideri koşulu ve avatar denetimi (ağsız)."""
import dataclasses
from decimal import Decimal

import pytest

from backend import main
from backend.services.brokers.paper import PaperBroker
from backend.services.order_service import OrderService
from backend.services.portfolio_db import WHOLE_LOT_RULE, Holding, PortfolioError
from backend.services.risk_engine import RiskLimits
from backend.tests.test_api import NO_AUTH, client, signup  # noqa: F401  (fikstür)
from backend.tests.test_avatar_image import _png_uri
from backend.tests.test_portfolio_db import PW, prices, svc  # noqa: F401  (fikstür)

PRIVATE_KEYS = {
    "balances", "try_balance", "usd_balance", "quantity", "avg_cost", "price", "market_value", "market_value_try",
    "unrealized_pnl", "cash_try", "holdings_try", "equity_try", "equity_usd", "equity_eur", "initial_equity_try", "user",
}


def all_keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in all_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in all_keys(v)}
    return set()


# --------------------------------------------------------------------------- portföy gizliliği
def test_owner_sees_full_portfolio_others_see_public_view(client):  # noqa: F811
    owner, oh = signup(client, "sahip")
    _, vh = signup(client, "ziyaretci")
    client.post(f"/api/v1/users/{owner}/buy", json={"symbol": "THYAO.IS", "quantity": 10}, headers=oh)
    full = client.get(f"/api/v1/users/{owner}/portfolio", headers=oh).json()
    assert full["user"]["balances"]["USD"] == 10000 and full["holdings"][0]["quantity"] == 10
    assert PRIVATE_KEYS - {"try_balance", "usd_balance"} <= all_keys(full)

    r = client.get(f"/api/v1/users/{owner}/portfolio", headers=vh)
    public = r.json()
    assert r.status_code == 200 and not PRIVATE_KEYS & all_keys(public)
    assert set(public) == {"holdings", "totals"} and set(public["totals"]) == {"return_pct"}
    row = public["holdings"][0]
    assert set(row) == {"symbol", "name", "currency", "weight_pct", "unrealized_pnl_pct", "price_stale", "price_as_of"}
    assert row["symbol"] == "THYAO.IS" and row["name"] != "THYAO.IS"
    assert row["weight_pct"] == full["holdings"][0]["weight_pct"]
    assert public["totals"]["return_pct"] == full["totals"]["return_pct"]


def test_user_list_shows_private_fields_only_for_own_row(client):  # noqa: F811
    a, ah = signup(client, "birinci")
    b, bh = signup(client, "ikinci_uye")
    for me, headers in ((a, ah), (b, bh)):
        rows = {u["id"]: u for u in client.get("/api/v1/users", headers=headers).json()}
        assert set(rows) == {a, b}
        assert rows[me]["balances"] == {"TRY": 100000.0, "USD": 10000.0}
        assert rows[me]["has_password"] is True and rows[me]["password_upgrade_required"] is False
        other = rows[a if me == b else b]
        assert set(other) == {"id", "username", "display_name", "created_at", "has_avatar_image"}
        assert not PRIVATE_KEYS & all_keys(other)


def test_copy_and_leaderboard_do_not_depend_on_public_view(client):  # noqa: F811
    leader, lh = signup(client, "lig_bir")
    follower, fh = signup(client, "lig_iki")
    client.post(f"/api/v1/users/{leader}/buy", json={"symbol": "THYAO.IS", "quantity": 100}, headers=lh)
    views = [client.get("/api/v1/leaderboard", headers=h).json()["rankings"] for h in (lh, fh)]
    assert views[0] == views[1] and [r["rank"] for r in views[0]] == [1, 2]
    r = client.post(f"/api/v1/users/{follower}/copy", json={"leader_id": leader}, headers=fh)
    assert r.status_code == 200 and r.json()["executed"][0]["symbol"] == "THYAO.IS"


# --------------------------------------------------------------------------- BIST tam lot
def _give_fractional(svc, uid: int, symbol: str = "THYAO.IS", quantity: str = "10.5") -> None:  # noqa: F811
    """Kuraldan önce açılmış kesirli pozisyon."""
    with svc._write_tx() as session:
        session.add(Holding(user_id=uid, symbol=symbol, currency="TRY", quantity=Decimal(quantity), avg_cost=Decimal("300")))


def test_bist_buy_requires_whole_lots(svc):  # noqa: F811
    uid = svc.create_user("tam_lot", password=PW)["id"]
    for quantity in (0.5, 1.5, 1.0000001):
        with pytest.raises(PortfolioError) as err:
            svc.buy(uid, "THYAO.IS", quantity=quantity)
        assert err.value.message == WHOLE_LOT_RULE and err.value.status_code == 422
    assert svc.get_portfolio(uid)["user"]["balances"]["TRY"] == 100000
    assert svc.buy(uid, "THYAO.IS", quantity=2.0)["quantity"] == 2
    assert svc.buy(uid, "NVDA", quantity=0.5)["quantity"] == 0.5  # BIST dışı kesirli kalır


def test_bist_amount_is_floored_to_whole_lots(svc):  # noqa: F811
    uid = svc.create_user("tutar_lot", password=PW)["id"]
    r = svc.buy(uid, "THYAO.IS", amount=1000)
    assert r["quantity"] == 3 and r["total"] == 900 and r["balances"]["TRY"] == 99100
    with pytest.raises(PortfolioError, match="1 lot THYAO.IS için yeterli değil") as err:
        svc.buy(uid, "THYAO.IS", amount=299.99)
    assert err.value.message.startswith(WHOLE_LOT_RULE)


def test_bist_sell_rules_and_legacy_fractional_position(svc):  # noqa: F811
    uid = svc.create_user("satis_lot", password=PW)["id"]
    _give_fractional(svc, uid)
    with pytest.raises(PortfolioError) as err:
        svc.sell(uid, "THYAO.IS", quantity=0.5)
    assert err.value.message == WHOLE_LOT_RULE
    assert svc.sell(uid, "THYAO.IS", quantity=4)["remaining_quantity"] == 6.5
    assert svc.sell(uid, "THYAO.IS", quantity=6.5)["remaining_quantity"] == 0  # eldekinin tamamı
    _give_fractional(svc, uid)
    assert svc.sell(uid, "THYAO.IS", sell_all=True)["quantity"] == 10.5


def test_order_service_applies_lot_rule_before_broker(svc):  # noqa: F811
    uid = svc.create_user("emir_lot", password=PW)["id"]
    orders = OrderService(svc, PaperBroker(svc), RiskLimits(Decimal("50000"), Decimal("25"), Decimal("10000")))
    with pytest.raises(PortfolioError) as err:
        orders.submit(uid, "THYAO.IS", "AL", quantity=1.5)
    assert err.value.message == WHOLE_LOT_RULE and svc.list_orders(uid)[0]["status"] == "HATA"
    assert orders.price_order(uid, "THYAO.IS", "AL", amount=1000).value_try == 900  # risk gerçek tutarla ölçülür
    _give_fractional(svc, uid)
    with pytest.raises(PortfolioError, match="tam lot"):
        orders.submit(uid, "THYAO.IS", "SAT", quantity=0.5)
    assert orders.submit(uid, "THYAO.IS", "SAT", sell_all=True)["quantity"] == 10.5


def test_fractional_bist_order_returns_turkish_422(client):  # noqa: F811
    uid, headers = signup(client, "kesirli")
    for path, body in (("buy", {}), ("orders", {"side": "AL"})):
        r = client.post(f"/api/v1/users/{uid}/{path}", json={"symbol": "THYAO.IS", "quantity": 0.25, **body}, headers=headers)
        assert r.status_code == 422 and r.json()["detail"] == WHOLE_LOT_RULE


def test_copy_buys_whole_bist_lots(svc):  # noqa: F811
    leader = svc.create_user("kopya_lider", password=PW)["id"]
    follower = svc.create_user("kopya_takip", password=PW)["id"]
    _give_fractional(svc, leader, quantity="33.7")
    svc.buy(leader, "NVDA", quantity=1.25)
    executed = {e["symbol"]: e["quantity"] for e in svc.copy_portfolio(follower, leader)["executed"]}
    assert executed["THYAO.IS"] >= 1 and executed["THYAO.IS"] % 1 == 0
    assert executed["NVDA"] % 1 != 0


# --------------------------------------------------------------------------- Lig Lideri
def test_leader_title_requires_positive_return(svc, prices):  # noqa: F811
    uid = svc.create_user("sifir", password=PW)["id"]
    svc.create_user("diger", password=PW)
    assert [r["title"] for r in svc.leaderboard()] == ["1. Sıra", "İkinci"]  # herkes %0
    svc.buy(uid, "THYAO.IS", quantity=100)
    prices["THYAO.IS"] = (330.0, "TRY")
    svc._invalidate_leaderboard()
    top = svc.leaderboard()[0]
    assert top["user_id"] == uid and top["return_pct"] > 0 and top["title"] == "Lig Lideri"


def test_leader_title_not_given_for_negative_return(svc, prices):  # noqa: F811
    uid = svc.create_user("zararda", password=PW)["id"]
    svc.buy(uid, "THYAO.IS", quantity=100)
    prices["THYAO.IS"] = (200.0, "TRY")
    top = svc.leaderboard()[0]
    assert top["return_pct"] < 0 and top["title"] == "1. Sıra"


def test_default_copy_leader_must_have_positive_return(svc, prices):  # noqa: F811
    leader = svc.create_user("aday", password=PW)["id"]
    follower = svc.create_user("izleyen", password=PW)["id"]
    svc.buy(leader, "THYAO.IS", quantity=100)
    with pytest.raises(PortfolioError, match="getirisi pozitif") as err:
        svc.copy_portfolio(follower)
    assert err.value.status_code == 404
    prices["THYAO.IS"] = (330.0, "TRY")
    svc._invalidate_leaderboard()
    assert svc.copy_portfolio(follower)["leader"]["user_id"] == leader


# --------------------------------------------------------------------------- avatar denetimi
def _avatar_events() -> list[dict]:
    return [e for e in main.app.state.portfolio.security_logs() if e["event"].startswith("AVATAR_")]


def test_avatar_upload_and_delete_are_logged_with_hashed_ip(client):  # noqa: F811
    uid, headers = signup(client, "fotografci")
    url = f"/api/v1/users/{uid}/avatar-image"
    client.delete(url, headers=headers)  # silinecek fotoğraf yok: kayıt oluşmaz
    assert _avatar_events() == []
    assert client.put(url, json={"image": _png_uri()}, headers=headers).status_code == 200
    assert client.delete(url, headers=headers).status_code == 200
    deleted, uploaded = _avatar_events()
    assert (uploaded["event"], deleted["event"]) == ("AVATAR_YUKLENDI", "AVATAR_SILINDI")
    for event in (uploaded, deleted):
        assert event["user_id"] == uid and event["event_label"] != event["event"]
        assert event["ip_hash"] and "testclient" not in str(event)


def test_admin_can_remove_avatar_only_with_token(client, monkeypatch):  # noqa: F811
    uid, headers = signup(client, "uygunsuz")
    client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": _png_uri()}, headers=headers)
    url = f"/api/v1/admin/users/{uid}/avatar-image"
    assert client.delete(url, headers=headers).status_code == 404  # ADMIN_TOKEN tanımsız
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, admin_token="yonetici-anahtari"))
    for wrong in ("yanlis", "yanlış".encode()):
        assert client.delete(url, headers={**headers, "X-Admin-Token": wrong}).status_code == 404
    assert client.get(f"/api/v1/users/{uid}/avatar-image", headers=headers).json()["image"]
    admin = {**NO_AUTH, "X-Admin-Token": "yonetici-anahtari"}
    ok = client.delete(url, headers=admin)
    assert ok.status_code == 200 and "kaldırıldı" in ok.json()["message"] and ok.json()["has_avatar_image"] is False
    assert client.get(f"/api/v1/users/{uid}/avatar-image", headers=headers).json()["image"] is None
    assert _avatar_events()[0]["event"] == "AVATAR_YONETICI_KALDIRDI" and _avatar_events()[0]["user_id"] == uid
    assert client.delete(url, headers=admin).status_code == 404  # kaldırılacak fotoğraf kalmadı
    assert client.delete("/api/v1/admin/users/424242/avatar-image", headers=admin).status_code == 404
