"""Terminal arayüzünü besleyen çekirdek yardımcıların testleri (internet gerektirmez)."""
import json

import pandas as pd

from core.ai_analyst import build_context, build_portfolio_context, fallback_portfolio_report
from core.data_loader import fetch_market_snapshot


def test_market_snapshot_synthetic():
    snap, src = fetch_market_snapshot(["THYAO.IS", "ASELS.IS", "AKBNK.IS"], force_synthetic=True)
    assert src == "synthetic"
    assert list(snap.index) == ["THYAO.IS", "ASELS.IS", "AKBNK.IS"]
    assert set(snap["Signal"]) <= {"AL", "SAT", "NÖTR"}
    assert snap["Last"].gt(0).all() and snap["RSI"].between(0, 100).all()


def test_portfolio_context_and_fallback_report(indicators, model_outputs):
    summary = {"cash": 60_000.0, "market_value": 41_000.0, "total_equity": 101_000.0,
               "total_return_pct": 1.0, "open_positions": 1}
    positions = pd.DataFrame([{"ticker": "THYAO.IS", "quantity": 100, "avg_price": 400.0, "last_price": 410.0,
                               "market_value": 41_000.0, "unrealized_pnl": 1_000.0, "unrealized_pct": 2.5,
                               "stop_loss": 388.0, "take_profit": 428.0}])
    trades = pd.DataFrame([{"timestamp": "2026-11-27T00:00:00", "ticker": "THYAO.IS", "side": "BUY",
                            "quantity": 100, "price": 400.0, "realized_pnl": None, "reason": "AI alım"}])
    decisions = pd.DataFrame([{"timestamp": "2026-11-27T00:00:00", "ticker": "THYAO.IS", "action": "BUY",
                               "fraction": 0.4, "reason": "AI alım"}])
    p = build_portfolio_context(summary, positions, trades, decisions)
    assert p["nakit_orani_pct"] == round(60_000 / 101_000 * 100, 1)
    assert p["pozisyonlar"][0]["ticker"] == "THYAO.IS" and p["son_islemler"][0]["realized_pnl"] is None

    anomaly, forecast, mc = model_outputs
    ctx = build_context("THYAO.IS", indicators, anomaly, forecast, mc, portfolio=p)
    json.dumps(ctx, ensure_ascii=False, allow_nan=False)
    text = fallback_portfolio_report(ctx)
    assert "Günlük Portföy Raporu" in text and "THYAO.IS" in text and "Yatırım tavsiyesi değildir" in text
