"""Veri dayanıklılığı: hata türü ayrımı, geri çekilme önbelleği ve bayat fiyat işareti (ağsız)."""
from __future__ import annotations

import time

import httpx
import pytest

from backend.core.cache import FailureBackoff
from backend import main
from backend.services import market_data
from backend.services.market_data import PROVIDER_UNAVAILABLE_MESSAGE, ProviderUnavailableError, SymbolNotFoundError
from backend.services.portfolio_db import PortfolioService
from backend.tests.conftest import synthetic_ohlcv
from backend.tests.test_api import client, signup  # noqa: F401  (fikstür)

PW = "Yildiz7Kule"


class YFRateLimitError(Exception):
    """yfinance'in 429 istisnasıyla aynı adı taşır (sınıflandırma ada göre yapılır)."""


def _counting(monkeypatch, behaviour):
    calls: list[tuple] = []

    def fake(symbol, period, interval):
        calls.append((symbol, period, interval))
        return behaviour(symbol, period, interval)

    monkeypatch.setattr(market_data, "_download", fake)
    return calls


def _rate_limited(symbol, period, interval):
    raise YFRateLimitError("Too Many Requests. Rate limited. Try after a while.")


def _empty(symbol, period, interval):
    return synthetic_ohlcv(symbol, period, interval).iloc[0:0]


# --------------------------------------------------------------------------- sınıflandırma
@pytest.mark.parametrize("exc, kind", [
    (YFRateLimitError("x"), "rate_limit"),
    (RuntimeError("HTTP Error 429: Too Many Requests"), "rate_limit"),
    (httpx.HTTPStatusError("x", request=httpx.Request("GET", "http://t"), response=httpx.Response(429)), "rate_limit"),
    (TimeoutError("yavaş"), "timeout"),
    (httpx.ConnectTimeout("yavaş"), "timeout"),
    (ConnectionError("bağlantı koptu"), "network"),
    (type("YFTzMissingError", (Exception,), {})("possibly delisted"), "not_found"),
])
def test_failure_classification(exc, kind):
    assert market_data._classify_failure(exc) == kind


# --------------------------------------------------------------------------- API yanıtları
def test_rate_limit_returns_503_with_retry_after(client, monkeypatch):  # noqa: F811
    _counting(monkeypatch, _rate_limited)
    r = client.get("/api/v1/market/quote/AAPL")
    assert r.status_code == 503
    assert r.json()["detail"] == PROVIDER_UNAVAILABLE_MESSAGE
    assert int(r.headers["Retry-After"]) == market_data.settings.market_error_ttl


def test_unknown_symbol_returns_fast_404(client, monkeypatch):  # noqa: F811
    calls = _counting(monkeypatch, _empty)
    started = time.monotonic()
    r = client.get("/api/v1/market/quote/YOKBOYLE")
    assert time.monotonic() - started < 2
    assert r.status_code == 404 and r.json()["detail"] == "Sembol bulunamadı: YOKBOYLE"
    assert "Retry-After" not in r.headers
    assert client.get("/api/v1/market/chart/YOKBOYLE").status_code == 404
    assert len(calls) == 1  # "sembol yok" hatırlanır; ikinci istek sağlayıcıya gitmez


def test_malformed_symbol_is_404_without_provider_call(client, monkeypatch):  # noqa: F811
    calls = _counting(monkeypatch, synthetic_ohlcv)
    r = client.get("/api/v1/market/quote/%3Cscript%3E")
    assert r.status_code == 404 and r.json()["detail"].startswith("Sembol bulunamadı")
    assert calls == []


# --------------------------------------------------------------------------- geri çekilme
def test_backoff_window_skips_provider(monkeypatch):
    calls = _counting(monkeypatch, _rate_limited)
    with pytest.raises(ProviderUnavailableError) as first:
        market_data.get_history("AAPL", "2y", "1d")
    with pytest.raises(ProviderUnavailableError) as second:
        market_data.get_quote("AAPL")  # aynı sembol, başka dönem: yine sağlayıcıya gidilmez
    assert len(calls) == 1
    assert first.value.reason == second.value.reason == "rate_limit"
    assert 1 <= second.value.retry_after <= first.value.retry_after


