"""Performans katmanı: stale-while-revalidate önbellek, zaman aşımı, bloklamayan haber duygusu ve önyükleme."""
import dataclasses
import threading
import time

import pytest

from backend import main
from backend.core.cache import SWRCache, call_with_timeout, drain_background
from backend.services import market_data, sentiment_engine
from backend.tests.conftest import SYNTHETIC_NEWS


def test_swr_returns_fresh_value_without_recompute():
    c = SWRCache(ttl=60)
    calls = []
    assert c.get("k", lambda: calls.append(1) or "v1") == "v1"
    assert c.get("k", lambda: calls.append(1) or "v2") == "v1"
    assert len(calls) == 1


def test_swr_serves_stale_instantly_and_refreshes_in_background():
    c = SWRCache(ttl=0.05, max_stale=60)
    c.get("k", lambda: "eski")
    time.sleep(0.08)
    release = threading.Event()

    def slow_refresh():
        release.wait(2)
        return "yeni"

    started = time.monotonic()
    assert c.get("k", slow_refresh) == "eski"          # bayat veri beklemeden döner
    assert time.monotonic() - started < 0.05
    assert c.get("k", slow_refresh) == "eski"          # yenileme tek sefer tetiklenir
    release.set()
    drain_background()
    assert c.get("k", lambda: "kullanilmamali") == "yeni"


