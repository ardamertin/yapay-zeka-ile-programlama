"""Broker altyapısı, emir akışı, otomasyon seviyeleri ve emir denetim kaydı — ağa çıkmaz, sahte fiyatla çalışır."""
from datetime import timedelta
from decimal import Decimal

import pytest

from backend.services.brokers import (
    PaperBroker, TradingConfigError, create_broker, validate_trading_config,
)
from backend.services.brokers.base import Broker, BrokerError, OrderRequest, OrderResult
from backend.services.order_service import OrderRejected, OrderService
from datetime import datetime, timezone

from backend.services.portfolio_db import PortfolioError, PortfolioService, _now, start_of_trading_day
from backend.services.risk_engine import RiskLimits

PW = "Yildiz7Kule"
RATE = 34.0
LIMITS = RiskLimits(Decimal("50000"), Decimal("25"), Decimal("10000"))
AL_DECISION = {"decision": "AL", "summary": "Model AL sinyali verdi; sinyal gücü 70/100 (olasılık değildir)."}
SAT_DECISION = {"decision": "SAT", "summary": "Model SAT sinyali verdi; sinyal gücü 65/100 (olasılık değildir)."}


@pytest.fixture
def prices():
    return {"THYAO.IS": (100.0, "TRY"), "NVDA": (100.0, "USD"), "^GDAXI": (19000.0, "EUR")}


@pytest.fixture
def svc(prices):
    return PortfolioService("sqlite://", lambda s: prices[s], lambda: RATE)


@pytest.fixture
def orders(svc):
    return OrderService(svc, PaperBroker(svc), LIMITS)


@pytest.fixture
def uid(svc):
    return svc.create_user("emirci", password=PW)["id"]


def balance(svc, uid, cur="TRY"):
    return svc.get_user(uid)["balances"][cur]


# ================================================================ işlem modu doğrulaması
def test_demo_with_paper_broker_is_valid():
    validate_trading_config("demo", "paper")


def test_live_without_real_broker_is_refused_in_turkish():
    with pytest.raises(TradingConfigError, match="gerçek broker yok") as err:
        validate_trading_config("live", "paper")
    assert "TRADING_MODE=demo" in str(err.value)


def test_invalid_mode_and_unknown_demo_broker_are_refused():
    with pytest.raises(TradingConfigError, match="Geçersiz TRADING_MODE"):
        validate_trading_config("gercek", "paper")
    with pytest.raises(TradingConfigError, match="yalnızca sanal broker"):
        validate_trading_config("demo", "bilinmeyen")


def test_create_broker_returns_paper_in_demo(svc):
    broker = create_broker("demo", "paper", svc)
    assert isinstance(broker, PaperBroker) and broker.is_live is False and broker.name == "paper"
    with pytest.raises(TradingConfigError):
        create_broker("live", "paper", svc)


# ================================================================ PaperBroker
def test_paper_broker_account_positions_and_fills(svc, uid):
    broker = PaperBroker(svc)
    fill = broker.place_order(OrderRequest(uid, "THYAO.IS", "AL", quantity=Decimal("10"), client_order_id="emir-1"))
    assert fill.status == "GERCEKLESTI" and fill.filled_quantity == Decimal("10") and fill.price == Decimal("100")
    assert broker.account(uid)["balances"]["TRY"] == 99000.0 and broker.account(uid)["is_live"] is False
    assert [p["symbol"] for p in broker.positions(uid)] == ["THYAO.IS"]
    assert broker.order_status(uid, "emir-1") == fill
    sold = broker.place_order(OrderRequest(uid, "THYAO.IS", "SAT", sell_all=True, client_order_id="emir-2"))
    assert sold.filled_quantity == Decimal("10") and broker.positions(uid) == []


def test_paper_broker_does_not_fill_same_client_order_twice(svc, uid):
    broker = PaperBroker(svc)
    req = OrderRequest(uid, "THYAO.IS", "AL", amount=Decimal("1000"), client_order_id="emir-tekrar")
    assert broker.place_order(req) == broker.place_order(req)
    assert balance(svc, uid) == 99000.0


