"""
core/hybrid_predictor.py
Dinamik Hibrit Tahmin Sistemi: XGBoost + LSTM.

- Hedef: bir sonraki günün log getirisi  r_{t+1} = ln(C_{t+1} / C_t)
- İki model aynı özellik seti üzerinde eğitilir (XGBoost: tablo, LSTM: `lookback` günlük dizi).
- Doğrulama setinin son `recent_window` gününde fiyat bazlı RMSE hesaplanır ve ağırlıklar
  ters-kare RMSE ile dinamik belirlenir:  w_i = (1/RMSE_i²) / Σ_j (1/RMSE_j²)
- Çok adımlı tahmin özyinelemeli (recursive) yapılır: her adımda tahmin edilen fiyat
  geçmişe eklenir, indikatörler yeniden hesaplanır.
"""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from core.data_loader import OHLCV, add_indicators

logger = logging.getLogger(__name__)

try:
    from xgboost import XGBRegressor

    _HAS_XGB = True
except ImportError:  # pragma: no cover
    from sklearn.ensemble import HistGradientBoostingRegressor

    _HAS_XGB = False

try:
    import torch
    from torch import nn

    _HAS_TORCH = True
except ImportError:  # pragma: no cover
    _HAS_TORCH = False


RET_LAGS = (1, 2, 3, 4, 5)

FEATURE_COLS = [
    "LogReturn", *[f"Ret_Lag{k}" for k in RET_LAGS],
    "RSI_Norm", "MACD_Norm", "MACD_Hist_Norm", "BB_PctB", "BB_Width",
    "Volatility_20", "Daily_Range", "Volume_Ratio", "Volume_Change",
    "MA5_Ratio", "MA20_Ratio", "Momentum_10",
    "EMA9_Ratio", "EMA21_Ratio", "EMA_Cross", "ATR_Norm",
]


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """OHLCV verisinden ölçekten bağımsız model özellikleri ve hedefi üretir."""
    d = add_indicators(df[OHLCV])
    c = d["Close"]
    lr = d["LogReturn"]

    f = pd.DataFrame(index=d.index)
    f["LogReturn"] = lr
    for k in RET_LAGS:  # 1-5 günlük gecikmeli log getiriler
        f[f"Ret_Lag{k}"] = lr.shift(k)
    f["RSI_Norm"] = d["RSI"] / 100 - 0.5
    f["MACD_Norm"] = d["MACD"] / c
    f["MACD_Hist_Norm"] = d["MACD_Hist"] / c
    f["BB_PctB"] = d["BB_PctB"]
    f["BB_Width"] = d["BB_Width"]
    f["Volatility_20"] = d["Volatility_20"]
    f["Daily_Range"] = d["Daily_Range"]
    vol = d["Volume"].replace(0, np.nan)
    f["Volume_Ratio"] = np.log(vol / vol.rolling(20, min_periods=5).mean())
    f["MA5_Ratio"] = c / c.rolling(5).mean() - 1
    f["MA20_Ratio"] = c / c.rolling(20).mean() - 1
    f["Momentum_10"] = np.log(c / c.shift(10))
    # EMA(9)/EMA(21): fiyata göre normalize edilmiş uzaklık ve kesişim farkı
    f["EMA9_Ratio"] = c / d["EMA_9"] - 1
    f["EMA21_Ratio"] = c / d["EMA_21"] - 1
    f["EMA_Cross"] = d["EMA_9"] / d["EMA_21"] - 1
    # ATR(14) fiyata oranlanır (ölçekten bağımsız volatilite)
    f["ATR_Norm"] = d["ATR_14"] / c
    # Hacim değişim oranı: uç değerleri bastırmak için log(1+x)
    f["Volume_Change"] = np.log1p(d["Volume_Change"].clip(lower=-0.95))
    f = f.replace([np.inf, -np.inf], np.nan)
    f["Volume_Ratio"] = f["Volume_Ratio"].fillna(0.0)
    f["Volume_Change"] = f["Volume_Change"].fillna(0.0)

    f["Target"] = lr.shift(-1)
    f["Close"] = c
    return f


