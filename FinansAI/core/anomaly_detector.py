"""
core/anomaly_detector.py
Isolation Forest ile fiyat ve hacimdeki olağandışı sıçramaları / olası
manipülasyonları tespit eden ve her güne 0-1 arası anomali skoru atayan modül.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler


class AnomalyDetector:
    """
    Özellikler (her gün için, önceki `window` günlük referansa göre):
      - ret_z      : log getirinin z-skoru
      - vol_z      : log hacmin z-skoru
      - vol_change : log hacim değişimi
      - range_z    : gün içi aralığın (H-L)/C z-skoru
      - gap        : açılış boşluğu log(Open / önceki Close)
      - ret        : ham log getiri
    """

    FEATURES = ["ret", "ret_z", "vol_z", "vol_change", "range_z", "gap"]

    def __init__(
        self,
        contamination: float = 0.03,
        n_estimators: int = 300,
        window: int = 20,
        z_threshold: float = 2.5,
        random_state: int = 42,
    ) -> None:
        self.contamination = contamination
        self.n_estimators = n_estimators
        self.window = window
        self.z_threshold = z_threshold
        self.random_state = random_state
        self.model: IsolationForest | None = None
        self.scaler: RobustScaler | None = None
        self.result_: pd.DataFrame | None = None

    # ------------------------------------------------------------------ #
    def _rolling_z(self, s: pd.Series) -> pd.Series:
        """Bugünü dışarıda bırakan (look-ahead'siz) yuvarlanan z-skoru."""
        ref = s.shift(1).rolling(self.window, min_periods=self.window // 2)
        return (s - ref.mean()) / ref.std().replace(0, np.nan)

    def build_features(self, df: pd.DataFrame) -> pd.DataFrame:
        close, volume = df["Close"], df["Volume"].clip(lower=0)
        log_ret = np.log(close / close.shift(1))
        log_vol = np.log1p(volume)
        day_range = (df["High"] - df["Low"]) / close

        f = pd.DataFrame(index=df.index)
        f["ret"] = log_ret
        f["ret_z"] = self._rolling_z(log_ret)
        if (volume > 0).mean() >= 0.8:
            f["vol_z"] = self._rolling_z(log_vol)
            f["vol_change"] = log_vol.diff()
        else:  # döviz/endeks gibi hacim verisi olmayan varlıklar: yalnızca fiyat tabanlı tespit
            f["vol_z"] = 0.0
            f["vol_change"] = 0.0
        f["range_z"] = self._rolling_z(day_range)
        f["gap"] = np.log(df["Open"] / close.shift(1))
        return f.replace([np.inf, -np.inf], np.nan).dropna()

    # ------------------------------------------------------------------ #
    def fit(self, df: pd.DataFrame) -> "AnomalyDetector":
        feats = self.build_features(df)
        if len(feats) < 30:
            raise ValueError("Anomali tespiti için en az ~50 günlük veri gerekli.")
        self.scaler = RobustScaler().fit(feats[self.FEATURES])
        self.model = IsolationForest(
            n_estimators=self.n_estimators,
            contamination=self.contamination,
            random_state=self.random_state,
            n_jobs=-1,
        ).fit(self.scaler.transform(feats[self.FEATURES]))
        return self

    def score(self, df: pd.DataFrame) -> pd.DataFrame:
        """Her güne anomali skoru, etiket ve tür atar; orijinal sütunlarla birlikte döner."""
        if self.model is None or self.scaler is None:
            raise RuntimeError("Önce fit() çağrılmalı.")
        feats = self.build_features(df)
        X = self.scaler.transform(feats[self.FEATURES])

        raw = -self.model.decision_function(X)           # büyük = daha anormal
        lo, hi = raw.min(), raw.max()
        norm = (raw - lo) / (hi - lo) if hi > lo else np.zeros_like(raw)
        is_anom = self.model.predict(X) == -1

        out = df.copy()
        out["Anomaly_Raw"] = pd.Series(raw, index=feats.index)
        out["Anomaly_Score"] = pd.Series(norm, index=feats.index)
        out["Is_Anomaly"] = pd.Series(is_anom, index=feats.index).reindex(out.index, fill_value=False).astype(bool)
        out["Ret_Z"] = feats["ret_z"]
        out["Volume_Z"] = feats["vol_z"]
        out["Anomaly_Type"] = ""
        types = feats.apply(self._classify, axis=1)
        out.loc[feats.index[is_anom], "Anomaly_Type"] = types[is_anom].values
        self.result_ = out
        return out

    def fit_predict(self, df: pd.DataFrame) -> pd.DataFrame:
        return self.fit(df).score(df)

    # ------------------------------------------------------------------ #
    def _classify(self, row: pd.Series) -> str:
        price_spike = abs(row["ret_z"]) >= self.z_threshold or abs(row["range_z"]) >= self.z_threshold
        volume_spike = row["vol_z"] >= self.z_threshold
        direction = "Yükseliş" if row["ret"] > 0 else "Düşüş"
        if price_spike and volume_spike:
            return f"Fiyat + Hacim Sıçraması ({direction}) — olası manipülasyon"
        if volume_spike:
            return "Hacim Sıçraması (fiyat sabit) — olası birikim/dağıtım"
        if price_spike:
            return f"Fiyat Sıçraması ({direction})"
        if abs(row["gap"]) > 0.03:
            return f"Açılış Boşluğu ({direction})"
        return "Çok Boyutlu Sapma"

    def get_anomalies(self, top_n: int | None = None) -> pd.DataFrame:
        if self.result_ is None:
            raise RuntimeError("Önce score() / fit_predict() çağrılmalı.")
        cols = ["Close", "Volume", "Ret_Z", "Volume_Z", "Anomaly_Score", "Anomaly_Type"]
        anom = self.result_[self.result_["Is_Anomaly"]][cols].sort_values("Anomaly_Score", ascending=False)
        return anom.head(top_n) if top_n else anom

    def summary(self) -> dict:
        if self.result_ is None:
            raise RuntimeError("Önce score() / fit_predict() çağrılmalı.")
        r = self.result_
        anom = r[r["Is_Anomaly"]]
        return {
            "total_days": int(r["Anomaly_Score"].notna().sum()),
            "anomaly_count": int(len(anom)),
            "anomaly_ratio": float(len(anom) / max(r["Anomaly_Score"].notna().sum(), 1)),
            "last_score": float(r["Anomaly_Score"].dropna().iloc[-1]),
            "last_is_anomaly": bool(r["Is_Anomaly"].iloc[-1]),
            "type_counts": anom["Anomaly_Type"].value_counts().to_dict(),
        }
