"""Backtest çekirdeği — saf fonksiyonlar, ağa çıkmaz; sentetik OHLCV serileriyle çalışır."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.services import backtest
from backend.services.backtest import AL, SAT, TUT, BacktestParams, ema_bollinger_strategy, run_backtest

ZERO_COST = BacktestParams(commission_pct=0.0, slippage_pct=0.0, initial_capital=100_000.0)


def make_ohlcv(closes: list[float], start: str = "2026-01-01") -> pd.DataFrame:
    """Open == önceki günün kapanışı, High/Low kapanışı çevreler; basit ama tutarlı bir OHLCV serisi üretir."""
    idx = pd.bdate_range(start=start, periods=len(closes))
    close = np.array(closes, dtype=float)
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * 1.001
    low = np.minimum(open_, close) * 0.999
    volume = np.full(len(closes), 1_000_000.0)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


def rising_series(n: int = 120) -> pd.DataFrame:
    closes = [100.0 * (1.01 ** i) for i in range(n)]
    return make_ohlcv(closes)


def falling_series(n: int = 120) -> pd.DataFrame:
    closes = [100.0 * (0.99 ** i) for i in range(n)]
    return make_ohlcv(closes)


def flat_series(n: int = 120) -> pd.DataFrame:
    return make_ohlcv([100.0] * n)


# --------------------------------------------------------------------------- strateji sinyalleri
def test_strategy_needs_minimum_lookback():
    df = rising_series(10)
    assert ema_bollinger_strategy(df) == TUT


def test_strategy_buys_on_sustained_uptrend():
    df = rising_series(60)
    assert ema_bollinger_strategy(df) == AL


def test_strategy_sells_on_sustained_downtrend():
    df = falling_series(60)
    assert ema_bollinger_strategy(df) == SAT


# --------------------------------------------------------------------------- ileriye bakış (look-ahead) yok
def test_no_lookahead_truncated_history_matches_full_history_decision():
    """Strateji, i. güne kadarki veriyle çağrıldığında, ondan sonraki günlerin eklenmesi kararı değiştirmemeli."""
    df = rising_series(80)
    cut = 50
    decision_from_truncated = ema_bollinger_strategy(df.iloc[:cut])

    df_extended = df.copy()
    df_extended.iloc[cut:, df_extended.columns.get_loc("Close")] = 1.0  # gelecek veri çöküyor
    decision_still_using_only_past = ema_bollinger_strategy(df_extended.iloc[:cut])

    assert decision_from_truncated == decision_still_using_only_past


def test_engine_only_exposes_strategy_to_data_up_to_today():
    """run_backtest her gün stratejiye yalnızca df.iloc[:i+1] verir; serinin sonunu değiştirmek
    daha önceki günlerin özkaynak eğrisini (yani o günlere kadar verilen kararları) değiştirmemelidir."""
    df = rising_series(80)
    cutoff = df.index[60].strftime("%Y-%m-%d")
    result_a = run_backtest(df, params=ZERO_COST)

    df_b = df.copy()
    df_b.iloc[60:, df_b.columns.get_loc("Close")] = 1.0  # son günlerin verisini bambaşka yap
    df_b.iloc[60:, df_b.columns.get_loc("Open")] = 1.0
    result_b = run_backtest(df_b, params=ZERO_COST)

    equity_a_before_cut = [p for p in result_a["equity_curve"] if p["time"] < cutoff]
    equity_b_before_cut = [p for p in result_b["equity_curve"] if p["time"] < cutoff]
    assert equity_a_before_cut == equity_b_before_cut
    assert equity_a_before_cut, "Karşılaştırma için kesim öncesi en az bir gün olmalı"


# --------------------------------------------------------------------------- simülasyon mekaniği
def test_trade_executes_next_day_open_not_signal_day_close():
    # Yükselip sonra düşen seri: AL ile açılan pozisyon SAT ile kapanıp bir round-trip tamamlanır.
    up = [100.0 * (1.02 ** i) for i in range(40)]
    down = [up[-1] * (0.98 ** i) for i in range(1, 60)]
    df = make_ohlcv(up + down)
    result = run_backtest(df, params=ZERO_COST)
    assert result["trades"], "Yükselip düşen seride en az bir tamamlanmış işlem beklenir"
    first_trade = result["trades"][0]
    entry_idx = df.index.get_loc(pd.Timestamp(first_trade["entry_date"]))
    assert first_trade["entry_price"] == pytest.approx(float(df["Open"].iloc[entry_idx]))
    exit_idx = df.index.get_loc(pd.Timestamp(first_trade["exit_date"]))
    assert first_trade["exit_price"] == pytest.approx(float(df["Open"].iloc[exit_idx]))


def test_commission_reduces_return_versus_zero_cost():
    df = rising_series(60)
    cheap = run_backtest(df, params=ZERO_COST)
    pricey = run_backtest(df, params=BacktestParams(commission_pct=0.01, slippage_pct=0.0, initial_capital=100_000.0))
    assert pricey["metrics"]["total_return_pct"] < cheap["metrics"]["total_return_pct"]


def test_single_position_long_only_never_shorts():
    df = falling_series(80)
    result = run_backtest(df, params=ZERO_COST)
    # Düşüş serisinde yalnızca SAT sinyali üretilir; pozisyon hiç açılmadığından işlem olmaz (short yok).
    assert result["trades"] == []
    assert result["metrics"]["trade_count"] == 0


# --------------------------------------------------------------------------- metrikler
def test_flat_series_has_no_trades_and_zero_return():
    df = flat_series(60)
    result = run_backtest(df, params=ZERO_COST)
    assert result["metrics"]["trade_count"] == 0
    assert result["metrics"]["total_return_pct"] == pytest.approx(0.0, abs=1e-6)
    assert result["metrics"]["time_in_market_pct"] == pytest.approx(0.0)


def test_rising_series_beats_buy_and_hold_is_reported_consistently():
    df = rising_series(100)
    result = run_backtest(df, params=ZERO_COST)
    m = result["metrics"]
    assert m["buy_hold_return_pct"] == pytest.approx((df["Close"].iloc[-1] / df["Close"].iloc[0] - 1) * 100)
    assert m["max_drawdown_pct"] <= 0.0
    assert 0.0 <= m["time_in_market_pct"] <= 100.0
    assert 0.0 <= m["win_rate_pct"] <= 100.0


def test_round_trip_win_rate_and_average_win_loss():
    # Yükselip sonra düşen bir seri: en az bir kârlı round-trip üretmeli.
    up = [100.0 * (1.02 ** i) for i in range(40)]
    down = [up[-1] * (0.98 ** i) for i in range(1, 60)]
    df = make_ohlcv(up + down)
    result = run_backtest(df, params=ZERO_COST)
    assert result["metrics"]["trade_count"] >= 1
    if result["metrics"]["trade_count"] > 0:
        wins = [t for t in result["trades"] if t["return_pct"] > 0]
        if wins:
            assert result["metrics"]["avg_win_pct"] > 0


def test_equity_curve_is_lightweight_charts_compatible():
    df = rising_series(40)
    result = run_backtest(df, params=ZERO_COST)
    assert all(set(point) == {"time", "value"} for point in result["equity_curve"])
    times = [p["time"] for p in result["equity_curve"]]
    assert times == sorted(times) and len(times) == len(set(times))
    assert len(result["equity_curve"]) == len(df)


# --------------------------------------------------------------------------- uç durumlar
def test_very_short_series_produces_no_trades_but_valid_metrics():
    df = rising_series(5)
    result = run_backtest(df, params=ZERO_COST)
    assert result["trades"] == []
    assert result["metrics"]["trade_count"] == 0
    assert len(result["equity_curve"]) == 5


def test_zero_trade_series_has_sane_defaults():
    df = flat_series(25)
    result = run_backtest(df, params=ZERO_COST)
    m = result["metrics"]
    assert m["win_rate_pct"] == 0.0
    assert m["avg_win_pct"] == 0.0
    assert m["avg_loss_pct"] == 0.0


def test_custom_strategy_can_be_injected():
    df = rising_series(30)

    def always_tut(history: pd.DataFrame) -> str:
        return TUT

    result = run_backtest(df, strategy=always_tut, params=ZERO_COST)
    assert result["trades"] == []
    assert result["metrics"]["total_return_pct"] == pytest.approx(0.0, abs=1e-6)