# --------------------------------------------------------------------------- #
# LSTM (PyTorch)
# --------------------------------------------------------------------------- #
if _HAS_TORCH:

    class _LSTMNet(nn.Module):
        def __init__(self, n_features: int, hidden: int, layers: int, dropout: float) -> None:
            super().__init__()
            self.lstm = nn.LSTM(
                n_features, hidden, num_layers=layers, batch_first=True,
                dropout=dropout if layers > 1 else 0.0,
            )
            self.head = nn.Sequential(nn.Linear(hidden, 32), nn.ReLU(), nn.Dropout(dropout), nn.Linear(32, 1))

        def forward(self, x: "torch.Tensor") -> "torch.Tensor":
            out, _ = self.lstm(x)
            return self.head(out[:, -1, :]).squeeze(-1)


class LSTMRegressor:
    """Dizi → skaler getiri regresörü (erken durdurma destekli)."""

    def __init__(
        self,
        hidden: int = 64,
        layers: int = 2,
        dropout: float = 0.2,
        epochs: int = 60,
        lr: float = 1e-3,
        batch_size: int = 32,
        patience: int = 8,
        random_state: int = 42,
    ) -> None:
        if not _HAS_TORCH:
            raise ImportError("LSTM için PyTorch gerekli: pip install torch")
        self.hidden, self.layers, self.dropout = hidden, layers, dropout
        self.epochs, self.lr, self.batch_size, self.patience = epochs, lr, batch_size, patience
        self.random_state = random_state
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.net: _LSTMNet | None = None
        self.y_scale_ = 1.0
        self.best_epoch_: int | None = None

    def fit(self, X_seq: np.ndarray, y: np.ndarray, fixed_epochs: int | None = None) -> "LSTMRegressor":
        torch.manual_seed(self.random_state)
        np.random.seed(self.random_state)

        self.y_scale_ = float(np.std(y)) or 1.0
        X_t = torch.tensor(X_seq, dtype=torch.float32, device=self.device)
        y_t = torch.tensor(y / self.y_scale_, dtype=torch.float32, device=self.device)

        if fixed_epochs is None:  # erken durdurma için zaman sıralı holdout
            n_hold = max(int(len(X_t) * 0.1), 10)
            X_tr, y_tr, X_ho, y_ho = X_t[:-n_hold], y_t[:-n_hold], X_t[-n_hold:], y_t[-n_hold:]
            epochs = self.epochs
        else:
            X_tr, y_tr, X_ho, y_ho = X_t, y_t, None, None
            epochs = fixed_epochs

        self.net = _LSTMNet(X_seq.shape[2], self.hidden, self.layers, self.dropout).to(self.device)
        opt = torch.optim.Adam(self.net.parameters(), lr=self.lr, weight_decay=1e-5)
        loss_fn = nn.HuberLoss(delta=1.0)
        gen = torch.Generator(device="cpu").manual_seed(self.random_state)

        best_loss, best_state, best_epoch, bad = np.inf, None, epochs, 0
        for epoch in range(1, epochs + 1):
            self.net.train()
            perm = torch.randperm(len(X_tr), generator=gen).to(self.device)
            for i in range(0, len(X_tr), self.batch_size):
                idx = perm[i : i + self.batch_size]
                opt.zero_grad()
                loss = loss_fn(self.net(X_tr[idx]), y_tr[idx])
                loss.backward()
                nn.utils.clip_grad_norm_(self.net.parameters(), 1.0)
                opt.step()

            if X_ho is not None:
                self.net.eval()
                with torch.no_grad():
                    ho_loss = loss_fn(self.net(X_ho), y_ho).item()
                if ho_loss < best_loss - 1e-6:
                    best_loss, best_epoch, bad = ho_loss, epoch, 0
                    best_state = copy.deepcopy(self.net.state_dict())
                else:
                    bad += 1
                    if bad >= self.patience:
                        break

        if best_state is not None:
            self.net.load_state_dict(best_state)
        self.best_epoch_ = best_epoch
        return self

    def predict(self, X_seq: np.ndarray) -> np.ndarray:
        if self.net is None:
            raise RuntimeError("LSTM eğitilmedi.")
        self.net.eval()
        with torch.no_grad():
            X_t = torch.tensor(X_seq, dtype=torch.float32, device=self.device)
            return self.net(X_t).cpu().numpy() * self.y_scale_


