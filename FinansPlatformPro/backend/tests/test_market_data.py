import re

import httpx
import pandas as pd
import pytest

from backend.services import market_data
from backend.services.market_data import MarketDataError


def test_chart_lightweight_charts_format():
    chart = market_data.get_chart("thyao.is", "1y", "1d")
    assert chart["symbol"] == "THYAO.IS" and chart["currency"] == "TRY"
    candle = chart["candles"][0]
    assert set(candle) == {"time", "open", "high", "low", "close", "volume"}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", candle["time"])
    times = [c["time"] for c in chart["candles"]]
    assert times == sorted(times) and len(times) == len(set(times))
    ind = chart["indicators"]
    assert len(ind["ema9"]) == len(chart["candles"])
    assert len(ind["bollinger_upper"]) == len(chart["candles"]) - 19
    for up, mid, low in zip(ind["bollinger_upper"], ind["bollinger_middle"], ind["bollinger_lower"]):
        assert up["value"] >= mid["value"] >= low["value"]


def test_intraday_uses_unix_timestamps():
    chart = market_data.get_chart("NVDA", "5d", "1h")
    assert isinstance(chart["candles"][0]["time"], int)


def test_gram_altin_is_derived_from_ounce_and_usdtry():
    gram = market_data.get_history("GRAM-ALTIN", "1y", "1d")
    gold = market_data.get_history("GC=F", "1y", "1d")
    usd = market_data.get_history("USDTRY=X", "1y", "1d")
    day = gram.index[-1]
    expected = gold.loc[day, "Close"] * usd.loc[day, "Close"] / market_data.TROY_OUNCE_GRAMS
    assert gram.loc[day, "Close"] == pytest.approx(expected)
    assert market_data.get_quote("gram altin")["currency"] == "TRY"


def test_history_is_cached(monkeypatch):
    calls = []
    original = market_data._download

    def counting(*args):
        calls.append(args)
        return original(*args)

    monkeypatch.setattr(market_data, "_download", counting)
    market_data.get_history("AAPL")
    market_data.get_history("AAPL")
    assert len(calls) == 1


def test_stale_cache_fallback_on_provider_error(monkeypatch):
    first = market_data.get_history("MSFT")
    market_data._history_cache.clear()
    monkeypatch.setattr(market_data, "_download", lambda *a: (_ for _ in ()).throw(RuntimeError("limit")))
    assert market_data.get_history("MSFT") is first


def test_provider_error_without_cache_is_turkish(monkeypatch):
    monkeypatch.setattr(market_data, "_download", lambda *a: (_ for _ in ()).throw(RuntimeError("limit")))
    with pytest.raises(MarketDataError) as exc:
        market_data.get_history("TSLA")
    assert exc.value.status_code == 503 and exc.value.message == market_data.PROVIDER_UNAVAILABLE_MESSAGE


def test_invalid_period_message():
    with pytest.raises(MarketDataError, match="Geçersiz dönem"):
        market_data.get_history("AAPL", "7y")


def test_overview_and_catalog():
    overview = market_data.get_market_overview("kripto")
    assert [q["symbol"] for q in overview["kripto"]["quotes"]] == [
        "BTC-USD", "ETH-USD", "SOL-USD", "BTCUSDT", "ETHUSDT",
    ]
    catalog = market_data.list_catalog()
    assert {"bist", "abd", "endeksler", "emtia_doviz", "kripto"} <= set(catalog)
    kripto_assets = {a["symbol"]: a["name"] for a in catalog["kripto"]["assets"]}
    assert kripto_assets["BTCUSDT"] == "Bitcoin (Binance)"
    assert kripto_assets["ETHUSDT"] == "Ethereum (Binance)"
    with pytest.raises(MarketDataError):
        market_data.get_market_overview("yok")


def test_search_turkish_folding_and_remote_merge():
    results = market_data.search("ereğli")
    assert results[0]["symbol"] == "EREGL.IS"
    assert any(r["symbol"] == "IBM" for r in market_data.search("ibm"))
    assert any(r["symbol"] == "ISCTR.IS" for r in market_data.search("İŞ BANKASI"))


def test_currency_resolution():
    assert market_data.resolve_currency("^GDAXI") == "EUR"
    assert market_data.resolve_currency("XYZ.IS") == "TRY"
    assert market_data.resolve_currency("BTC-USD") == "USD"


# --------------------------------------------------------------------------- sağlayıcı yönlendirmesi
def test_binance_pairs_route_to_binance_provider():
    """Yönlendirme açık sembol listesine (BINANCE_SYMBOLS) göre yapılır, sonek sezgisiyle değil."""
    for symbol in ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "AVAXUSDT"):
        assert isinstance(market_data._select_provider(symbol), market_data.BinancePublicProvider)


def test_catalog_and_other_symbols_stay_on_yahoo():
    assert isinstance(market_data._select_provider("BTC-USD"), market_data.YahooProvider)
    assert isinstance(market_data._select_provider("THYAO.IS"), market_data.YahooProvider)
    assert isinstance(market_data._select_provider("NVDA"), market_data.YahooProvider)
    assert isinstance(market_data._select_provider(market_data.GRAM_ALTIN), market_data.YahooProvider)
    # Listede olmayan, kripto çiftine benzeyen semboller artık sonek sezgisiyle Binance'e yönlenmiyor.
    assert isinstance(market_data._select_provider("SOLTRY"), market_data.YahooProvider)
    assert isinstance(market_data._select_provider("LTCUSDT"), market_data.YahooProvider)


