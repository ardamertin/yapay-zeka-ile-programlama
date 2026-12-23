import dataclasses

import numpy as np
import pytest

from execution.broker_adapter import (
    BaseBrokerAdapter,
    MidasWebhookAdapter,
    Order,
    OrderStatus,
    PaperBrokerAdapter,
)
from execution.paper_trader import PaperTrader


@pytest.fixture
def trader(tmp_path):
    return PaperTrader(db_path=tmp_path / "portfolio.db", commission=0.001, slippage=0.0)


def test_initial_state_and_persistence(tmp_path):
    t = PaperTrader(db_path=tmp_path / "p.db")
    assert t.cash == 100_000
    t.buy("THYAO.IS", 100.0, quantity=10)
    assert PaperTrader(db_path=tmp_path / "p.db").get_position("THYAO.IS")["quantity"] == 10


def test_buy_sell_pnl_and_history(trader):
    trader.buy("THYAO.IS", 100.0, quantity=100)
    assert np.isclose(trader.cash, 100_000 - 100 * 100 * 1.001)
    pos = trader.get_position("THYAO.IS")
    assert np.isclose(pos["stop_loss"], 97.0) and np.isclose(pos["take_profit"], 107.0)
    s = trader.sell("THYAO.IS", 110.0)
    assert np.isclose(s.realized_pnl, 100 * 110 * 0.999 - 100 * 100 * 1.001)
    hist = trader.trade_history()
    assert list(hist["side"]) == ["BUY", "SELL"] and trader.get_position("THYAO.IS") is None
    assert trader.buy("THYAO.IS", 100.0, quantity=10_000) is None  # yetersiz bakiye


def test_stop_loss_and_take_profit(trader):
    trader.buy("A.IS", 100.0, quantity=10)
    assert trader.check_risk_exits("A.IS", 99.0, high=100.5, low=98.0) is None
    t = trader.check_risk_exits("A.IS", 97.5, high=99.0, low=96.5)
    assert t.reason.startswith("Stop-Loss") and np.isclose(t.price, 97.0)
    trader.buy("B.IS", 50.0, quantity=10)
    assert trader.check_risk_exits("B.IS", 54.0).reason.startswith("Take-Profit")


def _scenario(forecast, anomaly, pred, is_anom):
    """Hibrit beklentiyi ve son gün anomali bayrağını kontrollü olarak ayarlar."""
    fc = dataclasses.replace(forecast, forecast=forecast.forecast.copy())
    fc.forecast.iloc[0, fc.forecast.columns.get_loc("Hybrid")] = fc.last_close * np.exp(pred)
    an = anomaly.copy()
    an.iloc[-1, an.columns.get_loc("Is_Anomaly")] = is_anom
    an.iloc[-1, an.columns.get_loc("Anomaly_Type")] = "Fiyat + Hacim Sıçraması" if is_anom else ""
    return fc, an


def test_cycle_blocks_on_anomaly_and_sizes_by_var(trader, ohlcv, model_outputs):
    anomaly, forecast, mc = model_outputs

    fc, an = _scenario(forecast, anomaly, 0.01, True)
    d = trader.run_cycle("THYAO.IS", ohlcv, fc, mc, an)
    assert d.action == "BLOCKED_ANOMALY" and trader.get_position("THYAO.IS") is None

    fc, an = _scenario(forecast, anomaly, 0.01, False)
    d = trader.run_cycle("THYAO.IS", ohlcv, fc, mc, an)
    assert d.action == "BUY" and 0 < d.fraction <= trader.max_fraction
    assert d.trade.quantity * d.trade.price <= d.fraction * 100_000

    fc, an = _scenario(forecast, anomaly, -0.01, False)
    assert trader.run_cycle("THYAO.IS", ohlcv, fc, mc, an).action in ("SELL", "STOP_LOSS", "TAKE_PROFIT")
    assert list(trader.decision_log()["action"][:2]) == ["BLOCKED_ANOMALY", "BUY"]


def test_autonomous_step_end_to_end(tmp_path):
    t = PaperTrader(db_path=tmp_path / "e2e.db")
    d = t.autonomous_step("THYAO.IS", force_synthetic=True, use_lstm=False)
    assert d.action in {"BUY", "SKIP", "BLOCKED_ANOMALY", "HOLD"}
    assert len(t.decision_log()) == 1


def test_paper_broker_adapter(tmp_path):
    broker = PaperBrokerAdapter(PaperTrader(db_path=tmp_path / "b.db"), price_provider=lambda _: 50.0)
    assert isinstance(broker, BaseBrokerAdapter) and not broker.is_live()
    r = broker.place_order(Order("SISE.IS", "BUY", 100))
    assert r.status is OrderStatus.FILLED and r.filled_quantity == 100
    sell = Order("SISE.IS", "SELL", 100, order_type="LIMIT", limit_price=52.0)
    assert broker.place_order(sell).status is OrderStatus.FILLED
    assert broker.place_order(Order("XYZ.IS", "SELL", 5)).status is OrderStatus.REJECTED
    with pytest.raises(ValueError):
        Order("SISE.IS", "BUY", 0)


def test_midas_webhook_queue(tmp_path, monkeypatch):
    sent = []
    midas = MidasWebhookAdapter(webhook_url="https://example.invalid/hook", db_path=tmp_path / "q.db")
    monkeypatch.setattr(midas, "_post", lambda payload: sent.append(payload) or "ok (200)")

    r = midas.place_order(Order("ASELS.IS", "BUY", 20, limit_price=150.0, reason="AI alım"))
    assert r.status is OrderStatus.PENDING and sent[0]["event"] == "order_pending"
    assert len(midas.pending_orders()) == 1
    assert midas.approve(r.order_id) and midas.mark_executed(r.order_id, 150.4)
    assert midas.pending_orders().empty
    assert midas.get_positions().set_index("ticker").at["ASELS.IS", "quantity"] == 20

    # PaperTrader işlemleri sinyal olarak webhook'a akar
    trader = PaperTrader(db_path=tmp_path / "q.db", notify_adapters=[midas])
    trader.buy("ASELS.IS", 150.0, quantity=5)
    assert sent[-1]["event"] == "signal" and sent[-1]["signal"]["side"] == "BUY"


def test_midas_without_url_never_crashes(tmp_path):
    midas = MidasWebhookAdapter(webhook_url="", db_path=tmp_path / "q.db")
    r = midas.place_order(Order("ASELS.IS", "SELL", 1))
    assert r.status is OrderStatus.PENDING and "skipped" in r.message
    unreachable = MidasWebhookAdapter(webhook_url="http://127.0.0.1:9/none", db_path=tmp_path / "q.db", timeout=1)
    assert unreachable.place_order(Order("ASELS.IS", "SELL", 1)).status is OrderStatus.PENDING
