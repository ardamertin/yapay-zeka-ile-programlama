"""Risk kontrolü bakiye kilidinin içinde: aynı anda gelen emirler limitleri birlikte aşamaz.

Testler SQLite (süreç içi yazma kilidi) ve PostgreSQL (iki ayrı servis örneği, satır kilidi) ile çalışır; PostgreSQL için
`TEST_POSTGRES_URL` gerekir. Yarış belirlenimcidir: emirler ön risk kontrolünü geçtikten sonra broker'ın önünde bekletilir."""
import threading
from decimal import Decimal

import pytest

from backend.services.brokers import PaperBroker
from backend.services.order_service import OrderRejected, OrderService
from backend.services.portfolio_db import PortfolioService
from backend.services.risk_engine import RiskLimits
from backend.tests.test_api import PW
from backend.tests.test_postgresql_kilit import ADMIN_URL, services  # noqa: F401 (fixture)
from backend.tests.test_zero_trust import PRICES, run_parallel

# Başlangıç varlığı 100.000 TL + 10.000 USD × 34 = 440.000 TL → %10 = 44.000 TL
LIMITS = RiskLimits(max_order_try=Decimal("50000"), max_position_pct=Decimal("10"), max_daily_loss_try=Decimal("1000"))


class GatedBroker(PaperBroker):
    """Ön risk kontrolü ile gerçekleşme arasına girer."""
    before = None

    def place_order(self, order):
        if self.before is not None:
            self.before()
        return super().place_order(order)


@pytest.fixture(params=["sqlite", "postgresql"])
def desks(request, tmp_path, monkeypatch):
    """İki emir servisi: PostgreSQL'de ayrı süreçler gibi iki portföy servisi, SQLite'ta tek süreç kilidi."""
    for symbol, price in {"THYAO.IS": (100.0, "TRY"), "NVDA": (100.0, "USD")}.items():
        monkeypatch.setitem(PRICES, symbol, price)
    if request.param == "postgresql":
        if not ADMIN_URL:
            pytest.skip("TEST_POSTGRES_URL tanımlı değil (PostgreSQL gerekir)")
        pair = request.getfixturevalue("services")
    else:
        svc = PortfolioService(f"sqlite:///{(tmp_path / 'risk.db').as_posix()}", lambda s: PRICES[s], lambda: 34.0)
        request.addfinalizer(svc.engine.dispose)
        pair = [svc, svc]
    return [OrderService(svc, GatedBroker(svc), LIMITS) for svc in pair]


def new_user(desk, name="yarisci"):
    return desk.portfolio.create_user(name, password=PW)["id"]


def test_two_simultaneous_orders_cannot_exceed_position_limit(desks):
    """Her biri tek başına geçerli (30.000 TL) iki emir birlikte 44.000 TL sınırını aşar: yalnızca biri gerçekleşir."""
    svc = desks[0].portfolio
    uid = new_user(desks[0])
    gate = threading.Barrier(2, timeout=10)  # iki emir de ön kontrolü geçmeden hiçbiri broker'a ulaşmaz
    for desk in desks:
        desk.broker.before = gate.wait
    ok, errors = run_parallel(lambda i: desks[i].submit(uid, "THYAO.IS", "AL", amount=30_000), n=2)
    assert svc.holding_quantity(uid, "THYAO.IS") == 300
    assert len(ok) == 1 and len(errors) == 1
    assert isinstance(errors[0], OrderRejected) and errors[0].status_code == 422
    assert "en yüksek pay" in errors[0].message
    assert svc.get_user(uid)["balances"]["TRY"] == 70_000
    assert len(svc.transactions(uid)) == 1
    rejected = svc.get_order(uid, errors[0].order_id)
    assert rejected["status"] == "REDDEDILDI" and rejected["risk_approved"] is False
    assert rejected["risk_summary"] == rejected["result_message"] == errors[0].risk.summary
    assert svc.get_order(uid, ok[0]["order_id"])["status"] == "GERCEKLESTI"


def test_many_parallel_orders_stop_exactly_at_limit(desks):
    uid = new_user(desks[0])
    ok, errors = run_parallel(lambda i: desks[i % 2].submit(uid, "THYAO.IS", "AL", amount=11_000), n=10)
    assert len(ok) == 4 and all(isinstance(e, OrderRejected) for e in errors)  # 4 × 11.000 = tam 44.000 TL
    assert desks[0].portfolio.holding_quantity(uid, "THYAO.IS") == 440


def test_loss_realized_after_precheck_blocks_buy(desks):
    first, second = desks
    uid = new_user(first)
    first.submit(uid, "THYAO.IS", "AL", quantity=100)

    def lose():
        first.broker.before = None
        PRICES["THYAO.IS"] = (80.0, "TRY")
        second.portfolio.sell(uid, "THYAO.IS", sell_all=True)  # -2.000 TL

    first.broker.before = lose
    with pytest.raises(OrderRejected, match="günlük zarar sınırını"):
        first.submit(uid, "NVDA", "AL", quantity=1)
    assert first.portfolio.holding_quantity(uid, "NVDA") == 0


