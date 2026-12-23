"""
core/data_loader.py
BIST 30 hisseleri için veri yükleme (yfinance → disk önbelleği → sentetik fallback)
ve teknik indikatör (RSI, MACD, Bollinger Bantları, EMA, ATR, volatilite) hesaplama modülü.
"""
from __future__ import annotations

import logging
import time
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_MAX_AGE_HOURS = 12
OHLCV = ["Open", "High", "Low", "Close", "Volume"]

# BIST 30 endeks bileşenleri (dönemsel olarak değişebilir)
BIST30_TICKERS: dict[str, str] = {
    "AEFES.IS": "Anadolu Efes",
    "AKBNK.IS": "Akbank",
    "ALARK.IS": "Alarko Holding",
    "ASELS.IS": "Aselsan",
    "ASTOR.IS": "Astor Enerji",
    "BIMAS.IS": "BİM Mağazalar",
    "DOAS.IS": "Doğuş Otomotiv",
    "EKGYO.IS": "Emlak Konut GYO",
    "ENKAI.IS": "Enka İnşaat",
    "EREGL.IS": "Ereğli Demir Çelik",
    "FROTO.IS": "Ford Otosan",
    "GARAN.IS": "Garanti BBVA",
    "ISCTR.IS": "İş Bankası (C)",
    "KCHOL.IS": "Koç Holding",
    "KRDMD.IS": "Kardemir (D)",
    "MGROS.IS": "Migros",
    "OYAKC.IS": "Oyak Çimento",
    "PETKM.IS": "Petkim",
    "PGSUS.IS": "Pegasus",
    "SAHOL.IS": "Sabancı Holding",
    "SASA.IS": "Sasa Polyester",
    "SISE.IS": "Şişecam",
    "TAVHL.IS": "TAV Havalimanları",
    "TCELL.IS": "Turkcell",
    "THYAO.IS": "Türk Hava Yolları",
    "TOASO.IS": "Tofaş",
    "TTKOM.IS": "Türk Telekom",
    "TUPRS.IS": "Tüpraş",
    "ULKER.IS": "Ülker",
    "YKBNK.IS": "Yapı Kredi",
}

# Sanal varlık: Gram Altın (TL) = Ons Altın (USD) × USD/TRY ÷ 31,1035
GRAM_ALTIN = "GRAM-ALTIN"
TROY_OUNCE_GRAMS = 31.1034768

# Sentetik veri için yaklaşık referans fiyatlar (kotasyon para biriminde)
_SYNTHETIC_BASE_PRICES: dict[str, float] = {
    # ABD
    "NVDA": 180.0, "AMD": 160.0, "TSLA": 350.0, "AAPL": 230.0, "MSFT": 480.0, "AMZN": 220.0,
    "META": 650.0, "GOOGL": 250.0, "PLTR": 150.0, "NFLX": 1100.0,
    # Endeksler
    "XU100.IS": 10500.0, "^GSPC": 6500.0, "^IXIC": 21500.0, "^DJI": 45000.0, "^GDAXI": 23500.0,
    "^FTSE": 9300.0, "^N225": 45000.0,
    # Emtia & döviz
    "GC=F": 3670.0, "SI=F": 48.0, "BZ=F": 65.0, "USDTRY=X": 50.7, "EURTRY=X": 55.5,
    # Kripto
    "BTC-USD": 95000.0, "ETH-USD": 3500.0, "SOL-USD": 180.0,
    "THYAO.IS": 300.0,
    "ASELS.IS": 150.0,
    "KCHOL.IS": 180.0,
    "AKBNK.IS": 60.0,
    "TUPRS.IS": 160.0,
    "GARAN.IS": 130.0,
    "BIMAS.IS": 500.0,
    "FROTO.IS": 1000.0,
    "EREGL.IS": 27.0,
    "SISE.IS": 40.0,
}