def test_paper_broker_errors_are_turkish(svc, uid):
    broker = PaperBroker(svc)
    with pytest.raises(BrokerError, match="Yetersiz TRY bakiyesi"):
        broker.place_order(OrderRequest(uid, "THYAO.IS", "AL", amount=Decimal("1000000")))
    with pytest.raises(BrokerError, match="AL, SAT"):
        broker.place_order(OrderRequest(uid, "THYAO.IS", "TUT", amount=Decimal("1")))
    broker.place_order(OrderRequest(uid, "THYAO.IS", "AL", amount=Decimal("100"), client_order_id="emir-9"))
    with pytest.raises(BrokerError, match="iptal edilemez") as err:
        broker.cancel_order(uid, "emir-9")
    assert err.value.status_code == 409
    with pytest.raises(BrokerError, match="bulunamadı"):
        broker.order_status(uid + 1, "emir-9")  # başkasının emri görünmez


# ================================================================ portfolio_db yardımcıları
def test_automation_level_defaults_and_validation(svc, uid):
    assert svc.automation_level(uid) == "oneri"
    assert svc.set_automation_level(uid, "onayli") == "onayli" and svc.automation_level(uid) == "onayli"
    with pytest.raises(PortfolioError, match="Geçersiz otomasyon seviyesi"):
        svc.set_automation_level(uid, "tam")
    with pytest.raises(PortfolioError, match="Kullanıcı bulunamadı"):
        svc.automation_level(999)


def test_user_and_global_kill_switch_persist(svc, uid):
    assert svc.user_kill_switch(uid) is False and svc.global_kill_switch() is False
    svc.set_user_kill_switch(uid, True)
    svc.set_global_kill_switch(True)
    assert svc.user_kill_switch(uid) is True and svc.global_kill_switch() is True
    svc.set_global_kill_switch(False)
    assert svc.global_kill_switch() is False


def test_realized_pnl_since_converts_usd_and_respects_window(svc, uid, prices):
    svc.buy(uid, "THYAO.IS", quantity=10)
    svc.buy(uid, "NVDA", quantity=1)
    prices["THYAO.IS"] = (80.0, "TRY")
    prices["NVDA"] = (90.0, "USD")
    svc.sell(uid, "THYAO.IS", sell_all=True)   # -200 TRY
    svc.sell(uid, "NVDA", sell_all=True)       # -10 USD × 34 = -340 TRY
    assert svc.realized_pnl_since(uid) == Decimal("-540.00")
    assert svc.realized_pnl_since(uid, _now() + timedelta(seconds=5)) == Decimal("0")


def test_trading_day_starts_at_midnight_turkey_time():
    # 22:30 UTC = ertesi gün 01:30 TR → gün başlangıcı 21:00 UTC
    assert start_of_trading_day(datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)) == datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc)
    # 20:00 UTC = 23:00 TR → gün başlangıcı bir önceki gün 21:00 UTC
    assert start_of_trading_day(datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)) == datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)


def test_holding_quantity_quote_and_rate(svc, uid):
    assert svc.holding_quantity(uid, "THYAO.IS") == 0
    svc.buy(uid, "THYAO.IS", quantity=3)
    assert svc.holding_quantity(uid, "THYAO.IS") == Decimal("3")
    assert svc.quote("NVDA") == (Decimal("100"), "USD") and svc.usdtry() == Decimal("34.0")


def test_order_audit_record_update_get_list(svc, uid):
    other = svc.create_user("baskasi", password=PW)["id"]
    oid = svc.record_order(user_id=uid, source="kullanici", automation_level="oneri", broker="paper", symbol="THYAO.IS",
                           side="AL", amount=Decimal("100"), status="ISLENIYOR", reason="Test", ip="10.0.0.1")
    svc.update_order(oid, status="GERCEKLESTI", result_message="Tamam", filled_quantity=Decimal("1"))
    row = svc.get_order(uid, oid)
    assert row["status"] == "GERCEKLESTI" and row["status_label"] == "Gerçekleşti" and row["filled_quantity"] == 1.0
    assert row["amount"] == 100.0 and row["reason"] == "Test"
    assert [o["id"] for o in svc.list_orders(uid)] == [oid]
    assert svc.list_orders(uid, status="IPTAL") == []
    with pytest.raises(PortfolioError, match="bulunamadı"):
        svc.get_order(other, oid)  # emir kaydı yalnızca sahibine açık
    with pytest.raises(PortfolioError, match="bulunamadı"):
        svc.update_order(12345, status="IPTAL")


