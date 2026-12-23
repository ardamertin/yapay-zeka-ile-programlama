"""Ağ erişimi olmadan çalışan sentetik piyasa verisi düzeni."""
from __future__ import annotations

import dataclasses
import os
import zlib
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

os.environ.setdefault("WARMUP_ENABLED", "false")  # testlerde açılış önyüklemesi (gerçek ağ) çalışmaz

from backend.core import security
from backend.core.cache import drain_background
from backend.services import market_data, portfolio_db, sentiment_engine

BASE_PRICES = {"USDTRY=X": 34.0, "EURTRY=X": 37.0, "GC=F": 2600.0, "THYAO.IS": 300.0, "NVDA": 140.0,
               "BTC-USD": 90000.0, "^GDAXI": 19000.0}


def synthetic_ohlcv(symbol: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    n = {"5d": 5, "1mo": 22, "3mo": 66, "6mo": 126, "1y": 252, "2y": 504}.get(period, 252)
    rng = np.random.default_rng(zlib.crc32(symbol.encode()))
    crypto = symbol.endswith("-USD")
    if interval == "1d":
        idx = pd.date_range(end="2026-11-27", periods=n, freq="D" if crypto else "B")
    else:
        idx = pd.date_range(end="2026-11-27 17:00", periods=n * 8, freq="h")
    drift = 0.0015 if symbol == "USDTRY=X" else 0.0004
    vol = 0.004 if symbol.endswith("=X") else 0.02
    rets = rng.normal(drift, vol, len(idx))
    if len(idx) > 100:
        rets[len(idx) // 2] = 0.15  # bilinçli anomali
    close = BASE_PRICES.get(symbol, 100.0) * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, vol / 3, len(idx)))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, len(idx))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, len(idx))))
    volume = rng.integers(1_000_000, 3_000_000, len(idx)).astype(float)
    if len(idx) > 100:
        volume[len(idx) // 2] *= 8
    if symbol.endswith("=X") or symbol.startswith("^"):
        volume[:] = 0
    df = pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=idx)
    df.attrs["currency"] = "EUR" if symbol == "^GDAXI" else ("TRY" if symbol.endswith(".IS") or symbol.endswith("TRY=X") else "USD")
    return df


@pytest.fixture(autouse=True)
def offline_market(monkeypatch):
    market_data.clear_cache()
    market_data.set_price_store(None)  # kalıcı son fiyat deposu testler arasında taşınmaz
    monkeypatch.setattr(market_data, "_download", synthetic_ohlcv)
    monkeypatch.setattr(market_data, "_remote_search", lambda q, limit: [
        {"symbol": "IBM", "name": "International Business Machines", "exchange": "NYSE", "type": "Hisse", "source": "arama"}
    ])
    yield
    drain_background()
    market_data.set_price_store(None)
    market_data.clear_cache()


@pytest.fixture(autouse=True)
def zero_fx_spread(monkeypatch):
    """Testler varsayılan olarak makassız çalışır; makas davranışı ayrı testte doğrulanır."""
    monkeypatch.setattr(portfolio_db, "settings", dataclasses.replace(portfolio_db.settings, fx_spread=Decimal("0")))


SYNTHETIC_NEWS = [
    {"title": "THYAO rekor yolcu sayısıyla güçlü kâr açıkladı", "summary": "", "publisher": "Test Haber",
     "url": "https://example.com/1", "published_at": "2026-11-27T08:00:00+00:00", "source": "rss"},
    {"title": "Nvidia shares surge after earnings beat expectations", "summary": "", "publisher": "Test News",
     "url": "https://example.com/2", "published_at": "2026-11-26T08:00:00+00:00", "source": "yfinance"},
    {"title": "Hisse senetlerinde satış baskısı sürüyor", "summary": "", "publisher": "Test Haber",
     "url": "https://example.com/3", "published_at": "2026-11-25T08:00:00+00:00", "source": "rss"},
]


@pytest.fixture(autouse=True)
def offline_news(monkeypatch):
    sentiment_engine.clear_cache()
    monkeypatch.setattr(sentiment_engine, "_fetch_news", lambda symbol, name, limit: [dict(a) for a in SYNTHETIC_NEWS])
    yield
    sentiment_engine.clear_cache()


@pytest.fixture(autouse=True)
def fast_password_hashing(monkeypatch):
    """Testlerde şifre özeti düşük iterasyonla üretilir (üretim varsayılanı ayrıca doğrulanır)."""
    monkeypatch.setattr(security, "PASSWORD_ITERATIONS", 1_000)


@pytest.fixture(autouse=True)
def drain_background_tasks(monkeypatch):
    """Arka plan yenilemeleri sahte veri kaynakları geri alınmadan bitirilir (ağa sızma olmaz)."""
    yield
    drain_background()