# --------------------------------------------------------------------------- #
# Sonuç nesnesi
# --------------------------------------------------------------------------- #
@dataclass
class ForecastResult:
    forecast: pd.DataFrame                  # index: Date | XGBoost, LSTM, Hybrid (fiyat)
    validation: pd.DataFrame                # index: Date | Actual, XGBoost, LSTM, Hybrid (fiyat)
    weights: dict[str, float]
    metrics: dict[str, dict[str, float]]
    last_close: float
    last_date: pd.Timestamp
    horizon: int
    feature_importance: pd.Series = field(default_factory=pd.Series)

    @property
    def expected_return(self) -> float:
        """Ufuk sonu beklenen basit getiri (hibrit)."""
        return float(self.forecast["Hybrid"].iloc[-1] / self.last_close - 1)

    @property
    def expected_daily_log_return(self) -> float:
        """Monte Carlo drift'i için günlük ortalama beklenen log getiri."""
        return float(np.log(self.forecast["Hybrid"].iloc[-1] / self.last_close) / self.horizon)


# --------------------------------------------------------------------------- #
# Hibrit tahminci
# --------------------------------------------------------------------------- #
class HybridPredictor:
    def __init__(
        self,
        lookback: int = 20,
        val_size: int = 60,
        recent_window: int = 30,
        horizon: int = 10,
        xgb_params: dict | None = None,
        lstm_params: dict | None = None,
        refit_full: bool = True,
        use_lstm: bool | None = None,
        random_state: int = 42,
    ) -> None:
        self.lookback = lookback
        self.val_size = val_size
        self.recent_window = min(recent_window, val_size)
        self.horizon = horizon
        self.refit_full = refit_full
        self.random_state = random_state
        self.xgb_params = {
            "n_estimators": 400, "max_depth": 3, "learning_rate": 0.03,
            "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 3,
            "reg_lambda": 1.0, "objective": "reg:squarederror",
            "random_state": random_state, "n_jobs": -1,
            **(xgb_params or {}),
        }
        self.lstm_params = {"random_state": random_state, **(lstm_params or {})}
        # None → PyTorch varsa LSTM açık; False → yalnızca XGBoost (hızlı backtest için)
        self.use_lstm = _HAS_TORCH if use_lstm is None else (bool(use_lstm) and _HAS_TORCH)

        self.xgb_model = None
        self.lstm_model: LSTMRegressor | None = None
        self.scaler: StandardScaler | None = None
        self.weights: dict[str, float] = {}
        self.metrics: dict[str, dict[str, float]] = {}
        self.validation_: pd.DataFrame | None = None
        self._history: pd.DataFrame | None = None

        if use_lstm is not False and not _HAS_TORCH:
            logger.warning("PyTorch bulunamadı: LSTM devre dışı, ağırlık tamamen XGBoost'a verilecek.")

    # ------------------------------------------------------------------ #
    def _make_xgb(self):
        if _HAS_XGB:
            return XGBRegressor(**self.xgb_params)
        return HistGradientBoostingRegressor(
            max_depth=self.xgb_params["max_depth"],
            learning_rate=self.xgb_params["learning_rate"],
            max_iter=self.xgb_params["n_estimators"],
            random_state=self.random_state,
        )

    def _sequences(self, Xs: np.ndarray, rows: np.ndarray) -> np.ndarray:
        L = self.lookback
        return np.stack([Xs[i - L + 1 : i + 1] for i in rows]).astype(np.float32)

    def _train(self, X: np.ndarray, y: np.ndarray, rows: np.ndarray, lstm_epochs: int | None = None):
        xgb = self._make_xgb()
        xgb.fit(X[rows], y[rows])

        lstm, scaler = None, None
        if self.use_lstm:
            scaler = StandardScaler().fit(X[rows[0] - self.lookback + 1 : rows[-1] + 1])
            Xs = scaler.transform(X)
            lstm = LSTMRegressor(**self.lstm_params).fit(
                self._sequences(Xs, rows), y[rows], fixed_epochs=lstm_epochs
            )
        return xgb, lstm, scaler

    @staticmethod
    def _metrics(actual: np.ndarray, pred: np.ndarray, prev: np.ndarray) -> dict[str, float]:
        err = actual - pred
        return {
            "RMSE": float(np.sqrt(np.mean(err**2))),
            "MAE": float(np.mean(np.abs(err))),
            "MAPE": float(np.mean(np.abs(err / actual)) * 100),
            "Directional_Acc": float(np.mean(np.sign(pred - prev) == np.sign(actual - prev)) * 100),
        }

    # ------------------------------------------------------------------ #
    def fit(self, df: pd.DataFrame) -> "HybridPredictor":
        self._history = df[OHLCV].copy()
        feats = build_features(df).dropna(subset=FEATURE_COLS)
        labelled = feats.dropna(subset=["Target"])
        n = len(labelled)
        if n < self.lookback + self.val_size + 100:
            raise ValueError(
                f"Yetersiz veri: {n} örnek (en az {self.lookback + self.val_size + 100} gerekli). "
                "Daha uzun bir periyot seçin."
            )

        X = labelled[FEATURE_COLS].to_numpy(np.float32)
        y = labelled["Target"].to_numpy(np.float64)
        close = labelled["Close"].to_numpy(np.float64)

        rows = np.arange(self.lookback - 1, n)
        split = n - self.val_size
        tr, va = rows[rows < split], rows[rows >= split]

        # --- 1) Eğitim + doğrulama -------------------------------------- #
        xgb, lstm, scaler = self._train(X, y, tr)
        r_xgb = xgb.predict(X[va])
        if self.use_lstm:
            r_lstm = lstm.predict(self._sequences(scaler.transform(X), va))
            best_epoch = lstm.best_epoch_
        else:
            r_lstm = np.full_like(r_xgb, np.nan)
            best_epoch = None

        prev = close[va]
        actual = prev * np.exp(y[va])
        p_xgb = prev * np.exp(r_xgb)
        p_lstm = prev * np.exp(r_lstm)

        # --- 2) Dinamik ağırlıklar (son dönem RMSE) ---------------------- #
        rec = slice(-self.recent_window, None)
        rmse_x = float(np.sqrt(np.mean((actual[rec] - p_xgb[rec]) ** 2)))
        if self.use_lstm:
            rmse_l = float(np.sqrt(np.mean((actual[rec] - p_lstm[rec]) ** 2)))
            inv = np.array([1 / max(rmse_x, 1e-12) ** 2, 1 / max(rmse_l, 1e-12) ** 2])
            w = inv / inv.sum()
            self.weights = {"XGBoost": float(w[0]), "LSTM": float(w[1])}
        else:
            rmse_l = float("nan")
            self.weights = {"XGBoost": 1.0, "LSTM": 0.0}

        r_hyb = self.weights["XGBoost"] * r_xgb + self.weights["LSTM"] * np.nan_to_num(r_lstm)
        p_hyb = prev * np.exp(r_hyb)

        self.metrics = {"XGBoost": self._metrics(actual, p_xgb, prev), "Hybrid": self._metrics(actual, p_hyb, prev)}
        self.metrics["XGBoost"]["RMSE_Recent"] = rmse_x
        if self.use_lstm:
            self.metrics["LSTM"] = self._metrics(actual, p_lstm, prev)
            self.metrics["LSTM"]["RMSE_Recent"] = rmse_l
        self.metrics["Hybrid"]["RMSE_Recent"] = float(np.sqrt(np.mean((actual[rec] - p_hyb[rec]) ** 2)))

        next_dates = feats.index.to_series().shift(-1).loc[labelled.index[va]]
        self.validation_ = pd.DataFrame(
            {"Actual": actual, "XGBoost": p_xgb, "LSTM": p_lstm, "Hybrid": p_hyb},
            index=pd.DatetimeIndex(next_dates.values, name="Date"),
        )

        # --- 3) Tüm veriyle yeniden eğitim ------------------------------ #
        if self.refit_full:
            xgb, lstm, scaler = self._train(X, y, rows, lstm_epochs=best_epoch)
        self.xgb_model, self.lstm_model, self.scaler = xgb, lstm, scaler
        return self

    # ------------------------------------------------------------------ #
    def _predict_step(self, hist: pd.DataFrame) -> tuple[float, float]:
        feats = build_features(hist).dropna(subset=FEATURE_COLS)
        X = feats[FEATURE_COLS].to_numpy(np.float32)
        r_x = float(self.xgb_model.predict(X[-1:])[0])
        if self.use_lstm:
            seq = self.scaler.transform(X[-self.lookback :])[None].astype(np.float32)
            r_l = float(self.lstm_model.predict(seq)[0])
        else:
            r_l = float("nan")
        return r_x, r_l

    def predict(self, horizon: int | None = None, df: pd.DataFrame | None = None) -> ForecastResult:
        if self.xgb_model is None:
            raise RuntimeError("Önce fit() çağrılmalı.")
        horizon = horizon or self.horizon
        hist = (df[OHLCV] if df is not None else self._history).astype(float)
        last_close = float(hist["Close"].iloc[-1])
        last_date = hist.index[-1]
        avg_volume = float(hist["Volume"].tail(20).mean())
        dates = pd.bdate_range(last_date + pd.offsets.BDay(1), periods=horizon, name="Date")

        wx, wl = self.weights["XGBoost"], self.weights["LSTM"]
        rows = []
        for date in dates:
            r_x, r_l = self._predict_step(hist)
            r_h = wx * r_x + wl * (0.0 if np.isnan(r_l) else r_l)
            prev = float(hist["Close"].iloc[-1])
            new_close = prev * np.exp(r_h)
            rows.append({"XGBoost": prev * np.exp(r_x), "LSTM": prev * np.exp(r_l), "Hybrid": new_close})
            hist.loc[date] = [prev, max(prev, new_close), min(prev, new_close), new_close, avg_volume]

        importance = pd.Series(dtype=float)
        if hasattr(self.xgb_model, "feature_importances_"):
            importance = pd.Series(self.xgb_model.feature_importances_, index=FEATURE_COLS).sort_values(ascending=False)

        return ForecastResult(
            forecast=pd.DataFrame(rows, index=dates),
            validation=self.validation_,
            weights=self.weights,
            metrics=self.metrics,
            last_close=last_close,
            last_date=last_date,
            horizon=horizon,
            feature_importance=importance,
        )

    def predict_returns(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Her `t` günü için (yalnızca t ve öncesindeki veriyle) bir sonraki günün beklenen
        log getirisini döner. Özellikler nedensel olduğundan look-ahead içermez; backtest
        ve canlı sinyal üretimi için kullanılır.
        Dönüş sütunları: XGBoost, LSTM, Hybrid (index: sinyal günü t).
        """
        if self.xgb_model is None:
            raise RuntimeError("Önce fit() çağrılmalı.")
        feats = build_features(df[OHLCV]).dropna(subset=FEATURE_COLS)
        X = feats[FEATURE_COLS].to_numpy(np.float32)
        r_x = np.asarray(self.xgb_model.predict(X), dtype=np.float64)
        r_l = np.full_like(r_x, np.nan)
        if self.use_lstm and len(X) >= self.lookback:
            rows = np.arange(self.lookback - 1, len(X))
            r_l[rows] = self.lstm_model.predict(self._sequences(self.scaler.transform(X), rows))

        wx, wl = self.weights["XGBoost"], self.weights["LSTM"]
        # LSTM dizisi oluşmayan ilk günlerde yalnızca XGBoost kullanılır
        r_h = np.where(np.isnan(r_l), r_x, wx * r_x + wl * np.nan_to_num(r_l))
        return pd.DataFrame({"XGBoost": r_x, "LSTM": r_l, "Hybrid": r_h}, index=feats.index)

    def fit_predict(self, df: pd.DataFrame, horizon: int | None = None) -> ForecastResult:
        return self.fit(df).predict(horizon)
