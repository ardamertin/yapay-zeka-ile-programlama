"""Piyasa verisi servisi: çoklu sağlayıcı (yfinance/Binance) + TTL önbellek + Lightweight Charts uyumlu çıktı."""
from __future__ import annotations

import logging
import math
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

import httpx
import numpy as np
import pandas as pd
from cachetools import TTLCache

from concurrent.futures import TimeoutError as FutureTimeout

from backend.core.cache import FailureBackoff, SWRCache, submit_background, submit_io
from backend.core.config import ORDER_PRICE_UNAVAILABLE, settings

logger = logging.getLogger(__name__)

GRAM_ALTIN = "GRAM-ALTIN"
TROY_OUNCE_GRAMS = 31.1034768

CATALOG: dict[str, dict[str, Any]] = {
    "bist": {
        "label": "BIST 100",
        "assets": [
            ("THYAO.IS", "Türk Hava Yolları"),
            ("ASELS.IS", "Aselsan"),
            ("GARAN.IS", "Garanti BBVA"),
            ("KCHOL.IS", "Koç Holding"),
            ("TUPRS.IS", "Tüpraş"),
            ("SASA.IS", "SASA Polyester"),
            ("EREGL.IS", "Ereğli Demir Çelik"),
            ("BIMAS.IS", "BİM Mağazalar"),
            ("AKBNK.IS", "Akbank"),
            ("FROTO.IS", "Ford Otosan"),
            ("ISCTR.IS", "İş Bankası (C)"),
            ("YKBNK.IS", "Yapı Kredi Bankası"),
            ("SAHOL.IS", "Sabancı Holding"),
            ("TCELL.IS", "Turkcell"),
            ("PGSUS.IS", "Pegasus Hava Yolları"),
            ("SISE.IS", "Şişecam"),
        ],
    },
    "abd": {
        "label": "ABD Devleri",
        "assets": [
            ("NVDA", "NVIDIA"),
            ("AMD", "Advanced Micro Devices"),
            ("TSLA", "Tesla"),
            ("AAPL", "Apple"),
            ("MSFT", "Microsoft"),
            ("AMZN", "Amazon"),
            ("META", "Meta Platforms"),
            ("GOOGL", "Alphabet (Google)"),
            ("PLTR", "Palantir"),
        ],
    },
    "endeksler": {
        "label": "Küresel Endeksler",
        "assets": [
            ("XU100.IS", "BIST 100 Endeksi"),
            ("^GSPC", "S&P 500"),
            ("^IXIC", "Nasdaq Bileşik"),
            ("^GDAXI", "DAX 40"),
        ],
    },
    "emtia_doviz": {
        "label": "Emtia & Döviz",
        "assets": [
            ("GC=F", "Ons Altın"),
            ("SI=F", "Gümüş"),
            ("BZ=F", "Brent Petrol"),
            ("USDTRY=X", "Dolar / TL"),
            ("EURTRY=X", "Euro / TL"),
            (GRAM_ALTIN, "Gram Altın (hesaplanan)"),
        ],
    },
    "kripto": {
        "label": "Kripto Paralar",
        "assets": [
            ("BTC-USD", "Bitcoin"),
            ("ETH-USD", "Ethereum"),
            ("SOL-USD", "Solana"),
            ("BTCUSDT", "Bitcoin (Binance)"),
            ("ETHUSDT", "Ethereum (Binance)"),
        ],
    },
}

_CURRENCY_OVERRIDES = {
    "XU100.IS": "TRY", "^GSPC": "USD", "^IXIC": "USD", "^GDAXI": "EUR",
    "USDTRY=X": "TRY", "EURTRY=X": "TRY", GRAM_ALTIN: "TRY",
}
# Yahoo/Binance sembol biçimi: harf, rakam ve . - = ^ _ (örn. XU100.IS, USDTRY=X, ^GSPC, BRK-B)
_SYMBOL_PATTERN = re.compile(r"[A-Z0-9^][A-Z0-9.=^_-]{0,23}")
_SYMBOL_ALIASES = {"GRAMALTIN": GRAM_ALTIN, "GRAM ALTIN": GRAM_ALTIN, "GRAM_ALTIN": GRAM_ALTIN, "XU100": "XU100.IS"}

ASSET_INDEX: dict[str, dict[str, str]] = {
    symbol: {"symbol": symbol, "name": name, "category": key, "category_label": cat["label"]}
    for key, cat in CATALOG.items()
    for symbol, name in cat["assets"]
}