@pytest.mark.parametrize("scope", ["hesap", "platform"])
@pytest.mark.parametrize("side", ["AL", "SAT"])
def test_kill_switch_after_precheck_stops_order(desks, scope, side):
    first, second = desks
    uid = new_user(first)
    first.submit(uid, "THYAO.IS", "AL", quantity=10)
    first.broker.before = lambda: (second.portfolio.set_user_kill_switch(uid, True) if scope == "hesap"
                                   else second.portfolio.set_global_kill_switch(True))
    with pytest.raises(OrderRejected, match="acil durdurma"):
        first.submit(uid, "THYAO.IS", side, quantity=5)
    assert first.portfolio.holding_quantity(uid, "THYAO.IS") == 10


def test_order_limit_uses_execution_price(desks):
    desk = desks[0]
    uid = new_user(desk)
    desk.broker.before = lambda: PRICES.update({"NVDA": (200.0, "USD")})
    with pytest.raises(OrderRejected, match="tek emir üst limitini"):
        desk.submit(uid, "NVDA", "AL", quantity=10)  # 34.000 TL → gerçekleşme anında 68.000 TL
    assert desk.portfolio.transactions(uid) == []


def test_approval_and_automatic_order_are_checked_inside_lock(desks):
    first, second = desks
    svc = first.portfolio
    uid = new_user(first)
    signal = {"decision": "AL", "summary": "Test sinyali"}
    svc.set_automation_level(uid, "onayli")
    pending = first.ai_order(uid, "THYAO.IS", signal, amount=30_000)["order_id"]

    def fill_position():
        first.broker.before = None
        second.portfolio.buy(uid, "THYAO.IS", amount=30_000)

    first.broker.before = fill_position
    with pytest.raises(OrderRejected, match="onay anındaki"):
        first.approve(uid, pending)
    assert svc.get_order(uid, pending)["status"] == "REDDEDILDI"

    svc.set_automation_level(uid, "otomatik")
    first.broker.before = lambda: second.portfolio.buy(uid, "THYAO.IS", amount=10_000)
    result = first.ai_order(uid, "THYAO.IS", signal, amount=10_000)
    assert result["status"] == "REDDEDILDI" and result["risk"]["approved"] is False
    assert svc.get_order(uid, result["order_id"])["status"] == "REDDEDILDI"
    assert svc.holding_quantity(uid, "THYAO.IS") == 400


@pytest.mark.parametrize("scope", ["hesap", "platform"])
def test_copy_gate_is_checked_inside_lock(desks, scope):
    first, second = desks
    svc = first.portfolio
    leader, uid = new_user(first, "lider"), new_user(first)
    svc.buy(leader, "THYAO.IS", quantity=100)
    original = svc._order_rate

    def stop_then_rate():  # kapı geçildikten sonra, kilitten önce acil durdurma açılır
        if scope == "hesap":
            second.portfolio.set_user_kill_switch(uid, True)
        else:
            second.portfolio.set_global_kill_switch(True)
        return original()

    svc._order_rate = stop_then_rate
    with pytest.raises(OrderRejected, match="Portföy kopyalama risk kontrolünden"):
        first.copy_portfolio(uid, leader)
    assert svc.transactions(uid) == [] and svc.list_orders(uid)[0]["status"] == "REDDEDILDI"


def test_locked_check_makes_no_price_call(desks):
    """Kilit tutulurken fiyat/kur sağlayıcısına gidilmez; sonradan eklenen sembol maliyetiyle değerlenir."""
    svc = desks[0].portfolio
    uid = new_user(desks[0])
    svc.buy(uid, "THYAO.IS", quantity=100)
    quotes = svc.risk_quotes(uid, "THYAO.IS")
    svc.buy(uid, "NVDA", quantity=10)

    def no_network(*_):
        raise AssertionError("kilit içinde fiyat çağrısı")

    svc.price_provider = svc.fx_provider = no_network
    with svc._write_tx() as session:
        svc._locked_user(session, uid)
        state = svc.risk_state(uid, "THYAO.IS", quotes, session)
    assert state["equity_try"] == 440_000 and state["position_value_try"] == 10_000


def test_replayed_order_is_not_filled_twice(desks):
    """Broker aynı emri ikinci kez alırsa kayıtlı sonucu döner; risk sonucu ön değerlendirmedir."""
    desk = desks[0]
    uid = new_user(desk)
    order = desk.price_order(uid, "THYAO.IS", "AL", amount=10_000)
    risk = desk.assess(uid, order)
    order_id = desk.submit(uid, "THYAO.IS", "AL", amount=10_000)["order_id"]
    fill, result = desk._execute(uid, order_id, order, risk, None)
    assert result is risk and fill["quantity"] == 100
    assert desk.portfolio.holding_quantity(uid, "THYAO.IS") == 100
