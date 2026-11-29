"""Mevcut modüllerin (ai_analyst, backtester, anomaly_detector) çoklu varlık yapısıyla uyumu."""
import json

import numpy as np
import pytest

from core.ai_analyst import build_context, build_portfolio_context, fallback_analysis, fallback_portfolio_report
from core.anomaly_detector import AnomalyDetector
from core.backtester import Backtester
from core.data_loader import add_indicators, fetch_stock_data, generate_synthetic_data
from core.hybrid_predictor import HybridPredictor
from core.monte_carlo import MonteCarloSimulator


def test_zero_volume_assets_are_supported():
    """Döviz/endeks verisinde hacim 0'dır; anomali dedektörü yalnızca fiyatla çalışmalı."""
    df, _ = fetch_stock_data("USDTRY=X", "2y", force_synthetic=True)
    assert df["Volume"].sum() == 0
    res = AnomalyDetector(random_state=0).fit_predict(df)
    assert res["Anomaly_Score"].notna().sum() > 400 and res["Is_Anomaly"].sum() > 0


@pytest.mark.parametrize("symbol, currency, wallet", [("NVDA", "USD", "USD"), ("GRAM-ALTIN", "TRY", "TRY"),
                                                      ("^GDAXI", "EUR", "USD")])
def test_ai_context_is_multi_asset_aware(symbol, currency, wallet):
    df, _ = fetch_stock_data(symbol, "2y", force_synthetic=True)
    anomaly = AnomalyDetector(random_state=0).fit_predict(df)
    fc = HybridPredictor(horizon=5, use_lstm=False, random_state=0).fit_predict(df)
    mc = MonteCarloSimulator(n_simulations=200, horizon=5, random_state=0).simulate_from_forecast(df["Close"], fc)

    summary = {"username": "ali", "usdtry": 40.0, "tl_balance": 90_000.0, "usd_balance": 9_000.0,
               "cash": 450_000.0, "market_value": 0.0, "total_equity": 450_000.0, "total_return_pct": -2.2,
               "open_positions": 0}
    ctx = build_context(symbol, add_indicators(df), anomaly, fc, mc, portfolio=build_portfolio_context(summary))
    json.dumps(ctx, ensure_ascii=False, allow_nan=False)
    assert (ctx["para_birimi"], ctx["islem_cuzdani"]) == (currency, wallet)
    assert ctx["portfoy"]["usd_bakiye"] == 9_000.0 and ctx["portfoy"]["usdtry_kur"] == 40.0
    assert "Yatırım tavsiyesi değildir" in fallback_analysis(ctx)
    assert "Günlük Portföy Raporu" in fallback_portfolio_report(ctx)


def test_backtester_runs_on_usd_and_zero_volume_assets():
    for sym in ("BTC-USD", "USDTRY=X"):
        df = generate_synthetic_data(sym, n_days=430, seed=3)
        res = Backtester(min_train=300, retrain_every=65, n_simulations=200, random_state=0).run(df, sym)
        m = res.metrics
        for k in ("Toplam Getiri (%)", "Win Rate (%)", "Sharpe Oranı", "Maksimum Düşüş (%)"):
            assert np.isfinite(m[k])
        assert len(res.equity_curve) == len(df) - 300 and res.ticker == sym
