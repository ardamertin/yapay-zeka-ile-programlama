"""
core/global_assets.py
Küresel çoklu varlık evreni, para birimi eşlemesi, canlı döviz kuru ve esnek ticker arama.

- Kategorize varlık havuzu: BIST, ABD teknoloji, küresel endeksler, emtia & döviz, kripto.
- Sanal `GRAM-ALTIN` = Ons Altın (GC=F) × USD/TRY ÷ 31,1035 (veri `data_loader` içinde üretilir).
- Her varlığın kotasyon para birimi (TRY/USD/EUR/GBP/JPY...) ve işlem gördüğü cüzdan (TRY veya USD).
- `get_live_usdtry()`: canlı USD/TRY; bağlantı yoksa önbellek → son bilinen yaklaşık değer.
- `search_assets` / `validate_ticker`: herhangi bir Yahoo Finance kodunu doğrular (ör. SPOT, RACE, ENKAI.IS).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

import pandas as pd

from core.data_loader import GRAM_ALTIN, fetch_stock_data

logger = logging.getLogger(__name__)

ASSET_UNIVERSE: dict[str, dict[str, str]] = {
    "BIST 100 Öne Çıkanlar": {
        "THYAO.IS": "Türk Hava Yolları", "ASELS.IS": "Aselsan", "GARAN.IS": "Garanti BBVA",
        "KCHOL.IS": "Koç Holding", "TUPRS.IS": "Tüpraş", "SASA.IS": "Sasa Polyester",
        "EREGL.IS": "Ereğli Demir Çelik", "BIMAS.IS": "BİM Mağazalar", "AKBNK.IS": "Akbank",
        "YKBNK.IS": "Yapı Kredi", "SAHOL.IS": "Sabancı Holding", "FROTO.IS": "Ford Otosan",
        "TOASO.IS": "Tofaş", "SISE.IS": "Şişecam", "EKGYO.IS": "Emlak Konut GYO",
    },
    "ABD Teknoloji & Devler": {
        "NVDA": "NVIDIA", "AMD": "Advanced Micro Devices", "TSLA": "Tesla", "AAPL": "Apple",
        "MSFT": "Microsoft", "AMZN": "Amazon", "META": "Meta Platforms", "GOOGL": "Alphabet",
        "PLTR": "Palantir", "NFLX": "Netflix",
    },
    "Küresel Endeksler": {
        "XU100.IS": "BIST 100", "^GSPC": "S&P 500", "^IXIC": "Nasdaq Composite", "^DJI": "Dow Jones",
        "^GDAXI": "DAX 40", "^FTSE": "FTSE 100", "^N225": "Nikkei 225",
    },
    "Emtia & Döviz": {
        "GC=F": "Ons Altın", "SI=F": "Gümüş", "BZ=F": "Brent Petrol",
        "USDTRY=X": "USD/TRY", "EURTRY=X": "EUR/TRY", GRAM_ALTIN: "Gram Altın (sanal: ons × USD/TRY)",
    },
    "Kripto": {"BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "SOL-USD": "Solana"},
}
CATEGORIES = list(ASSET_UNIVERSE)
CUSTOM_CATEGORY = "Özel Ticker"

# Endekslerin kotasyon para birimi (puan bu para birimindeymiş gibi işlem görür)
_INDEX_CURRENCY = {"^GSPC": "USD", "^IXIC": "USD", "^DJI": "USD", "^GDAXI": "EUR", "^FTSE": "GBP", "^N225": "JPY"}
# Borsa son ekine göre para birimi (özel tickerlar için)
_SUFFIX_CURRENCY = {
    ".IS": "TRY", ".DE": "EUR", ".F": "EUR", ".PA": "EUR", ".AS": "EUR", ".MI": "EUR", ".MC": "EUR",
    ".BR": "EUR", ".L": "GBp", ".T": "JPY", ".HK": "HKD", ".TO": "CAD", ".SW": "CHF", ".AX": "AUD",
}
# Bağlantı ve önbellek yokken kullanılan son bilinen yaklaşık kurlar (base→quote)
FALLBACK_FX: dict[tuple[str, str], float] = {
    ("USD", "TRY"): 50.7, ("EUR", "TRY"): 55.5, ("EUR", "USD"): 1.094, ("GBP", "USD"): 1.33,
    ("JPY", "USD"): 0.0066, ("HKD", "USD"): 0.128, ("CAD", "USD"): 0.72, ("CHF", "USD"): 1.25,
    ("AUD", "USD"): 0.65,
}
FX_CACHE_TTL = 60.0
_fx_cache: dict[tuple[str, str], tuple[float, str, float]] = {}


@dataclass(frozen=True)
class AssetInfo:
    symbol: str
    name: str
    category: str
    quote_currency: str         # fiyatın kotasyon para birimi
    wallet_currency: str        # işlemin yürüdüğü cüzdan: "TRY" | "USD"
    is_virtual: bool = False


# --------------------------------------------------------------------------- #
# Para birimi eşlemesi
# --------------------------------------------------------------------------- #
def normalize_symbol(symbol: str) -> str:
    s = symbol.strip().upper().replace(" ", "")
    return GRAM_ALTIN if s in {"GRAM-ALTIN", "GRAMALTIN", "GRAM_ALTIN", "GAU"} else s


def quote_currency(symbol: str) -> str:
    """Varlığın fiyatlandığı para birimi (yfinance verisinin birimi)."""
    s = normalize_symbol(symbol)
    if s == GRAM_ALTIN or s.endswith(".IS"):
        return "TRY"
    if s in _INDEX_CURRENCY:
        return _INDEX_CURRENCY[s]
    if s.endswith("=X"):                     # ör. USDTRY=X → TRY, EURUSD=X → USD
        pair = s[:-2]
        return pair[3:6] if len(pair) == 6 else "USD"
    for suffix, cur in _SUFFIX_CURRENCY.items():
        if s.endswith(suffix):
            return cur
    if "-" in s:                              # kripto: BTC-USD, ETH-EUR
        return s.rsplit("-", 1)[1]
    return "USD"


def wallet_currency(symbol: str) -> str:
    """`.IS`, GRAM-ALTIN ve TRY kotasyonlu varlıklar TL cüzdanından; diğer her şey USD cüzdanından."""
    return "TRY" if quote_currency(symbol) == "TRY" else "USD"


def category_of(symbol: str) -> str:
    s = normalize_symbol(symbol)
    return next((c for c, assets in ASSET_UNIVERSE.items() if s in assets), CUSTOM_CATEGORY)


def asset_info(symbol: str, name: str | None = None) -> AssetInfo:
    s = normalize_symbol(symbol)
    cat = category_of(s)
    default_name = ASSET_UNIVERSE.get(cat, {}).get(s, s)
    return AssetInfo(s, name or default_name, cat, quote_currency(s), wallet_currency(s), s == GRAM_ALTIN)


def lot_step(symbol: str) -> float:
    """Minimum işlem adımı: kripto 0,000001; gram altın 0,01 gram; diğerleri tam adet."""
    t = normalize_symbol(symbol)
    if t.endswith(("-USD", "-EUR", "-USDT")):
        return 1e-6
    if t == GRAM_ALTIN:
        return 0.01
    return 1.0


def floor_lot(qty: float, step: float) -> float:
    """Adedi lot adımına aşağı yuvarlar (tam adette int döner)."""
    if not math.isfinite(qty) or qty <= 0:
        return 0
    lots = math.floor(qty / step + 1e-9)
    return int(lots) if step == 1.0 else round(lots * step, 8)


def list_assets(categories: list[str] | None = None) -> list[AssetInfo]:
    cats = categories or CATEGORIES
    unknown = [c for c in cats if c not in ASSET_UNIVERSE]
    if unknown:
        raise KeyError(f"Bilinmeyen kategori: {unknown}. Geçerli: {CATEGORIES}")
    return [asset_info(s, n) for c in cats for s, n in ASSET_UNIVERSE[c].items()]


# --------------------------------------------------------------------------- #
# Döviz kurları
# --------------------------------------------------------------------------- #
def _download_rate(base: str, quote: str) -> float:
    import yfinance as yf

    t = yf.Ticker(f"{base}{quote}=X")
    for period, interval in (("1d", "1m"), ("5d", "1d")):
        hist = t.history(period=period, interval=interval, timeout=8)
        if hist is not None and not hist.empty:
            rate = float(hist["Close"].dropna().iloc[-1])
            if rate > 0:
                return rate
    raise ConnectionError(f"{base}{quote}=X için kur alınamadı.")


def get_fx_rate(base: str, quote: str, offline: bool = False, use_cache: bool = True) -> tuple[float, str]:
    """
    1 birim `base`'in `quote` cinsinden değeri. Dönüş: (kur, kaynak)
    Kaynak: "identity" | "live" | "memory" | "cache" | "stale_cache" | "fallback"
    """
    base, quote = base.upper(), quote.upper()
    if base == quote:
        return 1.0, "identity"
    key = (base, quote)
    now = time.time()
    if use_cache and key in _fx_cache and now - _fx_cache[key][2] < FX_CACHE_TTL:
        rate, _, _ = _fx_cache[key]
        return rate, "memory"

    if not offline:
        try:
            rate = _download_rate(base, quote)
            _fx_cache[key] = (rate, "live", now)
            return rate, "live"
        except Exception as exc:
            logger.warning("Canlı kur alınamadı (%s/%s): %s", base, quote, exc)
        try:  # günlük veri önbelleği (eski de olsa gerçek veri)
            df, src = fetch_stock_data(f"{base}{quote}=X", "1mo")
            if src in ("cache", "stale_cache", "yfinance"):
                return float(df["Close"].iloc[-1]), "cache" if src != "stale_cache" else "stale_cache"
        except Exception as exc:  # pragma: no cover
            logger.warning("Kur önbelleği okunamadı: %s", exc)

    if key in FALLBACK_FX:
        return FALLBACK_FX[key], "fallback"
    if (quote, base) in FALLBACK_FX:
        return 1.0 / FALLBACK_FX[(quote, base)], "fallback"
    if base != "USD" and quote != "USD":       # çapraz kur USD üzerinden
        b, sb = get_fx_rate(base, "USD", offline=True, use_cache=False)
        q, sq = get_fx_rate("USD", quote, offline=True, use_cache=False)
        return b * q, "fallback"
    raise KeyError(f"{base}/{quote} için kur bulunamadı.")


def get_live_usdtry(offline: bool = False) -> float:
    """Canlı USD/TRY kuru; bağlantı koparsa önbellek → son bilinen yaklaşık değer (asla hata vermez)."""
    try:
        return get_fx_rate("USD", "TRY", offline=offline)[0]
    except Exception:  # pragma: no cover
        return FALLBACK_FX[("USD", "TRY")]


def get_live_usdtry_with_source(offline: bool = False) -> tuple[float, str]:
    return get_fx_rate("USD", "TRY", offline=offline)


def quote_to_wallet_factor(symbol: str, offline: bool = False) -> float:
    """Kotasyon fiyatını cüzdan para birimine çeviren çarpan (ör. DAX puanı EUR → USD)."""
    q, w = quote_currency(symbol), wallet_currency(symbol)
    scale = 1.0
    if q == "GBp":                       # Londra: pens → sterlin
        q, scale = "GBP", 0.01
    if q == w:
        return scale
    return scale * get_fx_rate(q, w, offline=offline)[0]


def to_wallet_price(symbol: str, price: float, offline: bool = False) -> float:
    return float(price) * quote_to_wallet_factor(symbol, offline=offline)


# --------------------------------------------------------------------------- #
# Fiyat ve arama
# --------------------------------------------------------------------------- #
def get_last_price(symbol: str, force_synthetic: bool = False) -> tuple[float, str]:
    """Son kapanış (kotasyon para biriminde). Dönüş: (fiyat, veri kaynağı)."""
    df, src = fetch_stock_data(normalize_symbol(symbol), "1mo", force_synthetic=force_synthetic)
    return float(df["Close"].iloc[-1]), src


def _yf_lookup(symbol: str) -> tuple[str | None, str | None]:
    """yfinance üzerinden (isim, para birimi); veri yoksa (None, None)."""
    import yfinance as yf

    t = yf.Ticker(symbol)
    hist = t.history(period="1mo", interval="1d", timeout=10)
    if hist is None or hist.dropna(subset=["Close"]).empty:
        return None, None
    currency = name = None
    try:
        currency = t.fast_info.get("currency")
    except Exception:
        pass
    try:
        info = t.get_info()
        name = info.get("shortName") or info.get("longName")
        currency = currency or info.get("currency")
    except Exception:
        pass
    return name or symbol, currency


def validate_ticker(symbol: str, offline: bool = False) -> AssetInfo | None:
    """
    Herhangi bir Yahoo Finance kodunu doğrular. Evrende varsa doğrudan döner; yoksa yfinance'ta
    veri olup olmadığını kontrol eder. Geçersiz/erişilemezse None.
    """
    s = normalize_symbol(symbol)
    if not s:
        return None
    if category_of(s) != CUSTOM_CATEGORY:
        return asset_info(s)
    if offline:
        return None
    try:
        name, currency = _yf_lookup(s)
    except Exception as exc:
        logger.warning("Ticker doğrulanamadı (%s): %s", s, exc)
        return None
    if name is None:
        return None
    q = currency if currency else quote_currency(s)
    w = "TRY" if q == "TRY" else "USD"
    return AssetInfo(s, name, CUSTOM_CATEGORY, q, w, False)


def search_assets(query: str, validate: bool = True, offline: bool = False, limit: int = 10) -> list[AssetInfo]:
    """
    Esnek arama: sembol veya isim parçası (ör. "altın", "nvidia", "thy") evrende aranır;
    sonuç yoksa sorgu doğrudan Yahoo Finance ticker kodu olarak doğrulanır (ör. SPOT, RACE).
    """
    q = query.strip()
    if not q:
        return []
    qs, ql = normalize_symbol(q), q.casefold()
    exact, partial = [], []
    for info in list_assets():
        if info.symbol == qs or info.symbol.replace(".IS", "") == qs:
            exact.append(info)
        elif ql in info.name.casefold() or ql in info.symbol.casefold():
            partial.append(info)
    found = exact + partial
    if found:
        return found[:limit]
    if validate:
        info = validate_ticker(qs, offline=offline)
        if info is None and "." not in qs and not qs.startswith("^") and "=" not in qs and "-" not in qs:
            info = validate_ticker(qs + ".IS", offline=offline)   # "ENKAI" → "ENKAI.IS"
        return [info] if info else []
    return []


# --------------------------------------------------------------------------- #
# Küresel piyasa anlık görüntüsü (şerit + ısı haritası)
# --------------------------------------------------------------------------- #
SNAPSHOT_COLUMNS = ["Name", "Category", "Currency", "Last", "Change_Pct", "RSI", "Signal"]


def fetch_global_snapshot(
    symbols: list[str] | None = None,
    period: str = "3mo",
    force_synthetic: bool = False,
) -> tuple[pd.DataFrame, str]:
    """
    Tüm evren (veya `symbols`) için son fiyat, günlük % değişim, RSI ve teknik sinyal.
    Tek toplu yfinance isteği kullanır; GRAM-ALTIN, GC=F × USDTRY=X'ten hesaplanır.
    Eksik semboller sentetik veriyle tamamlanır. Kaynak: "yfinance" | "partial" | "synthetic".
    """
    from core.data_loader import TROY_OUNCE_GRAMS, _snapshot_signal, generate_synthetic_data

    wanted = [normalize_symbol(s) for s in (symbols or [a.symbol for a in list_assets()])]
    need = {s for s in wanted if s != GRAM_ALTIN}
    if GRAM_ALTIN in wanted:
        need |= {"GC=F", "USDTRY=X"}

    series: dict[str, pd.Series] = {}
    source = "synthetic"
    if not force_synthetic and need:
        try:
            import yfinance as yf

            raw = yf.download(sorted(need), period=period, interval="1d", auto_adjust=True,
                              progress=False, threads=True, timeout=20)
            closes = raw["Close"]
            if isinstance(closes, pd.Series):
                closes = closes.to_frame(next(iter(need)))
            for s in need:
                if s in closes:
                    col = closes[s].dropna()
                    if len(col) >= 22:
                        series[s] = col
            if series:
                source = "yfinance" if len(series) == len(need) else "partial"
        except Exception as exc:
            logger.warning("Küresel anlık görüntü indirilemedi: %s", exc)

    for s in need - set(series):
        series[s] = generate_synthetic_data(s, 70)["Close"]

    if GRAM_ALTIN in wanted:
        gc, fx = series["GC=F"], series["USDTRY=X"]
        gc.index, fx.index = pd.to_datetime(gc.index).normalize(), pd.to_datetime(fx.index).normalize()
        idx = gc.index.intersection(fx.index)
        series[GRAM_ALTIN] = gc.loc[idx] * fx.loc[idx] / TROY_OUNCE_GRAMS

    rows = []
    for s in wanted:
        ser = series.get(s)
        if ser is None or len(ser) < 22:
            continue
        rsi, signal = _snapshot_signal(ser)
        info = asset_info(s)
        rows.append({"Symbol": s, "Name": info.name, "Category": info.category, "Currency": info.quote_currency,
                     "Last": float(ser.iloc[-1]), "Change_Pct": float((ser.iloc[-1] / ser.iloc[-2] - 1) * 100),
                     "RSI": rsi, "Signal": signal})
    out = pd.DataFrame(rows, columns=["Symbol"] + SNAPSHOT_COLUMNS).set_index("Symbol")
    return out, source
