import numpy as np
import pandas as pd

from core.backtester import Backtester, max_drawdown, sharpe_ratio
from core.position_sizing import compute_position_fraction


def test_drawdown_and_sharpe():
    eq = pd.Series([100, 120, 90, 130, 117], dtype=float)
    assert np.isclose(max_drawdown(eq), 0.25)
    assert sharpe_ratio(pd.Series([100.0] * 10)) == 0.0
    rising = pd.Series(100 * 1.001 ** np.arange(50) * (1 + 0.001 * (-1) ** np.arange(50)))
    assert sharpe_ratio(rising) > 0


def test_position_sizing_rules():
    assert compute_position_fraction(-0.001, 0.02, 0.1).fraction == 0.0
    weak = compute_position_fraction(0.001, 0.02, 0.10).fraction
    strong = compute_position_fraction(0.01, 0.02, 0.10).fraction
    assert 0 < weak < strong <= 0.25
    # Yüksek VaR pozisyonu küçültür
    assert compute_position_fraction(0.01, 0.02, 0.40).fraction < strong


def test_backtest_runs_and_metrics(ohlcv):
    res = Backtester(min_train=300, retrain_every=40, random_state=0).run(ohlcv, "THYAO.IS")
    m = res.metrics
    for k in ("Toplam Getiri (%)", "Win Rate (%)", "Sharpe Oranı", "Maksimum Düşüş (%)"):
        assert k in m and np.isfinite(m[k])
    assert 0 <= m["Win Rate (%)"] <= 100 and m["Maksimum Düşüş (%)"] >= 0
    assert len(res.equity_curve) == len(ohlcv) - 300
    assert np.isclose(res.equity_curve.iloc[-1], m["Son Bakiye (TL)"])
    assert np.isclose(m["Toplam Getiri (%)"], (res.equity_curve.iloc[-1] / 100_000 - 1) * 100)
    # Normal SL/TP çıkışları tam seviyeden gerçekleşmeli (gap çıkışları hariç)
    if not res.trades.empty:
        normal = res.trades[res.trades["Exit_Reason"].isin(["Stop-Loss", "Take-Profit"])]
        r = (normal["Exit_Price"] / normal["Entry_Price"] - 1).round(6)
        assert ((r == -0.03) | (r == 0.07)).all()
    # Anomali günlerinde hiç alım kararı verilmemeli
    assert not (res.signals["Is_Anomaly"] & (res.signals["Action"] == "BUY")).any()


def test_backtest_no_lookahead(ohlcv):
    """Gelecek verisi değiştirildiğinde geçmiş sinyaller değişmemeli."""
    bt = Backtester(min_train=300, retrain_every=40, random_state=0)
    base = bt.generate_signals(ohlcv.iloc[:400])
    shocked = ohlcv.iloc[:420].copy()
    shocked.iloc[400:, :4] *= 1.5
    after = bt.generate_signals(shocked)
    pd.testing.assert_series_equal(
        base["Pred_LogReturn"].iloc[:80], after["Pred_LogReturn"].loc[base.index[:80]]
    )
