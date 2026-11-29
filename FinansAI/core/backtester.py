"""
core/backtester.py
Hibrit AI + Isolation Forest stratejisinin walk-forward (ileriye doğru kayan) backtest motoru.

Strateji (gün t kapanışında karar, t+1 açılışında işlem):
  - Model ve anomali dedektörü her `retrain_every` günde yalnızca o güne kadarki veriyle
    yeniden eğitilir (look-ahead yok).
  - Pozisyon yoksa: hibrit beklenen log getiri > `min_edge` ise ve gün t anomali DEĞİLSE alım.
    Anomali günü alım bloklanır.
  - Pozisyon boyutu: Hibrit beklenti + Monte Carlo %95 VaR (core.position_sizing).
  - Pozisyon varsa: gün içi Stop-Loss (%3) / Take-Profit (%7) kontrolü; aynı gün ikisi birden
    tetiklenirse muhafazakâr olarak Stop-Loss varsayılır. Beklenti < -`exit_edge` ise çıkış.
  - Komisyon + kayma (slippage) her işlemde uygulanır.
Metrikler: Toplam Getiri %, Win Rate, Sharpe, Maksimum Düşüş, al-tut karşılaştırması.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core.anomaly_detector import AnomalyDetector
from core.data_loader import OHLCV
from core.hybrid_predictor import HybridPredictor
from core.monte_carlo import MonteCarloSimulator
from core.global_assets import floor_lot, lot_step
from core.position_sizing import (
    DEFAULT_MAX_FRACTION,
    DEFAULT_RISK_BUDGET,
    compute_position_fraction,
)

logger = logging.getLogger(__name__)

TRADING_DAYS = 252


@dataclass
class BacktestResult:
    ticker: str
    equity_curve: pd.Series             # günlük özsermaye (TL)
    benchmark_curve: pd.Series          # aynı sermayeyle al-tut (TL)
    trades: pd.DataFrame                # kapanan işlemler
    signals: pd.DataFrame               # günlük tahmin / anomali / karar kaydı
    metrics: dict[str, float]
    params: dict = field(default_factory=dict)

    @property
    def cumulative_return(self) -> pd.Series:
        """Kümülatif getiri eğrisi (oran)."""
        return self.equity_curve / self.equity_curve.iloc[0] - 1


def max_drawdown(equity: pd.Series) -> float:
    """Maksimum düşüş (pozitif oran, örn. 0.15 = %15)."""
    peak = equity.cummax()
    return float(-(equity / peak - 1).min()) if len(equity) else 0.0


def sharpe_ratio(equity: pd.Series, risk_free_annual: float = 0.0) -> float:
    """Günlük getirilerden yıllıklandırılmış Sharpe oranı."""
    rets = equity.pct_change().dropna()
    excess = rets - risk_free_annual / TRADING_DAYS
    std = excess.std(ddof=1)
    if len(excess) < 2 or not np.isfinite(std) or std < 1e-12:
        return 0.0
    return float(excess.mean() / std * np.sqrt(TRADING_DAYS))


class Backtester:
    def __init__(
        self,
        initial_capital: float = 100_000.0,
        min_train: int = 300,
        retrain_every: int = 20,
        commission: float = 0.001,
        slippage: float = 0.0005,
        stop_loss_pct: float = 0.03,
        take_profit_pct: float = 0.07,
        min_edge: float = 0.0,
        exit_edge: float = 0.0,
        risk_budget: float = DEFAULT_RISK_BUDGET,
        max_fraction: float = DEFAULT_MAX_FRACTION,
        var_horizon: int = 10,
        n_simulations: int = 1000,
        use_lstm: bool = False,
        predictor_params: dict | None = None,
        anomaly_params: dict | None = None,
        risk_free_annual: float = 0.0,
        random_state: int = 42,
    ) -> None:
        self.initial_capital = initial_capital
        self.min_train = min_train
        self.retrain_every = max(int(retrain_every), 1)
        self.commission = commission
        self.slippage = slippage
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.min_edge = min_edge
        self.exit_edge = exit_edge
        self.risk_budget = risk_budget
        self.max_fraction = max_fraction
        self.var_horizon = var_horizon
        self.n_simulations = n_simulations
        self.use_lstm = use_lstm
        self.predictor_params = predictor_params or {}
        self.anomaly_params = anomaly_params or {}
        self.risk_free_annual = risk_free_annual
        self.random_state = random_state

    # ------------------------------------------------------------------ #
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Walk-forward eğitimle her gün için tahmin ve anomali bayrağı üretir."""
        n = len(df)
        if n < self.min_train + 2:
            raise ValueError(f"Backtest için en az {self.min_train + 2} gün gerekli (mevcut: {n}).")

        blocks = []
        for start in range(self.min_train, n, self.retrain_every):
            end = min(start + self.retrain_every, n)
            train = df.iloc[: start + 1]
            window = df.iloc[:end]

            predictor = HybridPredictor(
                use_lstm=self.use_lstm, random_state=self.random_state, **self.predictor_params
            ).fit(train)
            preds = predictor.predict_returns(window)["Hybrid"]

            detector = AnomalyDetector(random_state=self.random_state, **self.anomaly_params).fit(train)
            scored = detector.score(window)

            idx = df.index[start:end]
            blocks.append(pd.DataFrame({
                "Pred_LogReturn": preds.reindex(idx),
                "Is_Anomaly": scored["Is_Anomaly"].reindex(idx).fillna(False).astype(bool),
                "Anomaly_Score": scored["Anomaly_Score"].reindex(idx),
            }, index=idx))
        return pd.concat(blocks)

    def _var_for(self, close: pd.Series, pred: float) -> tuple[float, float]:
        mc = MonteCarloSimulator(
            n_simulations=self.n_simulations, horizon=self.var_horizon, random_state=self.random_state
        ).simulate(close, hybrid_daily_log_return=pred)
        return mc.var, mc.params["sigma_daily"]

    # ------------------------------------------------------------------ #
    def run(self, df: pd.DataFrame, ticker: str = "") -> BacktestResult:
        df = df[OHLCV].dropna()
        signals = self.generate_signals(df)
        cost = self.commission + self.slippage
        step = lot_step(ticker) if ticker else 1.0     # kripto / gram altın kesirli lot

        cash, qty = float(self.initial_capital), 0
        entry_price = entry_cost = sl = tp = 0.0
        entry_date = None
        pending: dict | None = None
        trades, equity, actions = [], {}, {}
        blocked = 0

        def close_position(date, price, reason):
            nonlocal cash, qty
            proceeds = qty * price * (1 - cost)
            pnl = proceeds - entry_cost
            trades.append({
                "Entry_Date": entry_date, "Exit_Date": date, "Quantity": qty,
                "Entry_Price": entry_price, "Exit_Price": price,
                "PnL": pnl, "Return_Pct": pnl / entry_cost * 100, "Exit_Reason": reason,
            })
            cash += proceeds
            qty = 0

        dates = signals.index
        for i, date in enumerate(dates):
            o, h, l, c = (float(df.at[date, k]) for k in ("Open", "High", "Low", "Close"))

            # 1) Önceki kapanıştaki kararı açılışta uygula
            if pending is not None:
                if pending["side"] == "BUY" and qty == 0:
                    equity_now = cash
                    q = floor_lot(pending["fraction"] * equity_now / (o * (1 + cost)), step)
                    if q > 0:
                        entry_cost = q * o * (1 + cost)
                        cash -= entry_cost
                        qty, entry_price, entry_date = q, o, date
                        sl = o * (1 - self.stop_loss_pct)
                        tp = o * (1 + self.take_profit_pct)
                elif pending["side"] == "SELL" and qty > 0:
                    close_position(date, o, "AI satış sinyali")
                pending = None

            # 2) Gün içi Stop-Loss / Take-Profit
            if qty > 0:
                if o <= sl:
                    close_position(date, o, "Stop-Loss (gap)")
                elif l <= sl:
                    close_position(date, sl, "Stop-Loss")
                elif o >= tp:
                    close_position(date, o, "Take-Profit (gap)")
                elif h >= tp:
                    close_position(date, tp, "Take-Profit")

            equity[date] = cash + qty * c

            # 3) Kapanışta yeni karar (son gün hariç: ertesi açılış yok)
            if i == len(dates) - 1:
                break
            pred = float(signals.at[date, "Pred_LogReturn"])
            action = "HOLD"
            if not np.isfinite(pred):
                action = "NO_SIGNAL"
            elif qty > 0:
                if pred < -self.exit_edge:
                    pending, action = {"side": "SELL"}, "SELL"
            elif pred > self.min_edge:
                if bool(signals.at[date, "Is_Anomaly"]):
                    blocked += 1
                    action = "BLOCKED_ANOMALY"
                else:
                    var, sigma = self._var_for(df["Close"].loc[:date], pred)
                    sizing = compute_position_fraction(
                        pred, sigma, var, self.risk_budget, self.max_fraction, min_edge=self.min_edge
                    )
                    if sizing.fraction > 0:
                        pending, action = {"side": "BUY", "fraction": sizing.fraction}, "BUY"
            actions[date] = action

        # Backtest sonunda açık pozisyonu kapanıştan kapat (metrikler için)
        last = dates[-1]
        if qty > 0:
            close_position(last, float(df.at[last, "Close"]), "Backtest sonu")
            equity[last] = cash

        eq = pd.Series(equity, name="Equity").sort_index()
        bench = self.initial_capital * df["Close"].loc[eq.index] / float(df["Close"].loc[eq.index[0]])
        trades_df = pd.DataFrame(trades)
        signals["Action"] = pd.Series(actions).reindex(signals.index).fillna("HOLD")

        n_trades = len(trades_df)
        wins = int((trades_df["PnL"] > 0).sum()) if n_trades else 0
        gross_win = float(trades_df.loc[trades_df["PnL"] > 0, "PnL"].sum()) if n_trades else 0.0
        gross_loss = float(-trades_df.loc[trades_df["PnL"] < 0, "PnL"].sum()) if n_trades else 0.0
        years = max(len(eq) / TRADING_DAYS, 1e-9)
        total_ret = float(eq.iloc[-1] / self.initial_capital - 1)
        n_buy_signals = int((signals["Action"] == "BUY").sum())

        metrics = {
            "Toplam Getiri (%)": total_ret * 100,
            "Yıllık Getiri (%)": ((1 + total_ret) ** (1 / years) - 1) * 100 if total_ret > -1 else -100.0,
            "Al-Tut Getirisi (%)": float(bench.iloc[-1] / self.initial_capital - 1) * 100,
            "Win Rate (%)": wins / n_trades * 100 if n_trades else 0.0,
            "Sharpe Oranı": sharpe_ratio(eq, self.risk_free_annual),
            "Maksimum Düşüş (%)": max_drawdown(eq) * 100,
            "Al-Tut Maks. Düşüş (%)": max_drawdown(bench) * 100,
            "İşlem Sayısı": float(n_trades),
            "Ortalama İşlem Getirisi (%)": float(trades_df["Return_Pct"].mean()) if n_trades else 0.0,
            "Profit Factor": gross_win / gross_loss if gross_loss > 0 else (np.inf if gross_win > 0 else 0.0),
            "Anomali ile Bloklanan Alım": float(blocked),
            "Alım Sinyali Sayısı": float(n_buy_signals),
            "Son Bakiye (TL)": float(eq.iloc[-1]),
        }
        return BacktestResult(
            ticker=ticker,
            equity_curve=eq,
            benchmark_curve=bench.rename("Buy_Hold"),
            trades=trades_df,
            signals=signals,
            metrics=metrics,
            params={
                "min_train": self.min_train, "retrain_every": self.retrain_every,
                "stop_loss_pct": self.stop_loss_pct, "take_profit_pct": self.take_profit_pct,
                "commission": self.commission, "slippage": self.slippage, "use_lstm": self.use_lstm,
            },
        )
