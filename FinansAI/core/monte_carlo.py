"""
core/monte_carlo.py
Geometrik Brownian Hareketi (GBM) + hibrit model beklentisi ile Monte Carlo simülasyonu.

    dS = μ S dt + σ S dW   →   S_{t+1} = S_t · exp((μ - σ²/2)Δt + σ√Δt · Z)

- σ: tarihsel günlük log getiri standart sapması
- μ: tarihsel ortalama log getiri ile hibrit modelin beklenen günlük log getirisinin
     `hybrid_weight` oranında harmanlanması (+ σ²/2 Itô düzeltmesi)
- Çıktı: 1.000 senaryo, %95 VaR / CVaR (tarihsel-simülasyon ve parametrik),
         beklenen getiri dağılımı ve yüzdelik bantlar.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import norm


@dataclass
class MonteCarloResult:
    paths: np.ndarray                 # (n_simulations, horizon + 1)
    dates: pd.DatetimeIndex           # horizon + 1 (ilk eleman = son gerçek gün)
    s0: float
    final_prices: np.ndarray
    returns: np.ndarray               # ufuk sonu basit getiriler
    confidence: float
    var: float                        # pozitif kayıp oranı (örn. 0.12 = %12)
    cvar: float
    var_parametric: float
    var_amount: float                 # yatırım tutarı üzerinden TL
    cvar_amount: float
    investment: float
    expected_return: float
    median_return: float
    prob_loss: float
    percentiles: pd.DataFrame         # index: dates | P5, P25, P50, P75, P95, Mean
    params: dict = field(default_factory=dict)

    def summary(self) -> dict:
        c = int(round(self.confidence * 100))
        return {
            "Başlangıç Fiyatı": self.s0,
            "Beklenen Fiyat": float(self.final_prices.mean()),
            "Medyan Fiyat": float(np.median(self.final_prices)),
            "Beklenen Getiri (%)": self.expected_return * 100,
            "Medyan Getiri (%)": self.median_return * 100,
            f"VaR %{c} (%)": self.var * 100,
            f"CVaR %{c} (%)": self.cvar * 100,
            f"Parametrik VaR %{c} (%)": self.var_parametric * 100,
            f"VaR %{c} (TL)": self.var_amount,
            f"CVaR %{c} (TL)": self.cvar_amount,
            "Zarar Olasılığı (%)": self.prob_loss * 100,
            "Senaryo Sayısı": int(self.paths.shape[0]),
            "Ufuk (gün)": int(self.paths.shape[1] - 1),
        }


class MonteCarloSimulator:
    def __init__(
        self,
        n_simulations: int = 1000,
        horizon: int = 30,
        confidence: float = 0.95,
        hybrid_weight: float = 0.5,
        vol_window: int | None = 252,
        random_state: int | None = 42,
    ) -> None:
        if not 0 < confidence < 1:
            raise ValueError("confidence (0, 1) aralığında olmalı.")
        if not 0 <= hybrid_weight <= 1:
            raise ValueError("hybrid_weight [0, 1] aralığında olmalı.")
        self.n_simulations = n_simulations
        self.horizon = horizon
        self.confidence = confidence
        self.hybrid_weight = hybrid_weight
        self.vol_window = vol_window
        self.random_state = random_state

    # ------------------------------------------------------------------ #
    def estimate_parameters(
        self, close: pd.Series, hybrid_daily_log_return: float | None = None
    ) -> dict:
        log_ret = np.log(close / close.shift(1)).dropna()
        if self.vol_window:
            log_ret = log_ret.tail(self.vol_window)
        if len(log_ret) < 20:
            raise ValueError("Parametre tahmini için en az 20 günlük getiri gerekli.")

        sigma = float(log_ret.std(ddof=1))
        mu_log_hist = float(log_ret.mean())
        if hybrid_daily_log_return is not None and np.isfinite(hybrid_daily_log_return):
            w = self.hybrid_weight
            mu_log = w * hybrid_daily_log_return + (1 - w) * mu_log_hist
        else:
            w, mu_log = 0.0, mu_log_hist

        return {
            "sigma_daily": sigma,
            "sigma_annual": sigma * np.sqrt(252),
            "mu_log_hist": mu_log_hist,
            "mu_log_hybrid": hybrid_daily_log_return,
            "mu_log_blend": mu_log,
            "mu_gbm": mu_log + 0.5 * sigma**2,     # GBM aritmetik drift
            "hybrid_weight_used": w,
        }

    def simulate(
        self,
        close: pd.Series,
        hybrid_daily_log_return: float | None = None,
        investment: float = 100_000.0,
    ) -> MonteCarloResult:
        close = close.dropna()
        params = self.estimate_parameters(close, hybrid_daily_log_return)
        mu, sigma = params["mu_gbm"], params["sigma_daily"]
        s0 = float(close.iloc[-1])
        n, T, dt = self.n_simulations, self.horizon, 1.0

        rng = np.random.default_rng(self.random_state)
        Z = rng.standard_normal((n, T))
        increments = (mu - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * Z
        log_paths = np.concatenate([np.zeros((n, 1)), np.cumsum(increments, axis=1)], axis=1)
        paths = s0 * np.exp(log_paths)

        final = paths[:, -1]
        returns = final / s0 - 1
        alpha = 1 - self.confidence

        var = float(-np.quantile(returns, alpha))
        tail = returns[returns <= -var]
        cvar = float(-tail.mean()) if tail.size else var
        drift_T = (mu - 0.5 * sigma**2) * T
        var_param = float(1 - np.exp(drift_T + sigma * np.sqrt(T) * norm.ppf(alpha)))

        last_date = pd.Timestamp(close.index[-1])
        dates = pd.DatetimeIndex(
            [last_date] + list(pd.bdate_range(last_date + pd.offsets.BDay(1), periods=T)), name="Date"
        )
        q = np.quantile(paths, [0.05, 0.25, 0.50, 0.75, 0.95], axis=0)
        percentiles = pd.DataFrame(
            {"P5": q[0], "P25": q[1], "P50": q[2], "P75": q[3], "P95": q[4], "Mean": paths.mean(axis=0)},
            index=dates,
        )

        return MonteCarloResult(
            paths=paths,
            dates=dates,
            s0=s0,
            final_prices=final,
            returns=returns,
            confidence=self.confidence,
            var=var,
            cvar=cvar,
            var_parametric=var_param,
            var_amount=var * investment,
            cvar_amount=cvar * investment,
            investment=investment,
            expected_return=float(returns.mean()),
            median_return=float(np.median(returns)),
            prob_loss=float((returns < 0).mean()),
            percentiles=percentiles,
            params=params,
        )

    def simulate_from_forecast(self, close: pd.Series, forecast_result, investment: float = 100_000.0) -> MonteCarloResult:
        """HybridPredictor ForecastResult nesnesinin beklentisiyle simülasyon."""
        return self.simulate(close, forecast_result.expected_daily_log_return, investment)
