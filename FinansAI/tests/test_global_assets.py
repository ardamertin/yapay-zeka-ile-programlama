"""core.global_assets: varlık evreni, para birimi eşlemesi, kur ve ticker arama (internet gerektirmez)."""
import numpy as np
import pytest

import core.global_assets as ga
from core.data_loader import GRAM_ALTIN, TROY_OUNCE_GRAMS, fetch_stock_data


@pytest.fixture(autouse=True)
def _clear_fx_cache():
    ga._fx_cache.clear()
    yield
    ga._fx_cache.clear()


def test_universe_categories_and_gram_gold():
    assert ga.CATEGORIES == ["BIST 100 Öne Çıkanlar", "ABD Teknoloji & Devler", "Küresel Endeksler",
                             "Emtia & Döviz", "Kripto"]
    sizes = {c: len(v) for c, v in ga.ASSET_UNIVERSE.items()}
    assert sizes == {"BIST 100 Öne Çıkanlar": 15, "ABD Teknoloji & Devler": 10, "Küresel Endeksler": 7,
                     "Emtia & Döviz": 6, "Kripto": 3}
    gram = ga.asset_info("gram-altin")
    assert gram.symbol == GRAM_ALTIN and gram.is_virtual and gram.wallet_currency == "TRY"
    assert len(ga.list_assets(["Kripto"])) == 3
    with pytest.raises(KeyError):
        ga.list_assets(["Yok"])


@pytest.mark.parametrize("symbol, quote, wallet", [
    ("THYAO.IS", "TRY", "TRY"), ("XU100.IS", "TRY", "TRY"), (GRAM_ALTIN, "TRY", "TRY"),
    ("USDTRY=X", "TRY", "TRY"), ("EURTRY=X", "TRY", "TRY"), ("NVDA", "USD", "USD"), ("GC=F", "USD", "USD"),
    ("BTC-USD", "USD", "USD"), ("^GSPC", "USD", "USD"), ("^GDAXI", "EUR", "USD"), ("^N225", "JPY", "USD"),
    ("RACE.MI", "EUR", "USD"), ("VOD.L", "GBp", "USD"), ("SPOT", "USD", "USD"),
])
def test_currency_mapping(symbol, quote, wallet):
    assert ga.quote_currency(symbol) == quote
    assert ga.wallet_currency(symbol) == wallet


def test_fx_offline_fallback_and_factors():
    assert ga.get_fx_rate("USD", "USD") == (1.0, "identity")
    rate, src = ga.get_fx_rate("USD", "TRY", offline=True)
    assert src == "fallback" and rate == ga.FALLBACK_FX[("USD", "TRY")]
    assert ga.get_live_usdtry(offline=True) == rate
    inv, _ = ga.get_fx_rate("TRY", "USD", offline=True)
    assert np.isclose(inv, 1 / rate)
    assert ga.quote_to_wallet_factor("THYAO.IS") == 1.0 and ga.quote_to_wallet_factor("NVDA") == 1.0
    assert np.isclose(ga.quote_to_wallet_factor("^GDAXI", offline=True), ga.FALLBACK_FX[("EUR", "USD")])
    assert np.isclose(ga.quote_to_wallet_factor("VOD.L", offline=True), 0.01 * ga.FALLBACK_FX[("GBP", "USD")])


def test_live_usdtry_uses_download_then_memory_cache(monkeypatch):
    calls = []
    monkeypatch.setattr(ga, "_download_rate", lambda b, q: calls.append((b, q)) or 41.234)
    assert ga.get_live_usdtry() == 41.234
    assert ga.get_live_usdtry_with_source() == (41.234, "memory") and len(calls) == 1


def test_live_usdtry_safe_when_connection_drops(monkeypatch):
    def boom(*_):
        raise ConnectionError("ağ yok")

    monkeypatch.setattr(ga, "_download_rate", boom)
    monkeypatch.setattr(ga, "fetch_stock_data", lambda *a, **k: (None, "synthetic"))
    assert ga.get_live_usdtry_with_source() == (ga.FALLBACK_FX[("USD", "TRY")], "fallback")


def test_search_universe_by_name_and_symbol():
    syms = [a.symbol for a in ga.search_assets("altın", validate=False)]
    assert "GC=F" in syms and GRAM_ALTIN in syms
    assert ga.search_assets("nvidia", validate=False)[0].symbol == "NVDA"
    assert ga.search_assets("THYAO", validate=False)[0].symbol == "THYAO.IS"
    assert ga.search_assets("   ") == []


def test_custom_ticker_validation(monkeypatch):
    known = {"SPOT": ("Spotify Technology", "USD"), "ENKAI.IS": ("Enka İnşaat", "TRY"),
             "RACE.MI": ("Ferrari", "EUR")}
    monkeypatch.setattr(ga, "_yf_lookup", lambda s: known.get(s, (None, None)))

    spot = ga.search_assets("spot")[0]
    assert (spot.symbol, spot.category, spot.wallet_currency) == ("SPOT", ga.CUSTOM_CATEGORY, "USD")
    enkai = ga.search_assets("ENKAI")[0]                 # .IS son eki otomatik denenir
    assert enkai.symbol == "ENKAI.IS" and enkai.wallet_currency == "TRY"
    race = ga.validate_ticker("race.mi")
    assert race.quote_currency == "EUR" and race.wallet_currency == "USD"
    assert ga.search_assets("ZZZNOTREAL") == []
    assert ga.validate_ticker("SPOT", offline=True) is None
    assert ga.validate_ticker("NVDA", offline=True).category == "ABD Teknoloji & Devler"


def test_gram_gold_is_ounce_times_usdtry():
    gram, src = fetch_stock_data(GRAM_ALTIN, "2y", force_synthetic=True)
    gc, _ = fetch_stock_data("GC=F", "2y", force_synthetic=True)
    fx, _ = fetch_stock_data("USDTRY=X", "2y", force_synthetic=True)
    assert src == "synthetic" and len(gram) == len(gc.index.intersection(fx.index))
    expected = gc["Close"] * fx["Close"] / TROY_OUNCE_GRAMS
    assert np.allclose(gram["Close"], expected.loc[gram.index], rtol=1e-6)
    assert (gram["High"] >= gram[["Open", "Close"]].max(axis=1) - 1e-6).all()
    assert (gram["Low"] <= gram[["Open", "Close"]].min(axis=1) + 1e-6).all()
    price, _ = ga.get_last_price(GRAM_ALTIN, force_synthetic=True)
    assert price > 0