def test_swr_single_flight_for_concurrent_misses():
    c = SWRCache(ttl=60)
    calls = []

    def compute():
        calls.append(1)
        time.sleep(0.1)
        return "v"

    threads = [threading.Thread(target=lambda: c.get("k", compute)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1


def test_swr_does_not_cache_errors_and_keeps_old_value_on_failed_refresh():
    c = SWRCache(ttl=0.01, max_stale=60)
    with pytest.raises(RuntimeError):
        c.get("hata", lambda: (_ for _ in ()).throw(RuntimeError("ağ")))
    assert c.peek("hata") is None
    c.get("k", lambda: "iyi")
    time.sleep(0.02)
    assert c.get("k", lambda: (_ for _ in ()).throw(RuntimeError("ağ"))) == "iyi"
    drain_background()
    assert c.peek("k") == "iyi"  # başarısız yenileme eski veriyi silmez


def test_swr_expires_after_max_stale_and_respects_maxsize():
    c = SWRCache(ttl=0.01, max_stale=0.02, maxsize=2)
    c.get("a", lambda: 1)
    time.sleep(0.03)
    assert c.peek("a") is None and c.get("a", lambda: 2) == 2  # çok eski veri artık sunulmaz
    c.set("b", 1)
    c.set("c", 1)
    assert len(c) == 2 and c.peek("a") is None


def test_call_with_timeout():
    assert call_with_timeout(lambda: 42, 1) == 42
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="yanıt vermedi"):
        call_with_timeout(time.sleep, 0.1, 2)
    assert time.monotonic() - started < 1


def test_slow_provider_is_cut_by_timeout(monkeypatch):
    monkeypatch.setattr(market_data, "settings", dataclasses.replace(market_data.settings, external_timeout=0.1))
    monkeypatch.setattr(market_data, "_download", lambda *a: time.sleep(3))
    started = time.monotonic()
    with pytest.raises(market_data.MarketDataError, match="yanıt vermiyor"):
        market_data.get_history("YAVAS")
    assert time.monotonic() - started < 2


def test_market_history_uses_swr(monkeypatch):
    calls = []
    original = market_data._download
    monkeypatch.setattr(market_data, "_download", lambda *a: calls.append(a) or original(*a))
    first = market_data.get_history("AMZN", "2y")
    key = ("AMZN", "2y", "1d")
    with market_data._history_cache._lock:  # kaydı yapay olarak bayatlat
        ts, value = market_data._history_cache._data[key]
        market_data._history_cache._data[key] = (ts - 120, value)  # TTL (60 sn) geçti, max_stale içinde
    assert market_data.get_history("AMZN", "2y") is first  # eski veri anında
    drain_background()
    assert len(calls) == 2 and market_data._history_cache.is_fresh(key)


def test_short_periods_share_one_download(monkeypatch):
    calls = []
    original = market_data._download
    monkeypatch.setattr(market_data, "_download", lambda *a: calls.append(a) or original(*a))
    frames = {p: market_data.get_history("NFLX", p) for p in ("5d", "1mo", "3mo", "6mo", "1y", "ytd", "2y")}
    assert calls == [("NFLX", "2y", "1d")]  # tek indirme
    assert len(frames["5d"]) == 5 and len(frames["1mo"]) < len(frames["6mo"]) < len(frames["1y"]) < len(frames["2y"])
    last = frames["2y"].index[-1]
    assert frames["1y"].index[0] > last - market_data.pd.DateOffset(years=1)
    assert frames["1y"].attrs.get("currency") == frames["2y"].attrs.get("currency")
    assert market_data.get_quote("NFLX")["price"] == round(float(frames["2y"]["Close"].iloc[-1]), 6)


def test_downloads_are_throttled(monkeypatch):
    monkeypatch.setattr(market_data, "_download_slots", threading.BoundedSemaphore(2))
    active, peak = [0], [0]
    lock = threading.Lock()
    original = market_data._download

    def tracked(*a):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return original(*a)

    monkeypatch.setattr(market_data, "_download", tracked)
    threads = [threading.Thread(target=market_data.get_history, args=(f"T{i}", "2y")) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] <= 2


def test_late_result_after_timeout_is_cached(monkeypatch):
    monkeypatch.setattr(market_data, "settings", dataclasses.replace(market_data.settings, external_timeout=0.05))
    original = market_data._download
    monkeypatch.setattr(market_data, "_download", lambda *a: (time.sleep(0.2), original(*a))[1])
    with pytest.raises(market_data.MarketDataError):
        market_data.get_history("GEC", "2y")
    time.sleep(0.4)
    assert market_data._history_cache.peek(("GEC", "2y", "1d")) is not None  # geç gelen sonuç boşa gitmedi


def test_prime_waits_longer_than_user_timeout(monkeypatch):
    monkeypatch.setattr(market_data, "settings", dataclasses.replace(market_data.settings, external_timeout=0.05))
    original = market_data._download
    monkeypatch.setattr(market_data, "_download", lambda *a: (time.sleep(0.2), original(*a))[1])  # yavaş ilk istek
    assert market_data.prime("USDTRY=X", timeout=2) is True
    assert market_data._history_cache.is_fresh(("USDTRY=X", "2y", "1d"))
    monkeypatch.setattr(market_data, "_download", lambda *a: (_ for _ in ()).throw(RuntimeError("ağ yok")))
    market_data.clear_cache()
    assert market_data.prime("USDTRY=X", timeout=1) is False


def test_peek_sentiment_never_blocks(monkeypatch):
    gate = threading.Event()

    def slow_news(symbol, name, limit):
        gate.wait(2)
        return [dict(a) for a in SYNTHETIC_NEWS]

    monkeypatch.setattr(sentiment_engine, "_fetch_news", slow_news)
    started = time.monotonic()
    assert sentiment_engine.peek_sentiment("NVDA", "NVIDIA") is None
    assert time.monotonic() - started < 0.1
    gate.set()
    drain_background()
    assert sentiment_engine.peek_sentiment("NVDA")["article_count"] == 3


def test_explain_does_not_wait_for_news_then_includes_it(monkeypatch):
    main._ai_cache.clear()
    main._ai_pending_cache.clear()
    gate = threading.Event()
    monkeypatch.setattr(sentiment_engine, "_fetch_news", lambda *a: gate.wait(2) and [dict(x) for x in SYNTHETIC_NEWS])
    started = time.monotonic()
    first = main._explain("THYAO.IS")
    assert time.monotonic() - started < 1.5
    assert first["sentiment_pending"] is True and len(first["breakdown"]) == 4
    gate.set()
    drain_background()
    main._ai_pending_cache.clear()
    second = main._explain("THYAO.IS")
    assert second["sentiment_pending"] is False and second["breakdown"][-1]["label"] == "Haber Duygusu"


def test_warm_up_precomputes_popular_symbols(monkeypatch):
    main._ai_cache.clear()
    main._ai_pending_cache.clear()
    symbols = ["THYAO.IS", "BTC-USD", "AAPL"]
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, warmup_symbols=symbols))
    main.warm_up()
    drain_background()
    for sym in symbols:
        assert market_data._quote_cache.is_fresh(sym)
        assert sentiment_engine._cache.is_fresh(sym)
        assert main._ai_cache.is_fresh(("explain", sym, "1y", True))
        assert main._ai_cache.is_fresh(("anomalies", sym, "1y", 0.03))
        assert main._ai_cache.is_fresh(("forecast", sym, 30, 10000, "2y"))
    started = time.monotonic()
    main._explain("BTC-USD")  # önbellekten
    assert time.monotonic() - started < 0.05


def test_lifespan_starts_warm_up_in_background_without_blocking(monkeypatch):
    from fastapi.testclient import TestClient

    ran = threading.Event()
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, warmup_enabled=True))
    monkeypatch.setattr(main, "warm_up", lambda: (time.sleep(0.3), ran.set()))
    main.app.state.portfolio = main.create_portfolio_service("sqlite://")
    started = time.monotonic()
    with TestClient(main.app) as c:
        assert time.monotonic() - started < 0.3  # açılış önyüklemeyi beklemez
        assert c.get("/api/v1/health").status_code == 200
    drain_background()
    del main.app.state.portfolio
    assert ran.is_set()