def test_new_user_columns_are_migrated_on_old_database(tmp_path, prices):
    from sqlalchemy import create_engine, inspect, text
    url = f"sqlite:///{(tmp_path / 'eski.db').as_posix()}"
    engine = create_engine(url)
    with engine.begin() as conn:  # yeni sütunlar ve emir tabloları olmayan eski şema
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50), display_name VARCHAR(100), "
                          "try_balance NUMERIC(20,2), usd_balance NUMERIC(20,2), created_at DATETIME)"))
    engine.dispose()
    svc = PortfolioService(url, lambda s: prices[s], lambda: RATE)
    columns = {c["name"] for c in inspect(svc.engine).get_columns("users")}
    assert {"automation_level", "kill_switch", "pin_hash", "credential_kind"} <= columns
    assert {"order_audit", "system_flags"} <= set(inspect(svc.engine).get_table_names())
    svc.engine.dispose()


# ================================================================ kullanıcı emirleri
def test_submit_executes_and_audits(svc, orders, uid):
    result = orders.submit(uid, "THYAO.IS", "AL", amount=1000, reason="Deneme alışı", ip="1.2.3.4")
    assert result["quantity"] == 10.0 and result["risk"]["approved"] is True
    row = svc.get_order(uid, result["order_id"])
    assert row["status"] == "GERCEKLESTI" and row["source"] == "kullanici" and row["risk_approved"] is True
    assert row["value_try"] == 1000.0 and row["broker"] == "paper" and row["reason"] == "Deneme alışı"
    assert balance(svc, uid) == 99000.0


def test_submit_usd_order_value_is_converted_to_try(orders, uid):
    priced = orders.price_order(uid, "NVDA", "AL", quantity=2)
    assert priced.value_try == Decimal("6800.00") and priced.currency == "USD"


def test_rejected_order_is_audited_and_moves_no_money(svc, orders, uid):
    with pytest.raises(OrderRejected, match="tek emir üst limitini") as err:
        orders.submit(uid, "THYAO.IS", "AL", amount=60000)
    assert err.value.status_code == 422
    row = svc.get_order(uid, err.value.order_id)
    assert row["status"] == "REDDEDILDI" and row["risk_approved"] is False and "60.000,00 TL" in row["risk_summary"]
    assert balance(svc, uid) == 100000.0


def test_invalid_order_input_is_audited_as_error(svc, orders, uid):
    with pytest.raises(PortfolioError, match="bulunmuyor"):
        orders.submit(uid, "THYAO.IS", "SAT", quantity=1)
    with pytest.raises(PortfolioError, match="yalnızca biri"):
        orders.submit(uid, "THYAO.IS", "AL", quantity=1, amount=100)
    with pytest.raises(PortfolioError, match="tutarla değil"):
        orders.submit(uid, "THYAO.IS", "SAT", amount=100)
    with pytest.raises(PortfolioError, match="yalnızca satış"):
        orders.price_order(uid, "THYAO.IS", "AL", amount=100, sell_all=True)
    with pytest.raises(PortfolioError, match="AL, SAT"):
        orders.price_order(uid, "THYAO.IS", "TUT", amount=100)
    assert [o["status"] for o in svc.list_orders(uid)] == ["HATA", "HATA", "HATA"]


