"""Strateji kaydı — ağsız, sentetik veriyle."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.services import backtest, strategies
from backend.services.backtest import AL, SAT, TUT, BacktestParams, run_backtest
from backend.services.strategies import (
    STRATEGIES, STRATEGY_MIN_LOOKBACK, rsi, rsi_reversion_strategy, sma200_trend_strategy,
)


def make_ohlcv(closes, start: str = "2024-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start=start, periods=len(closes))
    close = np.asarray(closes, dtype=float)
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close) * 1.001, "Low": np.minimum(open_, close) * 0.999,
                         "Close": close, "Volume": np.full(len(close), 1e6)}, index=idx)


def zigzag(n: int, seed: int = 7) -> list[float]:
    rng = np.random.default_rng(seed)
    return list(100 * np.exp(np.cumsum(rng.normal(0, 0.02, n))))


# --------------------------------------------------------------------------- kayıt
def test_kayit_uc_stratejiyi_icerir_ve_mevcut_strateji_ayni_fonksiyondur():
    assert set(STRATEGIES) == {"ema_bollinger", "sma200_trend", "rsi_reversion"}
    assert STRATEGIES["ema_bollinger"] is backtest.ema_bollinger_strategy
    assert set(STRATEGY_MIN_LOOKBACK) == set(STRATEGIES)


def test_run_backtest_varsayilan_stratejisi_degismedi():
    df = make_ohlcv(zigzag(120))
    assert run_backtest(df) == run_backtest(df, strategy=backtest.ema_bollinger_strategy)


# --------------------------------------------------------------------------- sma200_trend
def test_sma200_200_mumdan_az_veride_tut():
    assert sma200_trend_strategy(make_ohlcv(np.linspace(100, 200, 199))) == TUT


def test_sma200_yukselen_seride_al():
    assert sma200_trend_strategy(make_ohlcv(np.linspace(100, 200, 250))) == AL


def test_sma200_dusen_seride_sat():
    assert sma200_trend_strategy(make_ohlcv(np.linspace(200, 100, 250))) == SAT


def test_sma200_yalnizca_son_200_mumun_ortalamasini_kullanir():
    # İlk 50 mum çok yüksek; son 200 mum yükselen. Pencere doğruysa eski tepe sonucu etkilemez.
    closes = [1000.0] * 50 + list(np.linspace(100, 150, 200))
    assert sma200_trend_strategy(make_ohlcv(closes)) == AL


# --------------------------------------------------------------------------- rsi_reversion
def test_rsi_yetersiz_veride_none_ve_strateji_tut():
    short = make_ohlcv([100.0] * 14)
    assert rsi(short["Close"]) is None
    assert rsi_reversion_strategy(short) == TUT


def test_rsi_surekli_dususte_al():
    df = make_ohlcv(np.linspace(200, 100, 40))
    assert rsi(df["Close"]) < 30
    assert rsi_reversion_strategy(df) == AL


def test_rsi_surekli_yukseliste_sat():
    df = make_ohlcv(np.linspace(100, 200, 40))
    assert rsi(df["Close"]) > 55
    assert rsi_reversion_strategy(df) == SAT


def test_rsi_yatay_fiyatta_50_ve_tut():
    df = make_ohlcv([100.0] * 40)
    assert rsi(df["Close"]) == 50.0
    assert rsi_reversion_strategy(df) == TUT


def test_rsi_0_100_araliginda_kalir():
    close = make_ohlcv(zigzag(300))["Close"]
    for end in range(15, 300, 17):
        assert 0.0 <= rsi(close.iloc[:end]) <= 100.0


# --------------------------------------------------------------------------- ileriye bakış (look-ahead)
@pytest.mark.parametrize("name", sorted(STRATEGIES))
def test_strateji_gelecek_verilerden_etkilenmez(name):
    """Seriler k. güne kadar aynı, sonrası tamamen farklı: k'ya kadarki sinyaller aynı olmalı."""
    fn = STRATEGIES[name]
    n, k = 320, 260
    base = zigzag(n, seed=11)
    other = base[:k] + list(np.array(base[k:]) * np.linspace(3.0, 0.2, n - k))
    a, b = make_ohlcv(base), make_ohlcv(other)
    for i in range(0, k):
        assert fn(a.iloc[: i + 1]) == fn(b.iloc[: i + 1]), f"{name} {i}. günde gelecekten etkilendi"


@pytest.mark.parametrize("name", sorted(STRATEGIES))
def test_motor_ile_ozkaynak_egrisi_gelecekten_etkilenmez(name):
    n, k = 320, 260
    base = zigzag(n, seed=3)
    other = base[:k] + [p * 5 for p in base[k:]]
    params = BacktestParams(min_lookback=STRATEGY_MIN_LOOKBACK[name])
    ra = run_backtest(make_ohlcv(base), STRATEGIES[name], params)
    rb = run_backtest(make_ohlcv(other), STRATEGIES[name], params)
    # k. günün kapanışına kadar özkaynak aynı; (k. gün açılışı da aynı olduğundan) k-1'e kadar kesin eşit.
    assert ra["equity_curve"][: k - 1] == rb["equity_curve"][: k - 1]


def test_strateji_modulu_backtest_sabitlerini_kullanir():
    assert strategies.AL == AL and strategies.SAT == SAT and strategies.TUT == TUT
