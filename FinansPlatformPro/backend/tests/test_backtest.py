"""Backtest çekirdeği — saf fonksiyonlar, ağa çıkmaz; sentetik OHLCV serileriyle çalışır."""
from __future__ import annotations

import math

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


def make_gapped_ohlcv(opens: list[float], closes: list[float], start: str = "2026-01-01") -> pd.DataFrame:
    """`make_ohlcv`'nin aksine açılış, önceki günün kapanışından kasıtlı olarak farklıdır
    (gap'li seri); t+1 açılışında icra mantığını gerçekçi koşullarda sınamak için kullanılır."""
    assert len(opens) == len(closes)
    idx = pd.bdate_range(start=start, periods=len(opens))
    open_ = np.array(opens, dtype=float)
    close = np.array(closes, dtype=float)
    high = np.maximum(open_, close) * 1.001
    low = np.minimum(open_, close) * 0.999
    volume = np.full(len(opens), 1_000_000.0)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)


def scripted_strategy(signals: dict[int, str]) -> backtest.StrategyFn:
    """`history` uzunluğuna göre önceden belirlenmiş bir sinyal döner; belirtilmeyen günlerde TUT."""
    def strategy(history: pd.DataFrame) -> str:
        return signals.get(len(history), TUT)
    return strategy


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
    wins = [t for t in result["trades"] if t["return_pct"] > 0]
    assert wins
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


# --------------------------------------------------------------------------- gap'li icra ve komisyonlu getiri
def test_trade_fills_at_exact_next_day_gapped_open_with_slippage():
    """Açılış, önceki günün kapanışından kasıtlı olarak farklı (gap'li); giriş ve çıkış fiyatı
    tam olarak ertesi günün açılışı olmalı (kayma dahil), sinyal günün kapanışı değil."""
    opens = [100.0, 108.0, 95.0, 130.0, 90.0]
    closes = [102.0, 101.0, 120.0, 115.0, 140.0]
    df = make_gapped_ohlcv(opens, closes)
    assert all(df["Open"].iloc[i] != df["Close"].iloc[i - 1] for i in range(1, len(df)))

    params = BacktestParams(commission_pct=0.001, slippage_pct=0.0005, initial_capital=100_000.0, min_lookback=1)
    strategy = scripted_strategy({1: AL, 3: SAT})
    result = run_backtest(df, strategy=strategy, params=params)

    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    expected_entry_price = opens[1] * (1 + params.slippage_pct)
    expected_exit_price = opens[3] * (1 - params.slippage_pct)
    assert trade["entry_price"] == pytest.approx(expected_entry_price, rel=1e-12)
    assert trade["exit_price"] == pytest.approx(expected_exit_price, rel=1e-12)
    assert trade["entry_date"] == df.index[1].strftime("%Y-%m-%d")
    assert trade["exit_date"] == df.index[3].strftime("%Y-%m-%d")


def test_trade_return_pct_includes_entry_and_exit_commission():
    """return_pct, salt fiyat hareketini değil; giriş VE çıkış komisyonunu da içeren
    net getiriyi (çıkış nakdi / giriş maliyeti - 1) yansıtmalı."""
    opens = [100.0, 108.0, 95.0, 130.0, 90.0]
    closes = [102.0, 101.0, 120.0, 115.0, 140.0]
    df = make_gapped_ohlcv(opens, closes)
    params = BacktestParams(commission_pct=0.01, slippage_pct=0.0, initial_capital=100_000.0, min_lookback=1)
    strategy = scripted_strategy({1: AL, 3: SAT})
    result = run_backtest(df, strategy=strategy, params=params)

    trade = result["trades"][0]
    entry_fill = opens[1]
    exit_fill = opens[3]
    expected_shares = params.initial_capital / (entry_fill * (1 + params.commission_pct))
    expected_exit_cash = expected_shares * exit_fill * (1 - params.commission_pct)
    expected_return_pct = (expected_exit_cash / params.initial_capital - 1) * 100

    assert trade["return_pct"] == pytest.approx(expected_return_pct, abs=5e-5)
    naive_price_return_pct = (exit_fill / entry_fill - 1) * 100
    assert trade["return_pct"] < naive_price_return_pct  # komisyon getiriyi düşürmeli