ALLOWED_PERIODS = {"5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}
ALLOWED_INTERVALS = {"15m", "30m", "60m", "1h", "1d", "1wk", "1mo"}
DAILY_INTERVALS = {"1d", "5d", "1wk", "1mo", "3mo"}
_INTRADAY_MAX_PERIOD = {"15m": {"5d", "1mo"}, "30m": {"5d", "1mo"}, "60m": {"5d", "1mo", "3mo", "6mo", "1y", "2y"},
                        "1h": {"5d", "1mo", "3mo", "6mo", "1y", "2y"}}


class MarketDataError(Exception):
    """Kullanıcıya gösterilebilir Türkçe mesaj taşıyan piyasa verisi hatası."""

    def __init__(self, message: str, status_code: int = 404, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after  # 503'te `Retry-After` başlığı (sn)


PROVIDER_UNAVAILABLE_MESSAGE = "Piyasa veri sağlayıcısı şu an yanıt vermiyor, biraz sonra tekrar deneyin."


class SymbolNotFoundError(MarketDataError):
    """Sağlayıcı sembol için gerçekten veri döndürmedi (boş yanıt / sembol yok)."""

    def __init__(self, symbol: str):
        super().__init__(f"Sembol bulunamadı: {symbol}", 404)


class ProviderUnavailableError(MarketDataError):
    """Sağlayıcı geçici olarak yanıt vermiyor: `reason` = "rate_limit" (429), "timeout" veya "network"."""

    def __init__(self, reason: str, retry_after: float):
        super().__init__(PROVIDER_UNAVAILABLE_MESSAGE, 503, max(1, math.ceil(retry_after)))
        self.reason = reason


class OrderPriceUnavailableError(MarketDataError):
    """Emir için yeterince taze fiyat yok (yaş > MAX_ORDER_PRICE_AGE ve yenileme başarısız)."""

    def __init__(self, retry_after: float):
        super().__init__(ORDER_PRICE_UNAVAILABLE, 503, max(1, math.ceil(retry_after)))


class PriceStore(Protocol):
    """Son iyi fiyatın kalıcı deposu (yalnızca gösterim yedeği; emir fiyatı olarak asla kullanılmaz)."""

    def save_last_price(self, symbol: str, price: float, currency: str, fetched_at: datetime) -> None: ...

    def load_last_price(self, symbol: str) -> dict[str, Any] | None: ...


# --------------------------------------------------------------------------- önbellek
_lock = threading.RLock()
# Fiyat verisi: bayatsa eski veri anında döner, yenileme arka planda yapılır (stale-while-revalidate)
_history_cache = SWRCache(ttl=settings.history_cache_ttl, maxsize=1024, name="fiyat geçmişi")
_quote_cache = SWRCache(ttl=settings.quote_cache_ttl, maxsize=2048, name="anlık fiyat")
_search_cache: TTLCache = TTLCache(maxsize=512, ttl=settings.search_cache_ttl)
_stale_history: dict[tuple, pd.DataFrame] = {}
# Başarısız indirme sembol bazında hatırlanır: bu sürede sağlayıcıya yeniden gidilmez, aynı hata hemen döner
_failures = FailureBackoff(settings.market_error_ttl, settings.market_backoff_max, settings.market_not_found_ttl,
                           settings.market_not_found_first_ttl, settings.market_backoff_max_entries)
# Bilinen geçerli semboller hiçbir zaman "sembol yok" sayılmaz: boş yanıt geçici sağlayıcı sorunudur
_KNOWN_VALID_SYMBOLS = frozenset(ASSET_INDEX) | {s.strip().upper() for s in settings.warmup_symbols} | {"GC=F", "USDTRY=X"}
# Yahoo'ya aynı anda en fazla N indirme: ani patlama hız kısıtlamasına (boş yanıt / zaman aşımı) yol açar
_download_slots = threading.BoundedSemaphore(max(1, settings.max_parallel_downloads))
# Günlük veride tek indirme (2 yıl) tüm kısa dönemleri besler; dönemler yerelde kesilir
BASE_DAILY_PERIOD = "2y"
_SLICEABLE_PERIODS = {"5d", "1mo", "3mo", "6mo", "1y", "ytd"}
_slice_memo: dict[tuple, tuple[int, pd.DataFrame]] = {}  # API limiti / ağ hatasında son başarılı veri
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="piyasa")
# Kalıcı son fiyat deposu (uygulama açılışında portföy servisi bağlanır) ve sembol başına son yazma anı (monotonic)
_price_store: PriceStore | None = None
_persisted_at: dict[str, float] = {}


def set_price_store(store: PriceStore | None) -> None:
    global _price_store
    with _lock:
        _price_store = store
        _persisted_at.clear()


def clear_cache() -> None:
    with _lock:
        _slice_memo.clear()
        _history_cache.clear()
        _quote_cache.clear()
        _search_cache.clear()
        _stale_history.clear()
        _failures.clear()
        _persisted_at.clear()


def _stamp(df: pd.DataFrame) -> pd.DataFrame:
    """Verinin sağlayıcıdan alındığı an (son mum zamanı değil: piyasa kapalıyken son mum eski olabilir)."""
    df.attrs["fetched_at"] = time.time()
    return df


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


# --------------------------------------------------------------------------- yardımcılar
def normalize_symbol(symbol: str) -> str:
    cleaned = (symbol or "").strip().upper()
    if not cleaned:
        raise MarketDataError("Sembol boş olamaz.", 400)
    symbol = _SYMBOL_ALIASES.get(cleaned, cleaned)
    if not _SYMBOL_PATTERN.fullmatch(symbol):  # biçimi geçersiz sembol için sağlayıcıya hiç gidilmez
        raise SymbolNotFoundError(cleaned)
    return symbol


def resolve_currency(symbol: str, df: pd.DataFrame | None = None) -> str:
    if symbol in _CURRENCY_OVERRIDES:
        return _CURRENCY_OVERRIDES[symbol]
    if df is not None and df.attrs.get("currency"):
        return str(df.attrs["currency"]).upper()
    if symbol.endswith(".IS") or symbol.endswith("TRY=X"):
        return "TRY"
    return "USD"


def asset_info(symbol: str) -> dict[str, str]:
    return ASSET_INDEX.get(symbol, {"symbol": symbol, "name": symbol, "category": "ozel", "category_label": "Özel Arama"})


def is_daily(interval: str) -> bool:
    return interval in DAILY_INTERVALS


def _validate(period: str, interval: str) -> None:
    if period not in ALLOWED_PERIODS:
        raise MarketDataError(f"Geçersiz dönem: '{period}'. Geçerli değerler: {', '.join(sorted(ALLOWED_PERIODS))}.", 400)
    if interval not in ALLOWED_INTERVALS:
        raise MarketDataError(f"Geçersiz aralık: '{interval}'. Geçerli değerler: {', '.join(sorted(ALLOWED_INTERVALS))}.", 400)
    allowed = _INTRADAY_MAX_PERIOD.get(interval)
    if allowed is not None and period not in allowed:
        raise MarketDataError(f"'{interval}' aralığı için en fazla şu dönemler kullanılabilir: {', '.join(sorted(allowed))}.", 400)


def _clean_frame(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["Open", "High", "Low", "Close", "Volume"]
    missing = [c for c in cols if c not in df.columns]
    for c in missing:
        df[c] = 0.0 if c == "Volume" else np.nan
    out = df[cols].copy()
    out = out.dropna(subset=["Close"])
    for c in ("Open", "High", "Low"):
        out[c] = out[c].fillna(out["Close"])
    out["Volume"] = out["Volume"].fillna(0)
    idx = pd.to_datetime(out.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out.index = idx
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out.attrs = dict(df.attrs)
    return out


# --------------------------------------------------------------------------- sağlayıcılar
class MarketDataProvider(ABC):
    """Fiyat verisi sağlayıcı arayüzü: günlük/saatlik mum verisi (anlık fiyat buradan türetilir)."""

    @abstractmethod
    def fetch_history(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        """Ham OHLCV verisini (Open/High/Low/Close/Volume sütunları) zaman indeksiyle döner."""


class YahooProvider(MarketDataProvider):
    """Mevcut yfinance mantığı; davranışı değişmedi."""

    def fetch_history(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        import yfinance as yf

        ticker = yf.Ticker(symbol)
        # İç zaman aşımı geniştir: sağlayıcının ilk oturum kurulumu ~10 sn sürebilir ve kısa iç süre boş veriyle sonuçlanır.
        # Kullanıcının bekleme süresi `_fetch_raw` içindeki dış sınırla (EXTERNAL_TIMEOUT) korunur.
        df = ticker.history(period=period, interval=interval, auto_adjust=False, actions=False, timeout=30)
        try:
            currency = (ticker.history_metadata or {}).get("currency")
            if currency:
                df.attrs["currency"] = currency
        except Exception:  # pragma: no cover - meta veri isteğe bağlı
            pass
        return df


# BINANCE_API_BASE ortam değişkeniyle değiştirilebilir (örn. bölge engeli durumunda alternatif bir uç nokta için).
BINANCE_API_BASE = os.getenv("BINANCE_API_BASE", "https://api.binance.com")
# api.binance.com'a hiç ulaşılamazsa (451 bölge engeli veya bağlantı hatası) denenecek herkese açık yedek uç nokta.
BINANCE_FALLBACK_API_BASE = "https://data-api.binance.vision"
_BINANCE_KLINES_LIMIT = 1000  # Binance herkese açık uç nokta üst sınırı
_BINANCE_INTERVAL_MAP = {"15m": "15m", "30m": "30m", "60m": "1h", "1h": "1h", "1d": "1d", "1wk": "1w", "1mo": "1M"}
_BINANCE_PERIOD_DAYS = {"5d": 5, "1mo": 30, "3mo": 90, "6mo": 182, "1y": 365,
                        "2y": 730, "5y": 1825, "10y": 3650, "ytd": 365, "max": 3650}
_BINANCE_INTERVAL_MINUTES = {"15m": 15, "30m": 30, "60m": 60, "1h": 60, "1d": 1440, "1wk": 10080, "1mo": 43200}

# Binance'e yönlendirilen tek sembol kaynağı: açık liste (sonek sezgisi yanlış pozitif/negatif üretebilirdi).
# Her Binance sembolünün Yahoo karşılığı, iki Binance uç noktasına da ulaşılamadığında son çare olarak kullanılır.
_BINANCE_TO_YAHOO = {
    "BTCUSDT": "BTC-USD",
    "ETHUSDT": "ETH-USD",
    "BNBUSDT": "BNB-USD",
    "SOLUSDT": "SOL-USD",
    "XRPUSDT": "XRP-USD",
    "ADAUSDT": "ADA-USD",
    "DOGEUSDT": "DOGE-USD",
    "AVAXUSDT": "AVAX-USD",
}
BINANCE_SYMBOLS = frozenset(_BINANCE_TO_YAHOO)


class BinancePublicProvider(MarketDataProvider):
    """Kripto için Binance'in herkese açık, anahtarsız piyasa verisi uç noktası (mum verisi). Emir/hesap uç noktası
    kullanılmaz. api.binance.com'a ulaşılamazsa (451 bölge engeli veya bağlantı hatası) data-api.binance.vision
    denenir; o da başarısız olursa sembolün Yahoo karşılığına geri dönülür."""

    def _klines(self, base: str, symbol: str, period: str, interval: str) -> list:
        binance_interval = _BINANCE_INTERVAL_MAP.get(interval, "1d")
        days = _BINANCE_PERIOD_DAYS.get(period, 365)
        minutes = _BINANCE_INTERVAL_MINUTES.get(interval, 1440)
        limit = min(_BINANCE_KLINES_LIMIT, max(2, int(days * 1440 / minutes) + 1))
        resp = httpx.get(
            f"{base}/api/v3/klines",
            params={"symbol": symbol, "interval": binance_interval, "limit": limit},
            timeout=settings.external_timeout,
        )
        if resp.status_code == 451:
            raise MarketDataError(f"Binance ({base}) kripto verisine bölge engeli (HTTP 451).", 451)
        resp.raise_for_status()
        return resp.json()

    def fetch_history(self, symbol: str, period: str, interval: str) -> pd.DataFrame:
        rows = None
        for base in (BINANCE_API_BASE, BINANCE_FALLBACK_API_BASE):
            try:
                logger.info("Binance mum verisi isteniyor (%s): %s", base, symbol)
                rows = self._klines(base, symbol, period, interval)
                break
            except Exception as exc:
                logger.warning("Binance kaynağına ulaşılamadı (%s), sıradaki kaynak denenecek: %s — %s", base, symbol, exc)

        if rows is None:
            yahoo_symbol = _BINANCE_TO_YAHOO.get(symbol)
            if not yahoo_symbol:
                raise MarketDataError(f"'{symbol}' için kripto veri kaynaklarına ulaşılamadı.", 503)
            logger.warning("Binance kaynaklarına ulaşılamadı, '%s' için Yahoo karşılığına geçiliyor: %s", symbol, yahoo_symbol)
            return _yahoo_provider.fetch_history(yahoo_symbol, period, interval)

        if not rows:
            return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
        idx = pd.to_datetime([row[0] for row in rows], unit="ms")
        df = pd.DataFrame({
            "Open": [float(row[1]) for row in rows],
            "High": [float(row[2]) for row in rows],
            "Low": [float(row[3]) for row in rows],
            "Close": [float(row[4]) for row in rows],
            "Volume": [float(row[5]) for row in rows],
        }, index=idx)
        df.attrs["currency"] = "USD"
        return df


_yahoo_provider = YahooProvider()
_binance_provider = BinancePublicProvider()


def _select_provider(symbol: str) -> MarketDataProvider:
    if symbol in BINANCE_SYMBOLS:
        return _binance_provider
    return _yahoo_provider


# --------------------------------------------------------------------------- veri çekme
def _download(symbol: str, period: str, interval: str) -> pd.DataFrame:
    """Tek dış veri kaynağı noktası (testlerde monkeypatch edilir); sembole göre sağlayıcıya yönlendirir."""
    return _select_provider(symbol).fetch_history(symbol, period, interval)


def _gram_altin_history(period: str, interval: str) -> pd.DataFrame:
    gold = get_history("GC=F", period, interval)
    usdtry = get_history("USDTRY=X", period, interval)
    if is_daily(interval):
        gold = gold.copy()
        gold.index = gold.index.normalize()
        gold = gold[~gold.index.duplicated(keep="last")]
        usd_close = usdtry["Close"].copy()
        usd_close.index = usd_close.index.normalize()
        usd_close = usd_close[~usd_close.index.duplicated(keep="last")]
    else:
        usd_close = usdtry["Close"]
    rate = usd_close.reindex(gold.index.union(usd_close.index)).sort_index().ffill().reindex(gold.index)
    factor = rate / TROY_OUNCE_GRAMS
    out = pd.DataFrame(index=gold.index)
    for c in ("Open", "High", "Low", "Close"):
        out[c] = gold[c] * factor
    out["Volume"] = gold["Volume"]
    out = out.dropna(subset=["Close"])
    out.attrs["currency"] = "TRY"
    stamps = [t for t in (gold.attrs.get("fetched_at"), usdtry.attrs.get("fetched_at")) if t is not None]
    if stamps:  # bileşenlerden eski olanın zamanı
        out.attrs["fetched_at"] = min(stamps)
    return out


def get_history(symbol: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    symbol = normalize_symbol(symbol)
    _validate(period, interval)
    key = (symbol, period, interval)
    if interval == "1d" and period in _SLICEABLE_PERIODS:
        return _history_cache.get(key, lambda: _sliced_history(symbol, period, key))
    return _history_cache.get(key, lambda: _load_history(symbol, period, interval, key))


def _slice_period(df: pd.DataFrame, period: str) -> pd.DataFrame:
    if df.empty:
        return df
    last = df.index[-1]
    if period == "5d":
        out = df.iloc[-5:]
    elif period == "ytd":
        out = df[df.index >= pd.Timestamp(year=last.year, month=1, day=1)]
    else:
        months = {"1mo": 1, "3mo": 3, "6mo": 6, "1y": 12}[period]
        out = df[df.index > last - pd.DateOffset(months=months)]
    out = out.copy()
    out.attrs = dict(df.attrs)
    return out


def _sliced_history(symbol: str, period: str, key: tuple) -> pd.DataFrame:
    """Kısa dönemler 2 yıllık tek indirmeden türetilir (sembol başına tek istek)."""
    base = get_history(symbol, BASE_DAILY_PERIOD, "1d")
    with _lock:
        memo = _slice_memo.get(key)
    if memo is not None and memo[0] == id(base):  # taban veri değişmediyse aynı dilim nesnesi korunur
        return memo[1]
    out = _slice_period(base, period)
    with _lock:
        _slice_memo[key] = (id(base), out)
    return out


def _fetch_raw(symbol: str, period: str, interval: str, key: tuple, timeout: float | None = None) -> pd.DataFrame:
    """Eşzamanlılık sınırı + zaman aşımı. Zaman aşımına uğrayan indirme geç tamamlanırsa sonuç yine önbelleğe yazılır."""
    limit = timeout or settings.external_timeout
    with _download_slots:
        future = submit_io(lambda: _download(symbol, period, interval))
        try:
            return future.result(timeout=limit)
        except FutureTimeout:
            future.add_done_callback(lambda f: _store_late_result(f, key))
            raise TimeoutError(f"Dış kaynak {limit:g} sn içinde yanıt vermedi.") from None


def prime(symbol: str = "USDTRY=X", timeout: float = 30.0) -> bool:
    """Veri sağlayıcısının ilk isteği (oturum çerezi kurulumu) birkaç saniye sürebilir. Önyükleme bunu tek ve
    uzun süreli bir istekle yapar; sonraki istekler hızlı olur. Kullanıcı istekleri bu süreyi beklemez."""
    key = (symbol, BASE_DAILY_PERIOD, "1d")

    def load() -> pd.DataFrame:
        df = _clean_frame(_fetch_raw(symbol, BASE_DAILY_PERIOD, "1d", key, timeout=timeout))
        if df.empty:
            raise ProviderUnavailableError("network", settings.market_error_ttl)
        _stamp(df)
        with _lock:
            _stale_history[key] = df
        return df

    # Aynı anahtar (tek önbellek kaydı) üzerinden: hazırlık sürerken gelen kullanıcı isteği ikinci indirme başlatmaz,
    # süren indirmeyi bekler.
    try:
        _history_cache.get(key, load)
    except Exception as exc:
        logger.warning("Veri sağlayıcısı hazırlığı başarısız: %s", exc)
        return False
    return True


def _store_late_result(future, key: tuple) -> None:
    """Zaman aşımından sonra gelen sonuç da değerlendirilir: veri önbelleğe, hata türü geri çekilme kaydına yazılır
    (böylece geçersiz sembolün ikinci isteği hızlı 404 alır)."""
    symbol = key[0]
    try:
        df = _clean_frame(future.result())
    except Exception as exc:
        _failures.record(symbol, _failure_kind(symbol, _classify_failure(exc)))
        return
    if df.empty:
        _failures.record(symbol, _failure_kind(symbol, "not_found"))
        return
    _failures.reset(symbol)
    _stamp(df)
    _history_cache.set(key, df)
    with _lock:
        _stale_history[key] = df


_RATE_LIMIT_MARKERS = ("429", "too many requests", "rate limit", "ratelimit")
_NOT_FOUND_ERRORS = {"YFTickerMissingError", "YFTzMissingError", "YFPricesMissingError"}


def _classify_failure(exc: BaseException) -> str:
    """Sağlayıcı hatasını sınıflar: "rate_limit" (429), "not_found", "timeout" ya da "network"."""
    name = type(exc).__name__
    if name == "YFRateLimitError":
        return "rate_limit"
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None and exc.response.status_code == 429:
        return "rate_limit"
    if name in _NOT_FOUND_ERRORS:
        return "not_found"
    if isinstance(exc, (TimeoutError, FutureTimeout, httpx.TimeoutException)):
        return "timeout"
    if any(marker in str(exc).lower() for marker in _RATE_LIMIT_MARKERS):
        return "rate_limit"
    return "network"


def _has_known_data(symbol: str) -> bool:
    """Sembol için daha önce veri alındıysa boş yanıt "sembol yok" değil, geçici sağlayıcı sorunudur."""
    with _lock:
        return any(k[0] == symbol for k in _stale_history)


def _failure_kind(symbol: str, kind: str) -> str:
    """Katalog / önyükleme sembolü ya da daha önce verisi alınmış sembol için "yok" sonucu ağ hatasına çevrilir."""
    if kind == "not_found" and (symbol in _KNOWN_VALID_SYMBOLS or _has_known_data(symbol)):
        return "network"
    return kind


def _failure_error(symbol: str, kind: str, retry_after: float) -> MarketDataError:
    if kind == "not_found":
        return SymbolNotFoundError(symbol)
    return ProviderUnavailableError(kind, retry_after)


def _download_guarded(symbol: str, period: str, interval: str, key: tuple) -> pd.DataFrame:
    """Geri çekilme penceresindeyse sağlayıcıya gitmeden aynı hatayı döner; sonucu sınıflayıp kaydeder."""
    blocked = _failures.active(symbol)
    if blocked is not None:
        raise _failure_error(symbol, *blocked)
    try:  # yavaşlayan tek bir kaynak tüm sayfayı bekletmesin
        df = _clean_frame(_fetch_raw(symbol, period, interval, key))
    except MarketDataError as exc:
        if exc.status_code < 500 and exc.status_code != 451:
            raise
        kind = "network"
    except Exception as exc:
        kind = _failure_kind(symbol, _classify_failure(exc))
    else:
        if not df.empty:
            _failures.reset(symbol)
            return _stamp(df)
        kind = _failure_kind(symbol, "not_found")
    logger.warning("Veri çekilemedi %s (%s)", symbol, kind)
    raise _failure_error(symbol, kind, _failures.record(symbol, kind))


def _load_history(symbol: str, period: str, interval: str, key: tuple) -> pd.DataFrame:
    try:
        if symbol == GRAM_ALTIN:
            df = _gram_altin_history(period, interval)
            if df.empty:  # bileşenler katalogda: boş sonuç geçici sağlayıcı sorunudur
                raise ProviderUnavailableError("network", settings.market_error_ttl)
        else:
            df = _download_guarded(symbol, period, interval, key)
    except ProviderUnavailableError:
        with _lock:
            stale = _stale_history.get(key)
        if stale is not None:  # son başarılı veri varsa o döner
            return stale
        raise

    with _lock:
        _stale_history[key] = df
    return df


# --------------------------------------------------------------------------- göstergeler
def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close = out["Close"]
    out["EMA9"] = close.ewm(span=9, adjust=False).mean()
    out["EMA21"] = close.ewm(span=21, adjust=False).mean()
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    out["BB_MIDDLE"] = mid
    out["BB_UPPER"] = mid + 2 * std
    out["BB_LOWER"] = mid - 2 * std
    return out


def format_time(ts: pd.Timestamp, interval: str) -> str | int:
    if is_daily(interval):
        return ts.strftime("%Y-%m-%d")
    return int(pd.Timestamp(ts).tz_localize("UTC").timestamp()) if ts.tzinfo is None else int(ts.timestamp())


def _num(value: float, digits: int = 6) -> float | None:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return None
    return round(float(value), digits)


def _line(df: pd.DataFrame, column: str, times: list) -> list[dict]:
    return [{"time": t, "value": _num(v)} for t, v in zip(times, df[column].to_numpy()) if not pd.isna(v)]


def get_chart(symbol: str, period: str = "1y", interval: str = "1d") -> dict[str, Any]:
    symbol = normalize_symbol(symbol)
    raw = get_history(symbol, period, interval)
    df = compute_indicators(raw)
    times = [format_time(ts, interval) for ts in df.index]
    candles = [
        {"time": t, "open": _num(o), "high": _num(h), "low": _num(lo), "close": _num(c), "volume": _num(v, 2) or 0.0}
        for t, o, h, lo, c, v in zip(times, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"])
    ]
    volume = [
        {"time": t, "value": _num(v, 2) or 0.0, "color": "#26a69a" if c >= o else "#ef5350"}
        for t, o, c, v in zip(times, df["Open"], df["Close"], df["Volume"])
    ]
    info = asset_info(symbol)
    return {
        "symbol": symbol,
        "name": info["name"],
        "category": info["category_label"],
        "currency": resolve_currency(symbol, raw),
        "period": period,
        "interval": interval,
        "candles": candles,
        "volume": volume,
        "indicators": {
            "ema9": _line(df, "EMA9", times),
            "ema21": _line(df, "EMA21", times),
            "bollinger_upper": _line(df, "BB_UPPER", times),
            "bollinger_middle": _line(df, "BB_MIDDLE", times),
            "bollinger_lower": _line(df, "BB_LOWER", times),
        },
        "quote": _quote_from_frame(symbol, raw),
    }


# --------------------------------------------------------------------------- fiyatlar
def _quote_from_frame(symbol: str, df: pd.DataFrame) -> dict[str, Any]:
    last = float(df["Close"].iloc[-1])
    prev = float(df["Close"].iloc[-2]) if len(df) > 1 else last
    change = last - prev
    info = asset_info(symbol)
    fetched_at = _iso(df.attrs.get("fetched_at") or time.time())
    return {
        "symbol": symbol,
        "name": info["name"],
        "category": info["category_label"],
        "currency": resolve_currency(symbol, df),
        "price": _num(last),
        "previous_close": _num(prev),
        "change": _num(change),
        "change_pct": _num((change / prev * 100) if prev else 0.0, 4),
        "updated_at": df.index[-1].isoformat(),  # son mum zamanı
        "fetched_at": fetched_at,  # verinin sağlayıcıdan alındığı an
        "price_as_of": fetched_at,
        "price_stale": False,
    }


def _with_age(quote: dict[str, Any]) -> dict[str, Any]:
    """Önbellekteki fiyatın yaşı her istekte yeniden hesaplanır."""
    fetched = datetime.fromisoformat(quote["fetched_at"])
    age = max(0.0, (datetime.now(timezone.utc) - fetched).total_seconds())
    return {**quote, "price_age_seconds": round(age, 1)}


def _persist(quote: dict[str, Any]) -> None:
    """Başarılı fiyat sembol başına en fazla LAST_PRICE_PERSIST_INTERVAL'de bir kalıcı depoya (arka planda) yazılır."""
    store, symbol, now = _price_store, quote["symbol"], time.monotonic()
    if store is None:
        return
    with _lock:
        last = _persisted_at.get(symbol)
        if last is not None and now - last < settings.last_price_persist_interval:
            return
        _persisted_at[symbol] = now
    submit_background(store.save_last_price, symbol, float(quote["price"]), quote["currency"],
                      datetime.fromisoformat(quote["fetched_at"]))


def _compute_quote(symbol: str) -> dict[str, Any]:
    quote = _quote_from_frame(symbol, get_history(symbol, "5d", "1d"))
    _persist(quote)
    return quote


def _persisted_quote(symbol: str) -> dict[str, Any] | None:
    """Bellekte veri yokken (ör. yeniden başlatma) canlı veri alınamazsa son kayıtlı fiyat — YALNIZCA gösterim için."""
    store = _price_store
    if store is None:
        return None
    try:
        row = store.load_last_price(symbol)
    except Exception as exc:  # pragma: no cover - altyapı hatası
        logger.warning("Son kayıtlı fiyat okunamadı %s: %s", symbol, exc)
        return None
    if not row:
        return None
    fetched_at = row["fetched_at"]
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    info = asset_info(symbol)
    as_of = fetched_at.isoformat()
    return _with_age({
        "symbol": symbol, "name": info["name"], "category": info["category_label"],
        "currency": row["currency"], "price": _num(float(row["price"])),
        "previous_close": None, "change": None, "change_pct": None,
        "updated_at": as_of, "fetched_at": as_of, "price_as_of": as_of, "price_stale": True,
    })


def get_quote(symbol: str) -> dict[str, Any]:
    """Gösterim fiyatı: canlı/önbellek; ikisi de yoksa son kayıtlı fiyat (`price_stale: true`)."""
    symbol = normalize_symbol(symbol)
    try:
        quote = _quote_cache.get(symbol, lambda: _compute_quote(symbol))
    except ProviderUnavailableError:
        fallback = _persisted_quote(symbol)
        if fallback is None:
            raise
        return fallback
    return _with_age(quote)


def _refresh_base(symbol: str) -> pd.DataFrame:
    """Önbellekleri atlayıp günlük taban veriyi sağlayıcıdan yeniden çeker (geri çekilme penceresine uyar)."""
    key = (symbol, BASE_DAILY_PERIOD, "1d")
    if symbol == GRAM_ALTIN:
        for component in ("GC=F", "USDTRY=X"):
            _refresh_base(component)
        df = _gram_altin_history(BASE_DAILY_PERIOD, "1d")
        if df.empty:
            raise ProviderUnavailableError("network", settings.market_error_ttl)
    else:
        df = _download_guarded(symbol, BASE_DAILY_PERIOD, "1d", key)
    _history_cache.set(key, df)
    with _lock:
        _stale_history[key] = df
    return df


def get_order_quote(symbol: str) -> dict[str, Any]:
    """Emir fiyatı: yaşı MAX_ORDER_PRICE_AGE'i aşmayan canlı fiyat. Kalıcı yedek fiyat ASLA kullanılmaz.
    Önbellekteki fiyat eskiyse önce taze fiyat çekilir; olmazsa 503 + Retry-After."""
    symbol = normalize_symbol(symbol)
    max_age = settings.max_order_price_age
    try:
        quote = _with_age(_quote_cache.get(symbol, lambda: _compute_quote(symbol)))
        if quote["price_age_seconds"] <= max_age:
            return quote
    except ProviderUnavailableError:
        pass
    try:
        base = _refresh_base(symbol)
    except ProviderUnavailableError as exc:
        raise OrderPriceUnavailableError(exc.retry_after or settings.market_error_ttl) from None
    sliced = _slice_period(base, "5d")
    _history_cache.set((symbol, "5d", "1d"), sliced)
    fresh = _quote_from_frame(symbol, sliced)
    _quote_cache.set(symbol, fresh)
    _persist(fresh)
    quote = _with_age(fresh)
    if quote["price_age_seconds"] > max_age:  # sağlayıcı yanıt vermedi, elde yalnızca eski veri var
        blocked = _failures.active(symbol)
        raise OrderPriceUnavailableError(blocked[1] if blocked else settings.market_error_ttl)
    return quote


def get_quotes(symbols: list[str]) -> list[dict[str, Any]]:
    def safe(sym: str) -> dict[str, Any]:
        try:
            return get_quote(sym)
        except MarketDataError as exc:
            return {"symbol": sym, "name": asset_info(sym)["name"], "error": exc.message}

    return list(_executor.map(safe, symbols))


def get_usdtry() -> float:
    return float(get_quote("USDTRY=X")["price"])


def get_eurtry() -> float:
    return float(get_quote("EURTRY=X")["price"])


def get_market_overview(category: str | None = None) -> dict[str, Any]:
    if category is not None and category not in CATALOG:
        raise MarketDataError(f"Geçersiz kategori: '{category}'. Geçerli değerler: {', '.join(CATALOG)}.", 400)
    keys = [category] if category else list(CATALOG)
    return {
        key: {"label": CATALOG[key]["label"], "quotes": get_quotes([s for s, _ in CATALOG[key]["assets"]])}
        for key in keys
    }


def list_catalog() -> dict[str, Any]:
    return {
        key: {"label": cat["label"], "assets": [{"symbol": s, "name": n} for s, n in cat["assets"]]}
        for key, cat in CATALOG.items()
    }


# --------------------------------------------------------------------------- arama
def _tr_fold(text: str) -> str:
    table = str.maketrans({"İ": "i", "I": "ı", "Ş": "ş", "Ğ": "ğ", "Ü": "ü", "Ö": "ö", "Ç": "ç"})
    folded = text.translate(table).lower()
    return folded.translate(str.maketrans("ıişğüöç", "iisguoc"))


def _remote_search(query: str, limit: int) -> list[dict[str, str]]:
    import yfinance as yf

    results = yf.Search(query, max_results=limit, news_count=0, timeout=int(settings.external_timeout)).quotes or []
    return [
        {
            "symbol": q.get("symbol", ""),
            "name": q.get("shortname") or q.get("longname") or q.get("symbol", ""),
            "exchange": q.get("exchDisp") or q.get("exchange") or "",
            "type": q.get("typeDisp") or q.get("quoteType") or "",
            "source": "arama",
        }
        for q in results
        if q.get("symbol")
    ]


def search(query: str, limit: int = 10, remote: Callable[[str, int], list[dict]] | None = None) -> list[dict[str, str]]:
    query = (query or "").strip()
    if len(query) < 1:
        raise MarketDataError("Arama ifadesi en az 1 karakter olmalıdır.", 400)
    key = (_tr_fold(query), limit)
    with _lock:
        cached = _search_cache.get(key)
    if cached is not None:
        return cached

    needle = _tr_fold(query)
    local = [
        {"symbol": a["symbol"], "name": a["name"], "exchange": a["category_label"], "type": "Katalog", "source": "katalog"}
        for a in ASSET_INDEX.values()
        if needle in _tr_fold(a["symbol"]) or needle in _tr_fold(a["name"])
    ]
    try:
        external = (remote or _remote_search)(query, limit)
    except Exception as exc:
        logger.info("Uzak arama başarısız: %s", exc)
        external = []

    seen: set[str] = set()
    merged: list[dict[str, str]] = []
    for item in local + external:
        if item["symbol"] not in seen:
            seen.add(item["symbol"])
            merged.append(item)
    merged = merged[:limit]
    with _lock:
        _search_cache[key] = merged
    return merged