_PERIOD_DAYS: dict[str, int] = {
    "5d": 5, "1mo": 21, "3mo": 63, "6mo": 126, "1y": 252, "2y": 504, "3y": 756, "5y": 1260, "10y": 2520, "max": 2520,
}


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _cache_path(ticker: str, period: str, interval: str) -> Path:
    safe = ticker.replace(".", "_").replace("^", "IDX_").replace("=", "_").replace("-", "_")
    return DATA_DIR / f"{safe}_{period}_{interval}.csv"


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Ham OHLCV verisini standart forma getirir."""
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    missing = [c for c in OHLCV if c not in df.columns]
    if missing:
        raise ValueError(f"Eksik sütunlar: {missing}")
    df = df[OHLCV]

    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df.index.name = "Date"

    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[df["Close"] > 0]
    df["Volume"] = df["Volume"].fillna(0)
    return df


def _read_cache(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    return _clean(df)


def _download_yfinance(ticker: str, period: str, interval: str) -> pd.DataFrame:
    import yfinance as yf  # opsiyonel bağımlılık: yoksa fallback devreye girer

    raw = yf.Ticker(ticker).history(
        period=period, interval=interval, auto_adjust=True, timeout=10
    )
    if raw is None or raw.empty:
        raise ConnectionError(f"{ticker} için yfinance boş veri döndürdü.")
    return _clean(raw)


# --------------------------------------------------------------------------- #
# Sentetik veri üretimi
# --------------------------------------------------------------------------- #
def _synthetic_profile(ticker: str) -> tuple[float, float, float, float]:
    """Varlık sınıfına göre (günlük vol alt, üst, yıllık drift alt, üst)."""
    if ticker.endswith("=X"):
        return 0.003, 0.007, 0.10, 0.30          # USD/TRY, EUR/TRY: TL değer kaybı trendi
    if ticker.startswith("^") or ticker == "XU100.IS":
        return 0.008, 0.014, 0.05, 0.30
    if ticker.endswith("=F"):
        return 0.010, 0.020, 0.00, 0.20
    if ticker.endswith("-USD"):
        return 0.030, 0.045, 0.00, 0.60
    if ticker.endswith(".IS"):
        return 0.018, 0.030, 0.15, 0.45
    return 0.015, 0.030, 0.05, 0.35              # ABD/küresel hisseler


def generate_synthetic_data(
    ticker: str = "THYAO.IS",
    n_days: int = 504,
    seed: int | None = None,
    end: str | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """
    İnternet yokken kullanılacak gerçekçi sentetik BIST verisi üretir.
    GARCH(1,1) benzeri volatilite kümelenmesi, nadir fiyat sıçramaları ve
    sıçramalarla korele hacim patlamaları içerir (anomali tespiti için anlamlı).
    """
    seed = zlib.crc32(ticker.encode()) % (2**32) if seed is None else seed
    rng = np.random.default_rng(seed)

    base_price = _SYNTHETIC_BASE_PRICES.get(ticker, float(20 + seed % 180))
    end_ts = pd.Timestamp(end) if end is not None else pd.Timestamp.today()
    dates = pd.bdate_range(end=end_ts.normalize(), periods=n_days)

    vol_lo, vol_hi, drift_lo, drift_hi = _synthetic_profile(ticker)
    mu = rng.uniform(drift_lo, drift_hi) / 252   # yıllık drift
    base_vol = rng.uniform(vol_lo, vol_hi)       # günlük volatilite
    omega, alpha, beta = base_vol**2 * 0.05, 0.08, 0.87

    shocks = rng.standard_normal(n_days)
    sigma = np.empty(n_days)
    rets = np.empty(n_days)
    sigma[0] = base_vol
    rets[0] = 0.0
    for t in range(1, n_days):
        sigma[t] = np.sqrt(omega + alpha * rets[t - 1] ** 2 + beta * sigma[t - 1] ** 2)
        rets[t] = (mu - 0.5 * sigma[t] ** 2) + sigma[t] * shocks[t]

    jump_mask = rng.random(n_days) < 0.012
    jump_mask[0] = False
    rets = rets + rng.normal(0.0, 0.07, n_days) * jump_mask

    log_path = np.cumsum(rets)
    close = base_price * np.exp(log_path - log_path[-1])   # son fiyat ≈ referans fiyat (güncel seviye)
    open_ = np.empty(n_days)
    open_[0] = close[0]
    open_[1:] = close[:-1] * np.exp(rng.normal(0.0, 0.006, n_days - 1))
    intraday = np.abs(rng.normal(0.0, sigma * 0.6))
    high = np.maximum(open_, close) * (1 + intraday)
    low = np.minimum(open_, close) * (1 - np.minimum(intraday, 0.5))

    base_volume = rng.uniform(5e6, 6e7)
    volume = base_volume * np.exp(rng.normal(0.0, 0.35, n_days) + 8 * np.abs(rets))
    spike = jump_mask | (rng.random(n_days) < 0.01)
    volume[spike] *= rng.uniform(2.5, 6.0, int(spike.sum()))
    if ticker.endswith("=X") or ticker.startswith("^"):   # yfinance'ta döviz/endeks hacmi 0'dır
        volume = np.zeros(n_days)

    df = pd.DataFrame(
        {
            "Open": open_.round(2),
            "High": high.round(2),
            "Low": low.round(2),
            "Close": close.round(2),
            "Volume": volume.astype(np.int64),
        },
        index=pd.DatetimeIndex(dates, name="Date"),
    )
    return df


# --------------------------------------------------------------------------- #
# Veri çekme
# --------------------------------------------------------------------------- #
def fetch_stock_data(
    ticker: str,
    period: str = "2y",
    interval: str = "1d",
    use_cache: bool = True,
    force_synthetic: bool = False,
) -> tuple[pd.DataFrame, str]:
    """
    Hisse verisini getirir. Öncelik sırası:
      1) Taze disk önbelleği (< CACHE_MAX_AGE_HOURS)
      2) yfinance
      3) Eski (stale) önbellek
      4) Sentetik BIST verisi
    Dönüş: (OHLCV DataFrame, kaynak etiketi)
    """
    n_days = _PERIOD_DAYS.get(period, 504)
    if ticker == GRAM_ALTIN:
        return _build_gram_gold(period, interval, use_cache, force_synthetic)
    if force_synthetic:
        return generate_synthetic_data(ticker, n_days), "synthetic"

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(ticker, period, interval)

    if use_cache and path.exists():
        age_h = (time.time() - path.stat().st_mtime) / 3600
        if age_h < CACHE_MAX_AGE_HOURS:
            try:
                return _read_cache(path), "cache"
            except Exception as exc:  # bozuk önbellek
                logger.warning("Önbellek okunamadı (%s): %s", path.name, exc)

    try:
        df = _download_yfinance(ticker, period, interval)
        min_rows = max(5, min(60, n_days // 2))
        if len(df) < min_rows:
            raise ValueError(f"Yetersiz veri: {len(df)} satır")
        df.to_csv(path)
        return df, "yfinance"
    except Exception as exc:
        logger.warning("yfinance indirme başarısız (%s): %s", ticker, exc)

    if path.exists():
        try:
            return _read_cache(path), "stale_cache"
        except Exception as exc:
            logger.warning("Eski önbellek okunamadı (%s): %s", path.name, exc)

    logger.info("%s için sentetik veri kullanılıyor.", ticker)
    return generate_synthetic_data(ticker, n_days), "synthetic"


def _build_gram_gold(period: str, interval: str, use_cache: bool, force_synthetic: bool) -> tuple[pd.DataFrame, str]:
    """Sanal GRAM-ALTIN (TL/gram) = GC=F (USD/ons) × USDTRY=X ÷ 31,1035 — ortak işlem günlerinde."""
    gc, s1 = fetch_stock_data("GC=F", period, interval, use_cache, force_synthetic)
    fx, s2 = fetch_stock_data("USDTRY=X", period, interval, use_cache, force_synthetic)
    idx = gc.index.intersection(fx.index)
    if len(idx) == 0:
        raise ValueError("GC=F ve USDTRY=X için ortak tarih yok.")
    g, f = gc.loc[idx], fx.loc[idx]
    out = pd.DataFrame(
        {c: g[c] * f[c] / TROY_OUNCE_GRAMS for c in ("Open", "High", "Low", "Close")}, index=idx
    )
    out["High"] = out[["Open", "High", "Close"]].max(axis=1)
    out["Low"] = out[["Open", "Low", "Close"]].min(axis=1)
    out["Volume"] = g["Volume"].fillna(0)
    sources = {s1, s2}
    for worst in ("synthetic", "stale_cache", "yfinance"):
        if worst in sources:
            return out.round(4), worst
    return out.round(4), "cache"


def fetch_multiple(
    tickers: list[str], period: str = "2y", interval: str = "1d"
) -> dict[str, tuple[pd.DataFrame, str]]:
    """Birden fazla hisseyi getirir."""
    return {t: fetch_stock_data(t, period, interval) for t in tickers}


# --------------------------------------------------------------------------- #
# Teknik indikatörler
# --------------------------------------------------------------------------- #
def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder yumuşatmalı RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    rsi[(avg_loss == 0) & avg_gain.notna()] = 100.0
    return rsi


def compute_macd(
    close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    macd_signal = macd.ewm(span=signal, adjust=False).mean()
    return macd, macd_signal, macd - macd_signal


def compute_bollinger(
    close: pd.Series, window: int = 20, n_std: float = 2.0
) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = close.rolling(window).mean()
    std = close.rolling(window).std(ddof=0)
    return mid, mid + n_std * std, mid - n_std * std


def compute_ema(close: pd.Series, span: int) -> pd.Series:
    """Üssel hareketli ortalama (EMA)."""
    return close.ewm(span=span, adjust=False, min_periods=span).mean()


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Wilder yumuşatmalı Ortalama Gerçek Aralık (ATR)."""
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def add_indicators(
    df: pd.DataFrame,
    rsi_period: int = 14,
    bb_window: int = 20,
    vol_window: int = 20,
) -> pd.DataFrame:
    """OHLCV DataFrame'ine teknik indikatörleri ekler (kopya döner)."""
    out = df[OHLCV].copy()
    close = out["Close"]

    out["Return"] = close.pct_change()
    out["LogReturn"] = np.log(close / close.shift(1))

    out["RSI"] = compute_rsi(close, rsi_period)

    out["MACD"], out["MACD_Signal"], out["MACD_Hist"] = compute_macd(close)

    mid, upper, lower = compute_bollinger(close, bb_window)
    out["BB_Mid"], out["BB_Upper"], out["BB_Lower"] = mid, upper, lower
    band = (upper - lower).replace(0, np.nan)
    out["BB_PctB"] = (close - lower) / band
    out["BB_Width"] = band / mid

    out["EMA_9"] = compute_ema(close, 9)
    out["EMA_21"] = compute_ema(close, 21)
    out["ATR_14"] = compute_atr(out, 14)

    # Hacim değişim oranı: günlük yüzde değişim (0 hacimli günler NaN)
    out["Volume_Change"] = out["Volume"].replace(0, np.nan).pct_change()

    out["Volatility_20"] = out["Return"].rolling(vol_window).std()          # günlük
    out["Volatility_Ann"] = out["Volatility_20"] * np.sqrt(252)             # yıllık
    out["Daily_Range"] = (out["High"] - out["Low"]) / close                 # gün içi aralık

    return out.replace([np.inf, -np.inf], np.nan)