def test_commission_produces_exact_hand_calculated_equity():
    """Komisyon dışında maliyet olmayan, tek bir round-trip için elle hesaplanmış kesin
    bir çıkış nakdi/özkaynak değeriyle karşılaştırır."""
    opens = [100.0, 110.0, 120.0]
    closes = [105.0, 108.0, 130.0]
    df = make_gapped_ohlcv(opens, closes)
    params = BacktestParams(commission_pct=0.01, slippage_pct=0.0, initial_capital=1_000.0, min_lookback=1)
    strategy = scripted_strategy({1: AL, 2: SAT})
    result = run_backtest(df, strategy=strategy, params=params)

    # Elle hesap: 1000 / (110 * 1.01) pay alınır; 120 * 0.99'dan satılır.
    expected_shares = 1_000.0 / (110.0 * 1.01)
    expected_exit_cash = expected_shares * 120.0 * 0.99
    assert expected_exit_cash == pytest.approx(1069.306930693069, rel=1e-9)

    trade = result["trades"][0]
    assert trade["return_pct"] == pytest.approx((expected_exit_cash / 1_000.0 - 1) * 100, abs=5e-5)
    exit_point = next(p for p in result["equity_curve"] if p["time"] == trade["exit_date"])
    assert exit_point["value"] == pytest.approx(expected_exit_cash, abs=5e-3)


# --------------------------------------------------------------------------- açık pozisyon
def test_open_position_reported_separately_and_excluded_from_trade_stats():
    df = rising_series(80)  # sürekli yükseliş: strateji hiç SAT üretmez, pozisyon açık kalır
    result = run_backtest(df)
    assert result["trades"] == []
    assert result["metrics"]["trade_count"] == 0
    assert result["metrics"]["win_rate_pct"] == 0.0

    op = result["open_position"]
    assert op is not None
    params = BacktestParams()
    entry_idx = df.index.get_loc(pd.Timestamp(op["entry_date"]))
    expected_entry_fill = float(df["Open"].iloc[entry_idx]) * (1 + params.slippage_pct)
    expected_exit_fill = float(df["Close"].iloc[-1]) * (1 - params.slippage_pct)
    expected_shares = params.initial_capital / (expected_entry_fill * (1 + params.commission_pct))
    expected_exit_cash = expected_shares * expected_exit_fill * (1 - params.commission_pct)
    expected_return_pct = (expected_exit_cash / params.initial_capital - 1) * 100

    assert op["entry_price"] == pytest.approx(expected_entry_fill, abs=5e-7)
    assert op["exit_price"] == pytest.approx(expected_exit_fill, abs=5e-7)
    assert op["exit_date"] == df.index[-1].strftime("%Y-%m-%d")
    assert op["return_pct"] == pytest.approx(expected_return_pct, abs=5e-5)


def test_closed_round_trip_series_has_no_open_position():
    up = [100.0 * (1.02 ** i) for i in range(40)]
    down = [up[-1] * (0.98 ** i) for i in range(1, 60)]
    df = make_ohlcv(up + down)
    result = run_backtest(df, params=ZERO_COST)
    assert result["trades"]
    assert result["open_position"] is None
    assert "total_return_after_exit_costs_pct" not in result["metrics"]