# --------------------------------------------------------------------------- BinancePublicProvider
class _FakeKlinesResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_binance_provider_parses_klines_into_ohlcv(monkeypatch):
    rows = [
        [1700000000000, "100.0", "105.0", "95.0", "102.0", "10.5"],
        [1700003600000, "102.0", "110.0", "101.0", "108.0", "12.0"],
    ]

    def fake_get(url, params=None, timeout=None):
        assert "api.binance.com/api/v3/klines" in url
        assert params["symbol"] == "BTCUSDT"
        return _FakeKlinesResponse(200, rows)

    monkeypatch.setattr(market_data.httpx, "get", fake_get)
    df = market_data.BinancePublicProvider().fetch_history("BTCUSDT", "5d", "1h")
    assert list(df["Close"]) == [102.0, 108.0]
    assert df.attrs.get("currency") == "USD"


def test_binance_provider_uses_configurable_api_base(monkeypatch):
    monkeypatch.setattr(market_data, "BINANCE_API_BASE", "https://ozel-binance-aynasi.ornek")
    seen_urls = []

    def fake_get(url, params=None, timeout=None):
        seen_urls.append(url)
        return _FakeKlinesResponse(200, [[1700000000000, "1", "1", "1", "1", "1"]])

    monkeypatch.setattr(market_data.httpx, "get", fake_get)
    market_data.BinancePublicProvider().fetch_history("BTCUSDT", "5d", "1d")
    assert seen_urls == ["https://ozel-binance-aynasi.ornek/api/v3/klines"]


def test_binance_provider_falls_back_to_secondary_base_on_451(monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(url)
        if market_data.BINANCE_FALLBACK_API_BASE in url:
            return _FakeKlinesResponse(200, [[1700000000000, "1", "1", "1", "1", "1"]])
        return _FakeKlinesResponse(451, [])

    monkeypatch.setattr(market_data.httpx, "get", fake_get)
    df = market_data.BinancePublicProvider().fetch_history("BTCUSDT", "5d", "1d")
    assert calls[0].startswith(market_data.BINANCE_API_BASE)
    assert calls[1].startswith(market_data.BINANCE_FALLBACK_API_BASE)
    assert list(df["Close"]) == [1.0]


def test_binance_provider_falls_back_to_secondary_base_on_connection_error(monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(url)
        if market_data.BINANCE_FALLBACK_API_BASE in url:
            return _FakeKlinesResponse(200, [[1700000000000, "1", "1", "1", "1", "1"]])
        raise httpx.ConnectError("bağlantı kurulamadı")

    monkeypatch.setattr(market_data.httpx, "get", fake_get)
    df = market_data.BinancePublicProvider().fetch_history("BTCUSDT", "5d", "1d")
    assert len(calls) == 2
    assert list(df["Close"]) == [1.0]


def test_binance_provider_falls_back_to_yahoo_when_both_bases_fail(monkeypatch):
    monkeypatch.setattr(market_data.httpx, "get", lambda *a, **k: _FakeKlinesResponse(451, []))
    yahoo_calls = []

    def fake_yahoo(self, symbol, period, interval):
        yahoo_calls.append((symbol, period, interval))
        idx = pd.date_range("2026-01-01", periods=2, freq="D")
        return pd.DataFrame({"Open": [1, 2], "High": [1, 2], "Low": [1, 2],
                              "Close": [1, 2], "Volume": [1, 1]}, index=idx)

    monkeypatch.setattr(market_data.YahooProvider, "fetch_history", fake_yahoo)
    df = market_data.BinancePublicProvider().fetch_history("BTCUSDT", "1y", "1d")
    assert yahoo_calls == [("BTC-USD", "1y", "1d")]
    assert list(df["Close"]) == [1.0, 2.0]


def test_binance_provider_raises_turkish_error_when_unmapped_symbol_and_both_bases_fail(monkeypatch):
    monkeypatch.setattr(market_data.httpx, "get", lambda *a, **k: _FakeKlinesResponse(451, []))
    with pytest.raises(MarketDataError) as exc:
        market_data.BinancePublicProvider().fetch_history("BILINMEYENUSDT", "1y", "1d")
    assert exc.value.status_code == 503 and "ulaşılamadı" in exc.value.message


def _fake_binance_history(self, symbol, period, interval):
    idx = pd.date_range("2026-01-01", periods=3, freq="D")
    return pd.DataFrame({"Open": [10, 11, 12], "High": [10, 11, 12], "Low": [10, 11, 12],
                          "Close": [10, 11, 12], "Volume": [1, 1, 1]}, index=idx)


def test_binance_symbol_error_falls_back_to_stale_cache(monkeypatch):
    """Sağlayıcı hatası (429/zaman aşımı/451) olduğunda mevcut önbellek davranışı korunur."""
    monkeypatch.setattr(market_data, "_download",
                         lambda s, p, i: market_data._select_provider(s).fetch_history(s, p, i))
    monkeypatch.setattr(market_data.BinancePublicProvider, "fetch_history", _fake_binance_history)
    first = market_data.get_history("ETHUSDT", "1y", "1d")
    market_data._history_cache.clear()

    def boom(self, symbol, period, interval):
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(market_data.BinancePublicProvider, "fetch_history", boom)
    assert market_data.get_history("ETHUSDT", "1y", "1d") is first


def test_binance_symbol_error_without_cache_is_turkish(monkeypatch):
    monkeypatch.setattr(market_data, "_download",
                         lambda s, p, i: market_data._select_provider(s).fetch_history(s, p, i))

    def boom(self, symbol, period, interval):
        raise RuntimeError("HTTP 451 bölge engeli")

    monkeypatch.setattr(market_data.BinancePublicProvider, "fetch_history", boom)
    with pytest.raises(MarketDataError) as exc:
        market_data.get_history("SOLUSDT", "1y", "1d")
    assert exc.value.status_code == 503 and exc.value.message == market_data.PROVIDER_UNAVAILABLE_MESSAGE
