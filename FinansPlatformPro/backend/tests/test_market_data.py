import re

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
    assert exc.value.status_code == 503 and "ulaşılamıyor" in exc.value.message


def test_invalid_period_message():
    with pytest.raises(MarketDataError, match="Geçersiz dönem"):
        market_data.get_history("AAPL", "7y")


def test_overview_and_catalog():
    overview = market_data.get_market_overview("kripto")
    assert [q["symbol"] for q in overview["kripto"]["quotes"]] == ["BTC-USD", "ETH-USD", "SOL-USD"]
    catalog = market_data.list_catalog()
    assert {"bist", "abd", "endeksler", "emtia_doviz", "kripto"} <= set(catalog)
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