def test_total_return_after_exit_costs_matches_open_position_closed_with_costs():
    """Seri açık pozisyonla bitince, metrikteki toplam getiri; pozisyonun çıkış komisyonu ve
    kaymasıyla fiilen kapatılmış olduğu varsayımıyla (son özkaynak üzerinden) hesaplanmalı."""
    df = rising_series(80)  # sürekli yükseliş: pozisyon açık kalır
    params = BacktestParams(commission_pct=0.002, slippage_pct=0.001, initial_capital=100_000.0)
    result = run_backtest(df, params=params)

    op = result["open_position"]
    assert op is not None
    entry_idx = df.index.get_loc(pd.Timestamp(op["entry_date"]))
    entry_fill = float(df["Open"].iloc[entry_idx]) * (1 + params.slippage_pct)
    exit_fill = float(df["Close"].iloc[-1]) * (1 - params.slippage_pct)
    shares = params.initial_capital / (entry_fill * (1 + params.commission_pct))
    exit_cash = shares * exit_fill * (1 - params.commission_pct)
    expected_pct = (exit_cash / params.initial_capital - 1) * 100

    assert result["metrics"]["total_return_after_exit_costs_pct"] == pytest.approx(expected_pct, abs=5e-5)
    # Mevcut alanlar değişmemiş olmalı
    assert result["metrics"]["total_return_pct"] != pytest.approx(result["metrics"]["total_return_after_exit_costs_pct"])


# --------------------------------------------------------------------------- al-ve-tut hizalaması
def test_buy_hold_aligned_return_starts_from_first_tradeable_day():
    df = rising_series(80)
    params = BacktestParams(commission_pct=0.002, slippage_pct=0.001, initial_capital=100_000.0)
    result = run_backtest(df, params=params)

    start_idx = params.min_lookback
    entry_fill = float(df["Open"].iloc[start_idx]) * (1 + params.slippage_pct)
    entry_cost = entry_fill * (1 + params.commission_pct)
    exit_fill = float(df["Close"].iloc[-1]) * (1 - params.slippage_pct)
    exit_cash = exit_fill * (1 - params.commission_pct)
    expected_aligned_pct = (exit_cash / entry_cost - 1) * 100

    m = result["metrics"]
    assert m["buy_hold_aligned_return_pct"] == pytest.approx(expected_aligned_pct, abs=5e-5)
    assert m["buy_hold_return_pct"] == pytest.approx(
        (float(df["Close"].iloc[-1]) / float(df["Close"].iloc[0]) - 1) * 100
    )
    assert m["buy_hold_aligned_return_pct"] != pytest.approx(m["buy_hold_return_pct"])


# --------------------------------------------------------------------------- periods_per_year
def test_periods_per_year_changes_annualization_and_sharpe():
    df = rising_series(80)
    result_default = run_backtest(df, params=ZERO_COST)
    crypto_params = BacktestParams(commission_pct=0.0, slippage_pct=0.0, initial_capital=100_000.0,
                                    periods_per_year=365)
    result_crypto = run_backtest(df, params=crypto_params)

    assert BacktestParams().periods_per_year == 252

    values = np.array([p["value"] for p in result_default["equity_curve"]], dtype=float)
    n = len(values)
    expected_annualized_default = ((values[-1] / values[0]) ** (1 / (n / 252)) - 1) * 100
    expected_annualized_crypto = ((values[-1] / values[0]) ** (1 / (n / 365)) - 1) * 100

    assert result_default["metrics"]["annualized_return_pct"] == pytest.approx(expected_annualized_default, abs=5e-4)
    assert result_crypto["metrics"]["annualized_return_pct"] == pytest.approx(expected_annualized_crypto, abs=5e-4)
    assert result_crypto["metrics"]["annualized_return_pct"] != pytest.approx(
        result_default["metrics"]["annualized_return_pct"]
    )

    daily_returns = np.diff(values) / values[:-1]
    expected_sharpe_default = daily_returns.mean() / daily_returns.std(ddof=1) * math.sqrt(252)
    expected_sharpe_crypto = daily_returns.mean() / daily_returns.std(ddof=1) * math.sqrt(365)
    assert result_default["metrics"]["sharpe_ratio"] == pytest.approx(expected_sharpe_default, abs=5e-5)
    assert result_crypto["metrics"]["sharpe_ratio"] == pytest.approx(expected_sharpe_crypto, abs=5e-5)