def test_daily_loss_blocks_buys_but_not_sells(svc, orders, uid, prices):
    orders.submit(uid, "THYAO.IS", "AL", amount=40000)
    orders.submit(uid, "NVDA", "AL", quantity=10)
    prices["THYAO.IS"] = (70.0, "TRY")
    orders.submit(uid, "THYAO.IS", "SAT", sell_all=True)  # -12.000 TL gerçekleşen zarar
    with pytest.raises(OrderRejected, match="günlük zarar sınırını"):
        orders.submit(uid, "THYAO.IS", "AL", amount=100)
    assert orders.submit(uid, "NVDA", "SAT", quantity=1)["risk"]["approved"] is True


def test_user_kill_switch_stops_every_order(svc, orders, uid):
    orders.submit(uid, "THYAO.IS", "AL", amount=1000)
    svc.set_user_kill_switch(uid, True)
    for side, kwargs in (("AL", {"amount": 100}), ("SAT", {"quantity": 1})):
        with pytest.raises(OrderRejected, match="acil durdurma etkin"):
            orders.submit(uid, "THYAO.IS", side, **kwargs)
    svc.set_user_kill_switch(uid, False)
    assert orders.submit(uid, "THYAO.IS", "SAT", quantity=1)["order_id"]


def test_global_kill_switch_stops_every_user(svc, orders, uid):
    svc.set_global_kill_switch(True)
    with pytest.raises(OrderRejected, match="Platform genelinde"):
        orders.submit(uid, "THYAO.IS", "AL", amount=100)


def test_position_limit_uses_current_portfolio(orders, uid):
    # Başlangıç varlığı 100.000 TL + 10.000 USD × 34 = 440.000 TL → %25 = 110.000 TL
    orders.submit(uid, "THYAO.IS", "AL", amount=50000)
    orders.submit(uid, "THYAO.IS", "AL", amount=50000)
    with pytest.raises(OrderRejected, match="portföyünüzün"):
        orders.submit(uid, "THYAO.IS", "AL", amount=10000.01)
    at_limit = orders.price_order(uid, "THYAO.IS", "AL", amount=10000)  # tam %25 (nakit bittiği için yalnızca değerlendirilir)
    assert orders.assess(uid, at_limit).approved


def test_broker_failure_is_audited_as_error(svc, orders, uid):
    orders.limits = RiskLimits(Decimal("1000000"), Decimal("100"), Decimal("10000"))
    with pytest.raises(PortfolioError, match="Yetersiz TRY"):
        orders.submit(uid, "THYAO.IS", "AL", amount=200000)
    assert svc.list_orders(uid)[0]["status"] == "HATA"


# ================================================================ otomasyon seviyeleri (yapay zekâ emirleri)
def test_oneri_level_only_records_a_proposal(svc, orders, uid):
    result = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert result["status"] == "ONERI" and result["automation_level"] == "oneri" and result["risk"]["approved"]
    assert balance(svc, uid) == 100000.0
    row = svc.get_order(uid, result["order_id"])
    assert row["source"] == "yapay_zeka" and row["reason"] == AL_DECISION["summary"]


def test_onayli_level_prepares_order_and_user_approves(svc, orders, uid):
    svc.set_automation_level(uid, "onayli")
    result = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert result["status"] == "ONAY_BEKLIYOR" and balance(svc, uid) == 100000.0
    approved = orders.approve(uid, result["order_id"])
    assert approved["quantity"] == 10.0 and svc.get_order(uid, result["order_id"])["status"] == "GERCEKLESTI"
    with pytest.raises(PortfolioError, match="Yalnızca onay bekleyen") as err:
        orders.approve(uid, result["order_id"])
    assert err.value.status_code == 409


def test_onayli_order_is_rechecked_at_approval(svc, orders, uid):
    svc.set_automation_level(uid, "onayli")
    pending = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    svc.set_user_kill_switch(uid, True)
    with pytest.raises(OrderRejected, match="onay anındaki"):
        orders.approve(uid, pending["order_id"])
    assert svc.get_order(uid, pending["order_id"])["status"] == "REDDEDILDI"
    assert balance(svc, uid) == 100000.0