def load_stock_with_indicators(
    ticker: str,
    period: str = "2y",
    interval: str = "1d",
    use_cache: bool = True,
    force_synthetic: bool = False,
) -> tuple[pd.DataFrame, str]:
    """Veriyi getirir ve indikatörleri ekler. Dönüş: (DataFrame, kaynak)."""
    df, source = fetch_stock_data(ticker, period, interval, use_cache, force_synthetic)
    return add_indicators(df), source


# --------------------------------------------------------------------------- #
# Piyasa anlık görüntüsü (kayan şerit)
# --------------------------------------------------------------------------- #
def _snapshot_signal(close: pd.Series) -> tuple[float, str]:
    """EMA(9/21) kesişimi + RSI filtresiyle basit teknik sinyal: AL / SAT / NÖTR."""
    rsi = float(compute_rsi(close).iloc[-1])
    ema_fast, ema_slow = compute_ema(close, 9).iloc[-1], compute_ema(close, 21).iloc[-1]
    if ema_fast > ema_slow and rsi < 70:
        return rsi, "AL"
    if ema_fast < ema_slow and rsi > 30:
        return rsi, "SAT"
    return rsi, "NÖTR"


def fetch_market_snapshot(
    tickers: list[str] | None = None,
    period: str = "3mo",
    force_synthetic: bool = False,
) -> tuple[pd.DataFrame, str]:
    """
    BIST 30 için son fiyat, günlük % değişim, RSI ve teknik sinyal tablosu.
    Tek toplu yfinance isteği kullanır; başarısız olursa sentetik veriye düşer.
    Dönüş: (index=ticker; Name, Last, Change_Pct, RSI, Signal), kaynak
    """
    tickers = list(tickers or BIST30_TICKERS)
    closes: pd.DataFrame | None = None
    source = "synthetic"
    if not force_synthetic:
        try:
            import yfinance as yf

            raw = yf.download(tickers, period=period, interval="1d", auto_adjust=True,
                              progress=False, threads=True, timeout=15)
            c = raw["Close"]
            if isinstance(c, pd.Series):
                c = c.to_frame(tickers[0])
            c = c.dropna(how="all")
            if not c.empty and c.notna().sum().max() >= 22:
                closes, source = c, "yfinance"
        except Exception as exc:
            logger.warning("Piyasa anlık görüntüsü indirilemedi: %s", exc)
    if closes is None:
        closes = pd.DataFrame({t: generate_synthetic_data(t, 70)["Close"] for t in tickers})

    rows = []
    for t in tickers:
        if t not in closes:
            continue
        s = closes[t].dropna()
        if len(s) < 22:
            continue
        rsi, signal = _snapshot_signal(s)
        rows.append({"Ticker": t, "Name": BIST30_TICKERS.get(t, t), "Last": float(s.iloc[-1]),
                     "Change_Pct": float((s.iloc[-1] / s.iloc[-2] - 1) * 100), "RSI": rsi, "Signal": signal})
    out = pd.DataFrame(rows, columns=["Ticker", "Name", "Last", "Change_Pct", "RSI", "Signal"]).set_index("Ticker")
    return out, source
