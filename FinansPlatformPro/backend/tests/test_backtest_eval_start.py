"""run_backtest: ısınmalı değerlendirme (eval_start) ve nakit getirisi — ağsız, sentetik veri."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.services.backtest import AL, SAT, TUT, BacktestParams, ema_bollinger_strategy, run_backtest

ZERO_COST = BacktestParams(commission_pct=0.0, slippage_pct=0.0, min_lookback=1)


def make_ohlcv(closes, start: str = "2024-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start=start, periods=len(closes))
    close = np.asarray(closes, dtype=float)
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close), "Low": np.minimum(open_, close),
                         "Close": close, "Volume": np.full(len(close), 1e6)}, index=idx)


def walk(n: int, seed: int = 5) -> list[float]:
    rng = np.random.default_rng(seed)
    return list(100 * np.exp(np.cumsum(rng.normal(0, 0.015, n))))


def always(signal: str):
    return lambda history: signal


# --------------------------------------------------------------------------- geriye uyumluluk
def test_eval_start_verilmezse_ve_0_ise_sonuc_degismez():
    df = make_ohlcv(walk(150))
    base = run_backtest(df)
    assert run_backtest(df, eval_start=0) == base
    assert run_backtest(df, params=BacktestParams(cash_yield_annual_pct=0.0)) == base


# --------------------------------------------------------------------------- ısınma
def test_isinma_verisi_stratejiye_gorunur():
    """Strateji yalnızca 200'den uzun geçmişte AL der: ısınma olmadan hiç alım yapamaz, ısınmayla yapar."""
    df = make_ohlcv([100.0] * 260)
    needs_history = lambda h: AL if len(h) > 200 else TUT  # noqa: E731
    warm = run_backtest(df, needs_history, ZERO_COST, eval_start=210)
    cold = run_backtest(df.iloc[210:], needs_history, ZERO_COST)
    assert warm["open_position"]["entry_date"] == df.index[211].strftime("%Y-%m-%d")
    assert cold["open_position"] is None and cold["metrics"]["trade_count"] == 0


def test_eval_start_oncesinde_islem_yapilmaz_ve_ozkaynak_baslangici_eval_start():
    df = make_ohlcv(walk(200))
    result = run_backtest(df, always(AL), ZERO_COST, eval_start=100)
    assert result["equity_curve"][0] == {"time": df.index[100].strftime("%Y-%m-%d"), "value": 100_000.0}
    assert len(result["equity_curve"]) == 100
    assert result["open_position"]["entry_date"] == df.index[101].strftime("%Y-%m-%d")


def test_satis_sinyali_isinmada_acik_pozisyon_birakmaz():
    df = make_ohlcv(walk(120))
    result = run_backtest(df, always(SAT), ZERO_COST, eval_start=60)
    assert result["metrics"]["trade_count"] == 0
    assert all(pt["value"] == 100_000.0 for pt in result["equity_curve"])


def test_eval_start_tarih_olarak_verilebilir():
    df = make_ohlcv(walk(120))
    by_pos = run_backtest(df, ema_bollinger_strategy, eval_start=50)
    by_date = run_backtest(df, ema_bollinger_strategy, eval_start=df.index[50].strftime("%Y-%m-%d"))
    assert by_pos == by_date


def test_gecersiz_eval_start_hata_verir():
    df = make_ohlcv(walk(30))
    with pytest.raises(ValueError):
        run_backtest(df, eval_start=30)


def test_hizali_al_tut_eval_start_sonrasindan_baslar():
    closes = walk(120)
    df = make_ohlcv(closes)
    m = run_backtest(df, always(TUT), ZERO_COST, eval_start=80)["metrics"]
    expected = (df["Close"].iloc[-1] / df["Open"].iloc[81] - 1) * 100
    assert m["buy_hold_aligned_return_pct"] == pytest.approx(expected, abs=1e-3)
    assert m["buy_hold_return_pct"] == pytest.approx((closes[-1] / closes[80] - 1) * 100, abs=1e-3)


def test_isinmali_degerlendirmede_ileriye_bakis_yok():
    """Seriler k. güne kadar aynı, sonrası farklı: eval_start ile de k-1'e kadarki özkaynak aynı kalır."""
    n, k = 300, 240
    base = walk(n, seed=9)
    other = base[:k] + [p * 3 for p in base[k:]]
    params = BacktestParams()
    a = run_backtest(make_ohlcv(base), ema_bollinger_strategy, params, eval_start=150)
    b = run_backtest(make_ohlcv(other), ema_bollinger_strategy, params, eval_start=150)
    assert a["equity_curve"][: k - 150 - 1] == b["equity_curve"][: k - 150 - 1]


def test_strateji_asla_gelecek_satiri_gormez():
    df = make_ohlcv(walk(120))
    seen: list[pd.Timestamp] = []

    def recorder(history: pd.DataFrame) -> str:
        seen.append(history.index[-1])
        return TUT

    run_backtest(df, recorder, ZERO_COST, eval_start=40)
    assert seen == list(df.index[40:])


# --------------------------------------------------------------------------- nakit getirisi
def test_nakit_getirisi_hic_islem_yapilmazsa_bilesik_birikir():
    n = 253
    df = make_ohlcv([100.0] * n)
    params = BacktestParams(cash_yield_annual_pct=10.0, periods_per_year=252)
    m = run_backtest(df, always(TUT), params)["metrics"]
    assert m["total_return_pct"] == pytest.approx(((1.10) ** ((n - 1) / 252) - 1) * 100, abs=1e-2)


def test_nakit_getirisi_pozisyondayken_islemez():
    df = make_ohlcv([100.0] * 100)
    params = BacktestParams(commission_pct=0.0, slippage_pct=0.0, min_lookback=1, cash_yield_annual_pct=50.0)
    m = run_backtest(df, always(AL), params)["metrics"]
    one_day = ((1.5) ** (1 / 252) - 1) * 100  # yalnızca alımdan önceki tek gece
    assert m["total_return_pct"] == pytest.approx(one_day, abs=1e-3)


def test_nakit_getirisi_eval_start_oncesinde_birikmez():
    df = make_ohlcv([100.0] * 200)
    params = BacktestParams(cash_yield_annual_pct=10.0)
    m = run_backtest(df, always(TUT), params, eval_start=148)["metrics"]
    assert m["total_return_pct"] == pytest.approx(((1.10) ** (51 / 252) - 1) * 100, abs=1e-2)
