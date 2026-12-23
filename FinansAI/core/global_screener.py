"""
core/global_screener.py
Küresel Fırsat Tarayıcı: seçili kategorilerdeki varlıkları Hibrit AI + Isolation Forest + Monte Carlo
ile tarar ve en iyi N fırsatı (varsayılan 5) skorlayarak döndürür.

Fırsat skoru (0-100, yüksek = daha iyi):
    risk_ayarlı  = tanh( beklenen_getiri% / ufuk_volatilitesi% )          (-1, 1)
    güvenlik     = (1 - anomali_skoru) × (1 - 0,5 · min(son_20g_anomali / 5, 1))
    güvenilirlik = clip(yön_doğruluğu / 50, 0,5, 1,5) / 1,5
    skor         = 100 × max(risk_ayarlı, 0) × güvenlik × güvenilirlik
Uygunluk: beklenen getiri > 0, son gün anomali YOK, VaR ≤ `max_var`.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from core.anomaly_detector import AnomalyDetector
from core.data_loader import fetch_stock_data
from core.global_assets import AssetInfo, asset_info, list_assets
from core.hybrid_predictor import HybridPredictor
from core.monte_carlo import MonteCarloSimulator

logger = logging.getLogger(__name__)

RESULT_COLUMNS = [
    "Symbol", "Name", "Category", "Currency", "Last_Price", "Expected_Return_Pct", "Horizon_Vol_Pct",
    "Anomaly_Score", "Is_Anomaly", "Recent_Anomalies", "Directional_Acc", "VaR_Pct", "Prob_Loss_Pct",
    "Risk_Adjusted", "Safety", "Reliability", "Score", "Eligible", "Data_Source",
]


def opportunity_score(
    expected_return_pct: float,
    horizon_vol_pct: float,
    anomaly_score: float,
    recent_anomalies: int = 0,
    directional_acc: float = 50.0,
) -> tuple[float, float, float, float]:
    """Dönüş: (skor 0-100, risk_ayarlı, güvenlik, güvenilirlik)."""
    vol = max(float(horizon_vol_pct), 1e-6)
    risk_adj = math.tanh(float(expected_return_pct) / vol)
    a = 0.0 if anomaly_score is None or not np.isfinite(anomaly_score) else float(np.clip(anomaly_score, 0, 1))
    safety = (1 - a) * (1 - 0.5 * min(recent_anomalies / 5, 1.0))
    acc = 50.0 if directional_acc is None or not np.isfinite(directional_acc) else float(directional_acc)
    reliability = float(np.clip(acc / 50, 0.5, 1.5)) / 1.5
    score = 100 * max(risk_adj, 0.0) * safety * reliability
    return score, risk_adj, safety, reliability


@dataclass
class ScreenResult:
    table: pd.DataFrame                      # taranan tüm varlıklar (skora göre sıralı)
    top: pd.DataFrame                        # uygun en iyi N fırsat
    errors: dict[str, str] = field(default_factory=dict)
    params: dict = field(default_factory=dict)


class GlobalScreener:
    def __init__(
        self,
        period: str = "2y",
        horizon: int = 10,
        use_lstm: bool = False,
        contamination: float = 0.03,
        n_simulations: int = 500,
        top_n: int = 5,
        max_var: float = 0.35,
        force_synthetic: bool = False,
        random_state: int = 42,
    ) -> None:
        self.period = period
        self.horizon = horizon
        self.use_lstm = use_lstm
        self.contamination = contamination
        self.n_simulations = n_simulations
        self.top_n = top_n
        self.max_var = max_var
        self.force_synthetic = force_synthetic
        self.random_state = random_state

    # ------------------------------------------------------------------ #
    def analyze_asset(self, asset: AssetInfo | str, df: pd.DataFrame | None = None) -> dict:
        """Tek varlık için hibrit tahmin, anomali ve Monte Carlo metrikleri + fırsat skoru."""
        info = asset if isinstance(asset, AssetInfo) else asset_info(asset)
        source = "provided"
        if df is None:
            df, source = fetch_stock_data(info.symbol, self.period, force_synthetic=self.force_synthetic)

        anomaly = AnomalyDetector(contamination=self.contamination, random_state=self.random_state).fit_predict(df)
        fc = HybridPredictor(horizon=self.horizon, use_lstm=self.use_lstm,
                             random_state=self.random_state).fit_predict(df)
        mc = MonteCarloSimulator(n_simulations=self.n_simulations, horizon=self.horizon,
                                 random_state=self.random_state).simulate_from_forecast(df["Close"], fc)

        exp_ret = fc.expected_return * 100
        horizon_vol = mc.params["sigma_daily"] * math.sqrt(self.horizon) * 100
        a_score = anomaly["Anomaly_Score"].dropna()
        a_last = float(a_score.iloc[-1]) if len(a_score) else float("nan")
        is_anom = bool(anomaly["Is_Anomaly"].iloc[-1])
        recent = int(anomaly["Is_Anomaly"].tail(20).sum())
        acc = float(fc.metrics.get("Hybrid", {}).get("Directional_Acc", 50.0))
        score, risk_adj, safety, rel = opportunity_score(exp_ret, horizon_vol, a_last, recent, acc)
        eligible = exp_ret > 0 and not is_anom and mc.var <= self.max_var

        return {
            "Symbol": info.symbol, "Name": info.name, "Category": info.category, "Currency": info.quote_currency,
            "Last_Price": float(df["Close"].iloc[-1]), "Expected_Return_Pct": exp_ret, "Horizon_Vol_Pct": horizon_vol,
            "Anomaly_Score": a_last, "Is_Anomaly": is_anom, "Recent_Anomalies": recent, "Directional_Acc": acc,
            "VaR_Pct": mc.var * 100, "Prob_Loss_Pct": mc.prob_loss * 100, "Risk_Adjusted": risk_adj,
            "Safety": safety, "Reliability": rel, "Score": score if eligible else 0.0, "Eligible": eligible,
            "Data_Source": source,
        }

    def scan(
        self,
        categories: list[str] | None = None,
        symbols: list[str] | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> ScreenResult:
        """
        Kategorilerdeki (ve/veya ek `symbols` listesindeki) varlıkları tarar.
        Tek varlık hatası taramayı durdurmaz; `errors` içinde raporlanır.
        """
        assets: list[AssetInfo] = list_assets(categories) if categories or not symbols else []
        seen = {a.symbol for a in assets}
        for s in symbols or []:
            info = asset_info(s)
            if info.symbol not in seen:
                assets.append(info)
                seen.add(info.symbol)

        rows, errors = [], {}
        for i, a in enumerate(assets):
            if progress:
                progress(i, len(assets), a.symbol)
            try:
                rows.append(self.analyze_asset(a))
            except Exception as exc:
                logger.warning("Tarama hatası (%s): %s", a.symbol, exc)
                errors[a.symbol] = str(exc)
        if progress:
            progress(len(assets), len(assets), "")

        table = pd.DataFrame(rows, columns=RESULT_COLUMNS)
        if not table.empty:
            table = table.sort_values(["Eligible", "Score", "Expected_Return_Pct"], ascending=False, ignore_index=True)
        top = table[table["Eligible"] & (table["Score"] > 0)].head(self.top_n).reset_index(drop=True)
        return ScreenResult(table, top, errors, {
            "categories": categories, "symbols": symbols, "period": self.period, "horizon": self.horizon,
            "use_lstm": self.use_lstm, "top_n": self.top_n, "max_var": self.max_var,
        })
