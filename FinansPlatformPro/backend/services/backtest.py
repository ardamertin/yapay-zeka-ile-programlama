"""Geriye dönük test (backtest) çekirdeği.

Saf fonksiyonlardan oluşur: ağa veya veritabanına dokunmaz; girdi olarak yalnızca
`Open/High/Low/Close/Volume` sütunlu, zaman indeksli bir OHLCV DataFrame alır.

Strateji sözleşmesi: bir strateji fonksiyonu, o güne kadarki (bugün dahil) veriyi içeren
`history` DataFrame'ini alır ve "AL"/"SAT"/"TUT" döner. Motor, stratejiye her gün için
yalnızca `df.iloc[:i + 1]` dilimini verir; bu nedenle strateji gelecekteki hiçbir satıra
erişemez (ileriye bakış hatası yapısal olarak engellenmiştir).

Zamanlama: karar t gününün KAPANIŞINDA üretilir, işlem t+1 gününün AÇILIŞINDA gerçekleşir.
Tek pozisyon, long-only, kaldıraçsız; komisyon ve kayma (slippage) işlem fiyatına uygulanır.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252

AL, SAT, TUT = "AL", "SAT", "TUT"

BOLLINGER_WINDOW = 20
MIN_LOOKBACK = 21  # EMA21 + Bollinger(20) için anlamlı bir pencere

StrategyFn = Callable[[pd.DataFrame], str]


def ema_bollinger_strategy(history: pd.DataFrame) -> str:
    """EMA9/EMA21 kesişimi + Bollinger orta bandı teyidiyle günlük sinyal üretir.

    - EMA9, EMA21'in üzerinde VE fiyat Bollinger orta bandının (20 günlük SMA) üzerindeyse: AL
      (yükseliş kesişimi, bant teyidiyle doğrulanmış).
    - EMA9, EMA21'in altında VE fiyat orta bandın altındaysa: SAT (düşüş kesişimi, bant teyidiyle doğrulanmış).
    - Aksi halde (kesişim var ama bant teyit etmiyor, ya da sinyal yok): TUT.

    Yalnızca `history` içindeki (bugüne kadarki) kapanış fiyatlarını kullanır.
    """
    close = history["Close"].astype(float)
    if len(close) < MIN_LOOKBACK:
        return TUT

    ema9 = float(close.ewm(span=9, adjust=False).mean().iloc[-1])
    ema21 = float(close.ewm(span=21, adjust=False).mean().iloc[-1])
    mid = float(close.tail(BOLLINGER_WINDOW).mean())
    last = float(close.iloc[-1])

    if ema9 > ema21 and last > mid:
        return AL
    if ema9 < ema21 and last < mid:
        return SAT
    return TUT


@dataclass(frozen=True)
class BacktestParams:
    commission_pct: float = 0.001  # %0,1
    slippage_pct: float = 0.0005  # %0,05
    initial_capital: float = 100_000.0
    min_lookback: int = MIN_LOOKBACK
    periods_per_year: int = TRADING_DAYS_PER_YEAR  # kripto gibi 7/24 piyasalar için 365 verilebilir
    # Pozisyon dışındayken nakdin yıllık getirisi (%); her mumda (1 + y)^(1/periods_per_year) ile birikir.
    cash_yield_annual_pct: float = 0.0


@dataclass
class Trade:
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    return_pct: float

    def as_dict(self) -> dict[str, float | str]:
        return {
            "entry_date": self.entry_date, "entry_price": self.entry_price,
            "exit_date": self.exit_date, "exit_price": self.exit_price, "return_pct": self.return_pct,
        }


def _fmt_date(ts: pd.Timestamp) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def _eval_start_index(index: pd.DatetimeIndex, eval_start: int | str | pd.Timestamp | None) -> int:
    if eval_start is None:
        return 0
    if isinstance(eval_start, (int, np.integer)):
        pos = int(eval_start)
    else:
        pos = int(index.searchsorted(pd.Timestamp(eval_start), side="left"))
    if not 0 <= pos < len(index):
        raise ValueError("eval_start veri aralığının içinde olmalıdır.")
    return pos


def run_backtest(df: pd.DataFrame, strategy: StrategyFn = ema_bollinger_strategy,
                  params: BacktestParams | None = None,
                  eval_start: int | str | pd.Timestamp | None = None) -> dict:
    """Stratejiyi `df` üzerinde çalıştırır; metrikler, işlem listesi ve özkaynak eğrisini döner.

    `eval_start` (satır numarası ya da tarih) verilirse öncesindeki mumlar yalnızca ısınma verisidir:
    strateji tüm geçmişi görür ama işlem, özkaynak, metrikler ve hizalı al-tut yalnızca `eval_start`
    mumundan itibaren sayılır. `eval_start` mumu değerlendirmenin 0. günüdür (o günün kapanış sinyali
    ertesi açılışta işlenir); böylece verilmediğinde (0) davranış önceki sürümle birebir aynıdır.
    """
    params = params or BacktestParams()
    df = df.sort_index()
    start = _eval_start_index(df.index, eval_start)
    opens = df["Open"].astype(float)
    closes = df["Close"].astype(float)
    n = len(df)
    daily_cash_factor = (1 + params.cash_yield_annual_pct / 100) ** (1 / params.periods_per_year)

    cash = params.initial_capital
    shares = 0.0
    entry_price: float | None = None
    entry_date: pd.Timestamp | None = None
    entry_cost: float | None = None
    pending_signal = TUT

    trades: list[Trade] = []
    equity_curve: list[dict[str, str | float]] = []
    days_in_market = 0

    for i in range(start, n):
        if i > start and cash > 0.0 and daily_cash_factor != 1.0:
            cash *= daily_cash_factor  # önceki kapanıştan bu yana nakitte bekleyen tutarın faizi
        if i > start and pending_signal != TUT:
            price = float(opens.iloc[i])
            if pending_signal == AL and shares == 0.0:
                fill_price = price * (1 + params.slippage_pct)
                entry_cost = cash  # komisyon, alınan pay sayısına yansıtılarak toplam maliyete dahil edilir
                shares = cash / (fill_price * (1 + params.commission_pct))
                cash = 0.0
                entry_price, entry_date = fill_price, df.index[i]
            elif pending_signal == SAT and shares > 0.0:
                fill_price = price * (1 - params.slippage_pct)
                cash = shares * fill_price * (1 - params.commission_pct)
                shares = 0.0
                return_pct = (cash / entry_cost - 1) * 100
                trades.append(Trade(_fmt_date(entry_date), round(entry_price, 6),
                                     _fmt_date(df.index[i]), round(fill_price, 6), round(return_pct, 4)))
                entry_price, entry_date, entry_cost = None, None, None

        if shares > 0.0:
            days_in_market += 1
        equity = cash + shares * float(closes.iloc[i])
        equity_curve.append({"time": _fmt_date(df.index[i]), "value": round(equity, 2)})

        # Strateji bugüne kadarki tüm veriyi (ısınma dahil) görür; gelecekteki satırlar asla verilmez.
        pending_signal = strategy(df.iloc[: i + 1]) if i >= params.min_lookback - 1 else TUT

    open_position = None
    if shares > 0.0:
        mark_price = float(closes.iloc[-1]) * (1 - params.slippage_pct)
        exit_cash = shares * mark_price * (1 - params.commission_pct)
        open_return_pct = (exit_cash / entry_cost - 1) * 100
        open_position = {
            "entry_date": _fmt_date(entry_date), "entry_price": round(entry_price, 6),
            "exit_date": _fmt_date(df.index[-1]), "exit_price": round(mark_price, 6),
            "return_pct": round(open_return_pct, 4),
        }

    aligned_start = max(params.min_lookback, start + 1) if start > 0 else params.min_lookback
    metrics = _compute_metrics(equity_curve, trades, opens.iloc[start:], closes.iloc[start:], n - start,
                               days_in_market, params, aligned_start - start)
    if open_position is not None and params.initial_capital > 0:
        # Açık pozisyon piyasa fiyatından işaretlenir (mark-to-market); bu metrik aynı pozisyonun
        # çıkış komisyonu ve kaymasıyla fiilen kapatılmış olduğu varsayımıyla toplam getiriyi verir.
        metrics["total_return_after_exit_costs_pct"] = round((exit_cash / params.initial_capital - 1) * 100, 4)
    return {
        "metrics": metrics,
        "trades": [t.as_dict() for t in trades],
        "equity_curve": equity_curve,
        "open_position": open_position,
    }


def _aligned_buy_hold_return_pct(opens: pd.Series, closes: pd.Series, n: int, params: BacktestParams,
                                 start_idx: int | None = None) -> float:
    """Stratejinin ilk işlem yapabildiği günün açılışından başlayan, aynı komisyon/kaymayı
    içeren al-ve-tut getirisi; stratejiyle adil bir karşılaştırma sağlar."""
    if start_idx is None:
        start_idx = params.min_lookback
    if n <= start_idx:
        return 0.0
    entry_fill = float(opens.iloc[start_idx]) * (1 + params.slippage_pct)
    entry_cost = entry_fill * (1 + params.commission_pct)
    if entry_cost <= 0:
        return 0.0
    exit_fill = float(closes.iloc[-1]) * (1 - params.slippage_pct)
    exit_cash = exit_fill * (1 - params.commission_pct)
    return (exit_cash / entry_cost - 1) * 100


def _compute_metrics(equity_curve: list[dict], trades: list[Trade], opens: pd.Series, closes: pd.Series, n: int,
                      days_in_market: int, params: BacktestParams,
                      aligned_start: int | None = None) -> dict[str, float | int]:
    values = np.array([pt["value"] for pt in equity_curve], dtype=float)

    if n == 0 or values[0] <= 0:
        total_return_pct = 0.0
        annualized_return_pct = 0.0
        max_drawdown_pct = 0.0
        sharpe_ratio = 0.0
    else:
        total_return_pct = (values[-1] / values[0] - 1) * 100
        years = n / params.periods_per_year
        if years > 0 and values[-1] > 0:
            annualized_return_pct = ((values[-1] / values[0]) ** (1 / years) - 1) * 100
        else:
            annualized_return_pct = 0.0

        running_max = np.maximum.accumulate(values)
        drawdowns = np.where(running_max > 0, values / running_max - 1, 0.0)
        max_drawdown_pct = float(drawdowns.min() * 100)

        daily_returns = np.diff(values) / values[:-1]
        daily_returns = daily_returns[np.isfinite(daily_returns)]
        if daily_returns.size > 1 and daily_returns.std(ddof=1) > 0:
            sharpe_ratio = float(daily_returns.mean() / daily_returns.std(ddof=1) * math.sqrt(params.periods_per_year))
        else:
            sharpe_ratio = 0.0

    trade_count = len(trades)
    wins = [t.return_pct for t in trades if t.return_pct > 0]
    losses = [t.return_pct for t in trades if t.return_pct <= 0]
    win_rate_pct = (len(wins) / trade_count * 100) if trade_count else 0.0
    avg_win_pct = float(np.mean(wins)) if wins else 0.0
    avg_loss_pct = float(np.mean(losses)) if losses else 0.0
    time_in_market_pct = (days_in_market / n * 100) if n else 0.0
    buy_hold_return_pct = (float(closes.iloc[-1] / closes.iloc[0] - 1) * 100) if n > 1 and closes.iloc[0] > 0 else 0.0
    buy_hold_aligned_return_pct = _aligned_buy_hold_return_pct(opens, closes, n, params, aligned_start)

    return {
        "total_return_pct": round(total_return_pct, 4),
        "annualized_return_pct": round(annualized_return_pct, 4),
        "max_drawdown_pct": round(max_drawdown_pct, 4),
        "sharpe_ratio": round(sharpe_ratio, 4),
        "trade_count": trade_count,
        "win_rate_pct": round(win_rate_pct, 2),
        "avg_win_pct": round(avg_win_pct, 4),
        "avg_loss_pct": round(avg_loss_pct, 4),
        "time_in_market_pct": round(time_in_market_pct, 2),
        "buy_hold_return_pct": round(buy_hold_return_pct, 4),
        "buy_hold_aligned_return_pct": round(buy_hold_aligned_return_pct, 4),
    }