def test_onayli_order_can_be_cancelled_but_filled_cannot(svc, orders, uid):
    svc.set_automation_level(uid, "onayli")
    pending = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert "iptal edildi" in orders.cancel(uid, pending["order_id"])["message"]
    assert svc.get_order(uid, pending["order_id"])["status"] == "IPTAL"
    with pytest.raises(PortfolioError, match="iptal edilemez"):
        orders.cancel(uid, pending["order_id"])
    filled = orders.submit(uid, "THYAO.IS", "AL", amount=100)
    with pytest.raises(PortfolioError, match="zaten gerçekleşti"):
        orders.cancel(uid, filled["order_id"])


def test_onayli_rejected_by_risk_is_not_left_pending(svc, orders, uid):
    svc.set_automation_level(uid, "onayli")
    result = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=60000)
    assert result["status"] == "REDDEDILDI" and "tek emir" in result["message"]


def test_otomatik_level_executes_on_paper_broker(svc, orders, uid):
    svc.set_automation_level(uid, "otomatik")
    result = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert result["status"] == "GERCEKLESTI" and result["fill"]["quantity"] == 10.0
    sold = orders.ai_order(uid, "THYAO.IS", SAT_DECISION)  # lot verilmezse SAT kararı pozisyonu kapatır
    assert sold["status"] == "GERCEKLESTI" and svc.holding_quantity(uid, "THYAO.IS") == 0


def test_otomatik_level_still_respects_risk_engine(svc, orders, uid):
    svc.set_automation_level(uid, "otomatik")
    svc.set_user_kill_switch(uid, True)
    result = orders.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert result["status"] == "REDDEDILDI" and balance(svc, uid) == 100000.0


class _FakeLiveBroker(Broker):
    name = "sahte_canli"
    is_live = True

    def account(self, user_id): return {}
    def positions(self, user_id): return []
    def place_order(self, order): raise AssertionError("gerçek broker'a emir gitmemeli")
    def cancel_order(self, user_id, order_id): raise AssertionError
    def order_status(self, user_id, order_id): raise AssertionError


def test_otomatik_level_is_refused_on_non_paper_broker(svc, uid):
    svc.set_automation_level(uid, "otomatik")
    live = OrderService(svc, _FakeLiveBroker(), LIMITS)
    with pytest.raises(PortfolioError, match="yalnızca sanal broker") as err:
        live.ai_order(uid, "THYAO.IS", AL_DECISION, amount=1000)
    assert err.value.status_code == 409


def test_tut_decision_and_unusable_ai_orders(svc, orders, uid):
    tut = orders.ai_order(uid, "THYAO.IS", {"decision": "TUT", "summary": "Bekle"})
    assert tut["status"] == "ONERI" and svc.get_order(uid, tut["order_id"])["side"] == "TUT"
    no_amount = orders.ai_order(uid, "THYAO.IS", AL_DECISION)
    assert no_amount["status"] == "HATA" and "lot miktarı veya tutar" in no_amount["message"]
    no_holding = orders.ai_order(uid, "THYAO.IS", SAT_DECISION)
    assert no_holding["status"] == "HATA" and "bulunmuyor" in no_holding["message"]


# ================================================================ portföy kopyalama kapısı
def test_bulk_guard_and_record(svc, orders, uid):
    orders.guard_bulk(uid)
    oid = orders.record_bulk(uid, {"message": "Kopyalandı", "leader": {"username": "lider"}, "executed": [{}, {}]})
    row = svc.get_order(uid, oid)
    assert row["source"] == "kopyalama" and row["status"] == "GERCEKLESTI" and "lider (2 varlık)" in row["reason"]
    svc.set_user_kill_switch(uid, True)
    with pytest.raises(OrderRejected, match="Portföy kopyalama"):
        orders.guard_bulk(uid)
    assert svc.list_orders(uid, status="REDDEDILDI")[0]["symbol"] == "PORTFOY"


def test_order_result_dataclass_is_immutable():
    result = OrderResult("x", "GERCEKLESTI", "A", "AL", Decimal(1), Decimal(1), "TRY", "tamam")
    with pytest.raises(Exception):
        result.status = "IPTAL"  # type: ignore[misc]
