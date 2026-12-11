"""Strateji kaydı: geriye dönük test motoruna (`backtest.run_backtest`) verilebilecek strateji fonksiyonları.

Her strateji `backtest.StrategyFn` sözleşmesine uyar: yalnızca bugüne kadarki `history` DataFrame'ini
alır ve "AL"/"SAT"/"TUT" döner. Parametreler sabittir; optimize edilmez (aşırı uydurmayı önlemek için).
`ema_bollinger_strategy` geri uyumluluk için `backtest` modülünde kalır ve buradan yalnızca kaydedilir.
"""
from __future__ import annotations

import pandas as pd

from backend.services.backtest import AL, MIN_LOOKBACK, SAT, TUT, StrategyFn, ema_bollinger_strategy

SMA_TREND_WINDOW = 200
RSI_PERIOD = 14
RSI_BUY_BELOW = 30.0
RSI_SELL_ABOVE = 55.0


def sma200_trend_strategy(history: pd.DataFrame) -> str:
    """Kapanış 200 günlük SMA'nın üzerindeyse AL, altındaysa SAT; 200 mumdan az veri varsa TUT."""
    close = history["Close"].astype(float)
    if len(close) < SMA_TREND_WINDOW:
        return TUT
    sma = float(close.tail(SMA_TREND_WINDOW).mean())
    last = float(close.iloc[-1])
    if last > sma:
        return AL
    if last < sma:
        return SAT
    return TUT


def rsi(close: pd.Series, period: int = RSI_PERIOD) -> float | None:
    """Wilder yumuşatmalı RSI'nin son değeri; yeterli veri yoksa None. Fiyat hiç değişmediyse 50 kabul edilir."""
    if len(close) < period + 1:
        return None
    delta = close.astype(float).diff().dropna()
    gain = delta.clip(lower=0.0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean().iloc[-1]
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean().iloc[-1]
    if loss == 0 and gain == 0:
        return 50.0
    if loss == 0:
        return 100.0
    return float(100 - 100 / (1 + gain / loss))


def rsi_reversion_strategy(history: pd.DataFrame) -> str:
    """RSI(14) < 30 ise AL (aşırı satım), > 55 ise SAT; aksi halde TUT."""
    value = rsi(history["Close"])
    if value is None:
        return TUT
    if value < RSI_BUY_BELOW:
        return AL
    if value > RSI_SELL_ABOVE:
        return SAT
    return TUT


STRATEGIES: dict[str, StrategyFn] = {
    "ema_bollinger": ema_bollinger_strategy,
    "sma200_trend": sma200_trend_strategy,
    "rsi_reversion": rsi_reversion_strategy,
}

# Stratejinin ilk anlamlı sinyali verebildiği mum sayısı; `BacktestParams.min_lookback` olarak verilir ki
# hizalı al-tut, stratejinin işlem yapabildiği ilk günden başlasın (adil karşılaştırma).
STRATEGY_MIN_LOOKBACK: dict[str, int] = {
    "ema_bollinger": MIN_LOOKBACK,
    "sma200_trend": SMA_TREND_WINDOW,
    "rsi_reversion": RSI_PERIOD + 1,
}