def test_success_resets_backoff(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(market_data, "_failures", FailureBackoff(30, 300, 600, clock=lambda: clock[0]))
    calls = _counting(monkeypatch, _rate_limited)
    with pytest.raises(ProviderUnavailableError) as exc:
        market_data.get_history("MSFT", "2y", "1d")
    assert exc.value.retry_after == 30
    clock[0] += 31
    with pytest.raises(ProviderUnavailableError) as exc:
        market_data.get_history("MSFT", "2y", "1d")
    assert exc.value.retry_after == 60  # art arda 429 → süre ikiye katlanır

    clock[0] += 61
    monkeypatch.setattr(market_data, "_download", lambda *a: calls.append(a) or synthetic_ohlcv(*a))
    assert not market_data.get_history("MSFT", "2y", "1d").empty
    assert market_data._failures.active("MSFT") is None

    market_data._history_cache.clear()
    market_data._stale_history.clear()
    monkeypatch.setattr(market_data, "_download", lambda *a: calls.append(a) or _rate_limited(*a))
    with pytest.raises(ProviderUnavailableError) as exc:
        market_data.get_history("MSFT", "2y", "1d")
    assert exc.value.retry_after == 30  # başarı sayaç ve pencereyi sıfırladı
    assert len(calls) == 4


def test_rate_limit_backoff_is_capped():
    clock = [0.0]
    backoff = FailureBackoff(30, 300, 600, clock=lambda: clock[0])
    delays = [backoff.record("X", "rate_limit") for _ in range(6)]
    assert delays == [30, 60, 120, 240, 300, 300]
    assert backoff.record("Y", "timeout") == 30 and backoff.record("Z", "not_found") == 600  # ilk TTL verilmezse uzun
    clock[0] = 601
    assert backoff.active("X") is None and backoff.active("Z") is None


def test_backoff_window_still_serves_last_good_data(monkeypatch):
    first = market_data.get_history("NVDA", "2y", "1d")
    market_data._history_cache.clear()
    calls = _counting(monkeypatch, _rate_limited)
    assert market_data.get_history("NVDA", "2y", "1d") is first
    market_data._history_cache.clear()
    assert market_data.get_history("NVDA", "2y", "1d") is first
    assert len(calls) == 1


def test_empty_response_for_known_symbol_is_not_404(monkeypatch):
    first = market_data.get_history("NVDA", "2y", "1d")
    market_data._history_cache.clear()
    _counting(monkeypatch, _empty)
    assert market_data.get_history("NVDA", "2y", "1d") is first  # 429 kaynaklı boş yanıt "sembol yok" sayılmaz
    assert market_data._failures.active("NVDA")[0] == "network"


def test_late_empty_result_marks_symbol_not_found():
    from concurrent.futures import Future

    future: Future = Future()
    future.set_result(_empty("UYDURMA", "2y", "1d"))
    market_data._store_late_result(future, ("UYDURMA", "2y", "1d"))
    with pytest.raises(SymbolNotFoundError):
        market_data.get_history("UYDURMA", "2y", "1d")


# --------------------------------------------------------------------------- bayat fiyat işareti
def test_portfolio_marks_stale_prices():
    prices = {"THYAO.IS": (300.0, "TRY"), "NVDA": (100.0, "USD")}
    svc = PortfolioService("sqlite://", lambda s: prices[s], lambda: 34.0)
    uid = svc.create_user("bayat_1", password=PW)["id"]
    svc.buy(uid, "THYAO.IS", quantity=10)
    svc.buy(uid, "NVDA", quantity=5)

    fresh = svc.get_portfolio(uid)
    assert fresh["stale_symbols"] == []
    assert all(h["price_stale"] is False for h in fresh["holdings"])

    del prices["NVDA"]  # fiyat alınamıyor
    stale = svc.get_portfolio(uid)
    rows = {h["symbol"]: h for h in stale["holdings"]}
    assert stale["stale_symbols"] == ["NVDA"]
    assert rows["NVDA"]["price_stale"] is True and rows["NVDA"]["price"] == rows["NVDA"]["avg_cost"]
    assert rows["THYAO.IS"]["price_stale"] is False
    assert set(fresh) <= set(stale) and set(fresh["holdings"][0]) <= set(stale["holdings"][0])  # eski alanlar korunur

    board = svc.leaderboard()
    assert board[0]["price_stale"] is True and board[0]["stale_symbols"] == ["NVDA"]


def test_leaderboard_shared_cache_marks_every_holder():
    prices = {"NVDA": (100.0, "USD")}
    svc = PortfolioService("sqlite://", lambda s: prices[s], lambda: 34.0)
    for name in ("lig_a", "lig_b"):
        svc.buy(svc.create_user(name, password=PW)["id"], "NVDA", quantity=1)
    svc.create_user("lig_c", password=PW)
    del prices["NVDA"]
    flags = {r["username"]: r["price_stale"] for r in svc.leaderboard()}
    assert flags == {"lig_a": True, "lig_b": True, "lig_c": False}


def test_leaderboard_and_portfolio_api_flag_stale(client, monkeypatch):  # noqa: F811
    uid, headers = signup(client, "bayat_api")
    assert client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "NVDA", "quantity": 2}, headers=headers).status_code == 200

    board = client.get("/api/v1/leaderboard").json()
    assert board["stale_symbols"] == [] and board["rankings"][0]["price_stale"] is False

    market_data.clear_cache()
    main.app.state.portfolio._invalidate_leaderboard()  # lig önbelleği (LEADERBOARD_CACHE_TTL) atlanır
    original = market_data._download

    def nvda_down(symbol, period, interval):
        if symbol == "NVDA":
            return _rate_limited(symbol, period, interval)
        return original(symbol, period, interval)

    monkeypatch.setattr(market_data, "_download", nvda_down)
    board = client.get("/api/v1/leaderboard").json()
    assert board["stale_symbols"] == ["NVDA"]
    row = next(r for r in board["rankings"] if r["user_id"] == uid)
    assert row["price_stale"] is True and row["stale_symbols"] == ["NVDA"]

    portfolio = client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).json()
    assert portfolio["stale_symbols"] == ["NVDA"] and portfolio["holdings"][0]["price_stale"] is True


# --------------------------------------------------------------------------- geçerli sembol korunur
def test_catalog_symbol_empty_response_is_503_not_404(client, monkeypatch):  # noqa: F811
    assert "AAPL" in market_data.ASSET_INDEX
    calls = _counting(monkeypatch, _empty)
    r = client.get("/api/v1/market/quote/AAPL")
    assert r.status_code == 503 and r.json()["detail"] == PROVIDER_UNAVAILABLE_MESSAGE
    assert "Retry-After" in r.headers
    assert market_data._failures.active("AAPL")[0] == "network"
    assert client.get("/api/v1/market/quote/AAPL").status_code == 503 and len(calls) == 1


@pytest.mark.parametrize("symbol", ["GC=F", "USDTRY=X", "EURTRY=X"])
def test_warmup_and_gold_components_never_not_found(monkeypatch, symbol):
    _counting(monkeypatch, _empty)
    with pytest.raises(ProviderUnavailableError):
        market_data.get_history(symbol, "2y", "1d")
    with pytest.raises(ProviderUnavailableError):  # gram altın da 404 değil 503 alır
        market_data.get_history("GRAM-ALTIN", "1y", "1d")


def test_unknown_symbol_not_found_ttl_is_short_then_long(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(market_data, "_failures", FailureBackoff(30, 300, 600, 60, clock=lambda: clock[0]))
    calls = _counting(monkeypatch, _empty)
    with pytest.raises(SymbolNotFoundError):
        market_data.get_history("KATALOGDISI", "2y", "1d")
    assert market_data._failures.active("KATALOGDISI") == ("not_found", 60)
    clock[0] = 61
    with pytest.raises(SymbolNotFoundError):
        market_data.get_history("KATALOGDISI", "2y", "1d")
    assert market_data._failures.active("KATALOGDISI") == ("not_found", 600)
    assert len(calls) == 2

    clock[0] = 700  # sembol artık veri döndürüyor: başarı sayacı sıfırlar
    monkeypatch.setattr(market_data, "_download", synthetic_ohlcv)
    assert not market_data.get_history("KATALOGDISI", "2y", "1d").empty
    market_data._history_cache.clear()
    market_data._stale_history.clear()
    monkeypatch.setattr(market_data, "_download", _empty)
    with pytest.raises(SymbolNotFoundError):
        market_data.get_history("KATALOGDISI", "2y", "1d")
    assert market_data._failures.active("KATALOGDISI") == ("not_found", 60)


# --------------------------------------------------------------------------- bellek sınırı
def test_backoff_prunes_expired_entries_and_streaks():
    clock = [0.0]
    backoff = FailureBackoff(30, 300, 600, 60, clock=lambda: clock[0])
    for i in range(50):
        backoff.record(f"S{i}", "rate_limit")
        backoff.record(f"N{i}", "not_found")
    assert len(backoff) == 100 and len(backoff._streaks) == 100
    clock[0] = 31  # 429 kayıtlarının süresi doldu, not_found (60 sn) sürüyor; sayaçlar hâlâ hatırlanır
    backoff.record("X", "timeout")
    assert len(backoff) == 51 and len(backoff._streaks) == 100
    clock[0] = backoff.streak_memory + 1000  # her şey eskidi
    backoff.record("Y", "timeout")
    assert len(backoff) == 1 and backoff._streaks == {}


def test_backoff_caps_entry_count_dropping_earliest_expiry():
    clock = [0.0]
    backoff = FailureBackoff(30, 300, 600, 60, max_entries=5, clock=lambda: clock[0])
    backoff.record("UZUN", "not_found")
    for i in range(10):
        clock[0] += 0.001
        backoff.record(f"K{i}", "timeout")
    assert len(backoff) == 5 and len(backoff._streaks) <= 5
    assert backoff.active("UZUN") is not None  # 60 sn bitişli kayıt, 30 sn'liklerden önce atılmaz
    assert backoff.active("K0") is None and backoff.active("K9") is not None
