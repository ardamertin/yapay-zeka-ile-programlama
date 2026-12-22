"""Veri dayanıklılığı 2: kalıcı son fiyat, emirde fiyat yaşı, lig düzeltmesi/önbelleği, kur indirmeleri (ağsız)."""
from __future__ import annotations

import dataclasses
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, inspect, text

from backend import main
from backend.core.cache import drain_background, submit_background
from backend.core.config import ORDER_PRICE_UNAVAILABLE
from backend.services import market_data, portfolio_db
from backend.services.market_data import OrderPriceUnavailableError, ProviderUnavailableError
from backend.services.portfolio_db import PortfolioError, PortfolioService
from backend.tests.conftest import synthetic_ohlcv
from backend.tests.test_api import client, signup  # noqa: F401  (fikstür)

PW = "Yildiz7Kule"


class YFRateLimitError(Exception):
    """yfinance'in 429 istisnasıyla aynı adı taşır."""


def _rate_limited(symbol, period, interval):
    raise YFRateLimitError("Too Many Requests")


def _down_for(symbols: set[str]):
    def fake(symbol, period, interval):
        if symbol in symbols:
            return _rate_limited(symbol, period, interval)
        return synthetic_ohlcv(symbol, period, interval)
    return fake


class RecordingStore:
    def __init__(self):
        self.saved: list[tuple] = []

    def save_last_price(self, symbol, price, currency, fetched_at):
        self.saved.append((symbol, price, currency, fetched_at))

    def load_last_price(self, symbol):
        return None


def _iso_ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


# --------------------------------------------------------------------------- fiyat yaşı alanları
def test_quote_has_fetched_at_and_age_not_last_candle_time():
    q = market_data.get_quote("AAPL")
    assert q["updated_at"].startswith("2026-11-27")  # son mum (sentetik veride eski)
    fetched = datetime.fromisoformat(q["fetched_at"])
    assert abs((datetime.now(timezone.utc) - fetched).total_seconds()) < 5
    assert 0 <= q["price_age_seconds"] < 5
    assert q["price_stale"] is False and q["price_as_of"] == q["fetched_at"]


# --------------------------------------------------------------------------- kalıcı son fiyat
def test_last_price_written_at_most_once_per_interval(monkeypatch):
    store = RecordingStore()
    market_data.set_price_store(store)
    for _ in range(3):
        market_data.get_quote("AAPL")
        market_data._quote_cache.clear()  # her seferinde yeniden hesapla (yeni başarılı alım)
    drain_background()
    assert [s[0] for s in store.saved] == ["AAPL"]

    market_data._persisted_at["AAPL"] -= market_data.settings.last_price_persist_interval + 1
    market_data.get_quote("AAPL")
    drain_background()
    assert [s[0] for s in store.saved] == ["AAPL", "AAPL"]
    symbol, price, currency, fetched_at = store.saved[0]
    assert currency == "USD" and price > 0 and fetched_at.tzinfo is not None


def test_restart_falls_back_to_last_price_for_display_only(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'son_fiyat.db').as_posix()}"
    svc = main.create_portfolio_service(url)
    uid = svc.create_user("yeniden_basla", password=PW)["id"]
    svc.buy(uid, "NVDA", quantity=2)
    live = market_data.get_quote("NVDA")
    drain_background()
    svc.engine.dispose()

    # "Yeniden başlatma": bellek önbelleği boş, sağlayıcı yanıt vermiyor
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_download", _down_for({"NVDA"}))
    svc2 = main.create_portfolio_service(url)

    q = market_data.get_quote("NVDA")
    assert q["price_stale"] is True and q["price"] == live["price"]
    assert datetime.fromisoformat(q["price_as_of"]) == datetime.fromisoformat(live["fetched_at"])
    assert q["change_pct"] is None

    row = svc2.get_portfolio(uid)["holdings"][0]
    assert row["price_stale"] is True and row["price"] == pytest.approx(live["price"])
    assert datetime.fromisoformat(row["price_as_of"]) == datetime.fromisoformat(live["fetched_at"])

    # Yedek fiyat emir/kopyalama fiyatı olarak ASLA kullanılmaz
    with pytest.raises(OrderPriceUnavailableError):
        market_data.get_order_quote("NVDA")
    with pytest.raises(PortfolioError) as exc:
        svc2.buy(uid, "NVDA", quantity=1)
    assert exc.value.status_code == 503 and exc.value.message == ORDER_PRICE_UNAVAILABLE
    with pytest.raises(PortfolioError) as exc:
        svc2.sell(uid, "NVDA", quantity=1)
    assert exc.value.status_code == 503
    assert svc2.get_portfolio(uid)["holdings"][0]["quantity"] == 2
    svc2.engine.dispose()


def test_last_price_not_overwritten_by_older_value():
    svc = PortfolioService("sqlite://", lambda s: (1.0, "USD"), lambda: 34.0)
    now = datetime.now(timezone.utc)
    svc.save_last_price("AAPL", 200.0, "USD", now)
    svc.save_last_price("AAPL", 150.0, "USD", now - timedelta(minutes=10))
    row = svc.load_last_price("AAPL")
    assert row["price"] == 200.0 and row["fetched_at"] == now
    assert svc.load_last_price("YOK") is None


def test_read_session_cannot_roll_back_inflight_last_price_write():
    """Belirlenimci sıralama: arka plan yazımı INSERT'i gönderip commit'ten önce beklerken istek iş parçacığı bir
    okuma oturumu açıp kapatır. Kilit yoksa bu kapanış paylaşılan bağlantıda ROLLBACK yapar ve satır kaybolur;
    kilitle okuma, yazma bitene kadar bekler."""
    svc = PortfolioService("sqlite://", lambda s: (100.0, "USD"), lambda: 34.0)
    uid = svc.create_user("sirali_yazim", password=PW)["id"]
    flushed, reader_done = threading.Event(), threading.Event()
    writer = threading.current_thread()

    @event.listens_for(svc.SessionLocal, "after_flush")
    def _pause(session, ctx):
        if threading.current_thread() is writer and not flushed.is_set():
            flushed.set()
            reader_done.wait(0.5)  # kilit varsa okuyucu burada bekler; süre dolunca yazma tamamlanır

    def reader():
        flushed.wait(5)
        svc.get_user(uid)
        reader_done.set()

    thread = threading.Thread(target=reader)
    thread.start()
    svc.save_last_price("AAPL", 123.45, "USD", datetime.now(timezone.utc))
    thread.join(5)
    assert flushed.is_set() and reader_done.is_set()
    assert svc.load_last_price("AAPL")["price"] == 123.45


def test_background_last_price_survives_concurrent_request_on_memory_sqlite():
    """StaticPool'da tek bağlantı paylaşılır: arka plandaki son fiyat yazımı, istek iş parçacığının okuma/yazma
    oturumlarıyla iç içe geçip sessizce geri alınmamalı (CI'da görülen aralıklı 'price_stale' hatası)."""
    svc = PortfolioService("sqlite://", lambda s: (100.0, "USD"), lambda: 34.0)
    uid = svc.create_user("es_zamanli", password=PW)["id"]
    now = datetime.now(timezone.utc)
    symbols = [f"S{i}" for i in range(400)]
    errors: list[BaseException] = []
    done = threading.Event()

    def request_thread():
        try:
            while not done.is_set():
                svc.buy(uid, "NVDA", quantity=Decimal("0.01"))
                for _ in range(5):
                    svc.get_user(uid)
                svc.get_portfolio(uid)
                svc.log_event("Deneme", user_id=uid)
        except BaseException as exc:  # pragma: no cover - hata ana iş parçacığında raporlanır
            errors.append(exc)

    worker = threading.Thread(target=request_thread)
    worker.start()
    try:
        for i, sym in enumerate(symbols):
            submit_background(svc.save_last_price, sym, 1.0 + i, "USD", now)
        drain_background(30)
    finally:
        done.set()
        worker.join(30)
    assert not worker.is_alive() and not errors
    assert [s for s in symbols if svc.load_last_price(s) is None] == []
    assert svc.load_last_price("S399")["price"] == 400.0
    assert svc.get_portfolio(uid)["holdings"][0]["quantity"] > 0
    svc.ping()


def test_fallback_price_order_rejected_via_api(client, monkeypatch):  # noqa: F811
    uid, headers = signup(client, "yedek_emir")
    assert client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "NVDA", "quantity": 1}, headers=headers).status_code == 200
    drain_background()
    market_data.clear_cache()
    monkeypatch.setattr(market_data, "_download", _down_for({"NVDA"}))

    assert client.get("/api/v1/market/quote/NVDA").json()["price_stale"] is True
    before = client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).json()
    for path, body in (("buy", {"symbol": "NVDA", "quantity": 1}), ("sell", {"symbol": "NVDA", "quantity": 1}),
                       ("orders", {"symbol": "NVDA", "side": "AL", "quantity": 1})):
        r = client.post(f"/api/v1/users/{uid}/{path}", json=body, headers=headers)
        assert r.status_code == 503, r.json()
        assert r.json()["detail"] == ORDER_PRICE_UNAVAILABLE and int(r.headers["Retry-After"]) >= 1
    after = client.get(f"/api/v1/users/{uid}/portfolio", headers=headers).json()
    assert after["user"]["balances"] == before["user"]["balances"]
    orders = client.get(f"/api/v1/users/{uid}/orders", headers=headers).json()["orders"]
    assert orders[0]["status"] == "HATA" and orders[0]["result_message"] == ORDER_PRICE_UNAVAILABLE


# --------------------------------------------------------------------------- emirde fiyat yaşı
def _stale_stamp(monkeypatch, seconds: float):
    def stamp(df):
        df.attrs["fetched_at"] = time.time() - seconds
        return df
    monkeypatch.setattr(market_data, "_stamp", stamp)


def test_order_price_too_old_and_refresh_fails_is_503(monkeypatch):
    _stale_stamp(monkeypatch, market_data.settings.max_order_price_age + 100)
    assert market_data.get_quote("AAPL")["price_age_seconds"] > market_data.settings.max_order_price_age
    monkeypatch.setattr(market_data, "_download", _rate_limited)
    with pytest.raises(OrderPriceUnavailableError) as exc:
        market_data.get_order_quote("AAPL")
    assert exc.value.status_code == 503 and exc.value.message == ORDER_PRICE_UNAVAILABLE
    assert exc.value.retry_after >= 1
    assert market_data.get_quote("AAPL")["price_stale"] is False  # gösterim eski veriyle sürer


def test_order_price_too_old_is_refreshed_first(monkeypatch):
    _stale_stamp(monkeypatch, market_data.settings.max_order_price_age + 100)
    market_data.get_quote("THYAO.IS")
    monkeypatch.setattr(market_data, "_stamp", lambda df: df.attrs.update(fetched_at=time.time()) or df)
    q = market_data.get_order_quote("THYAO.IS")
    assert q["price_age_seconds"] < 5
    assert market_data.get_quote("THYAO.IS")["price_age_seconds"] < 5  # yenilenen fiyat önbelleğe yazıldı


def test_gram_gold_order_quote_refreshes_components(monkeypatch):
    _stale_stamp(monkeypatch, market_data.settings.max_order_price_age + 100)
    market_data.get_quote(market_data.GRAM_ALTIN)
    monkeypatch.setattr(market_data, "_stamp", lambda df: df.attrs.update(fetched_at=time.time()) or df)
    assert market_data.get_order_quote(market_data.GRAM_ALTIN)["price_age_seconds"] < 5


def test_too_old_price_order_is_503_via_api(client, monkeypatch):  # noqa: F811
    uid, headers = signup(client, "yasli_fiyat")
    _stale_stamp(monkeypatch, market_data.settings.max_order_price_age + 60)
    market_data.get_quote("AAPL")
    monkeypatch.setattr(market_data, "_download", _down_for({"AAPL"}))
    r = client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "AAPL", "quantity": 1}, headers=headers)
    assert r.status_code == 503 and r.json()["detail"] == ORDER_PRICE_UNAVAILABLE
    assert "Retry-After" in r.headers


def test_market_closed_old_candle_but_fresh_fetch_order_passes(client):  # noqa: F811
    uid, headers = signup(client, "kapali_piyasa")
    q = client.get("/api/v1/market/quote/THYAO.IS").json()
    assert q["updated_at"].startswith("2026-11-27") and q["price_age_seconds"] < 5  # son mum eski, veri taze
    r = client.post(f"/api/v1/users/{uid}/buy", json={"symbol": "THYAO.IS", "quantity": 1}, headers=headers)
    assert r.status_code == 200, r.json()
    as_of = datetime.fromisoformat(r.json()["price_as_of"])
    assert abs((datetime.now(timezone.utc) - as_of).total_seconds()) < 10
    tx = client.get(f"/api/v1/users/{uid}/transactions", headers=headers).json()[0]
    assert datetime.fromisoformat(tx["price_as_of"]) == as_of
    order = client.get(f"/api/v1/users/{uid}/orders", headers=headers).json()["orders"][0]
    assert order["status"] == "GERCEKLESTI" and datetime.fromisoformat(order["price_as_of"]) == as_of


def test_portfolio_service_rejects_stale_or_old_provider_prices():
    meta = {"as_of": _iso_ago(10), "stale": False}
    svc = PortfolioService("sqlite://", lambda s: (100.0, "USD", meta), lambda: 34.0)
    uid = svc.create_user("saglayici", password=PW)["id"]
    assert svc.buy(uid, "NVDA", quantity=1)["price_as_of"] == meta["as_of"]

    meta.update(as_of=_iso_ago(portfolio_db.settings.max_order_price_age + 1))
    with pytest.raises(PortfolioError) as exc:
        svc.buy(uid, "NVDA", quantity=1)
    assert exc.value.status_code == 503 and exc.value.retry_after >= 1

    meta.update(as_of=_iso_ago(1), stale=True)
    with pytest.raises(PortfolioError, match="Güncel fiyat alınamadığı"):
        svc.sell(uid, "NVDA", quantity=1)
    assert svc.get_portfolio(uid)["holdings"][0]["price_stale"] is True  # gösterimde kullanılabilir


def test_copy_portfolio_rejects_fallback_price():
    prices = {"NVDA": (100.0, "USD", {"as_of": _iso_ago(1), "stale": False})}
    svc = PortfolioService("sqlite://", lambda s: prices[s], lambda: 34.0)
    leader = svc.create_user("lider_y", password=PW)["id"]
    follower = svc.create_user("takipci_y", password=PW)["id"]
    svc.buy(leader, "NVDA", quantity=10)
    prices["NVDA"] = (100.0, "USD", {"as_of": _iso_ago(1), "stale": True})
    before = svc.get_user(follower)["balances"]
    with pytest.raises(PortfolioError) as exc:
        svc.copy_portfolio(follower, leader)
    assert exc.value.status_code == 503
    assert svc.get_user(follower)["balances"] == before

    prices["NVDA"] = (100.0, "USD", {"as_of": _iso_ago(1), "stale": False})
    result = svc.copy_portfolio(follower, leader)
    assert result["executed"][0]["price_as_of"] == result["price_as_of"]


def test_fx_swap_uses_fresh_order_rate_only():
    svc = PortfolioService("sqlite://", lambda s: (1.0, "USD"), lambda: 34.0,
                           order_fx_provider=lambda: (34.0, {"as_of": _iso_ago(1), "stale": True}))
    uid = svc.create_user("kur_yedek", password=PW)["id"]
    with pytest.raises(PortfolioError) as exc:
        svc.fx_swap(uid, "TRY", 1000)
    assert exc.value.status_code == 503


# --------------------------------------------------------------------------- lig: bayat sembol kendi maliyetiyle
def test_leaderboard_stale_symbol_valued_at_each_users_own_cost():
    prices = {"NVDA": (100.0, "USD")}
    rate = 34.0
    svc = PortfolioService("sqlite://", lambda s: prices[s], lambda: rate)
    a = svc.create_user("ucuz_alan", password=PW)["id"]
    b = svc.create_user("pahali_alan", password=PW)["id"]
    svc.buy(a, "NVDA", quantity=10)
    prices["NVDA"] = (200.0, "USD")
    svc.buy(b, "NVDA", quantity=10)
    del prices["NVDA"]  # fiyat alınamıyor

    rows = {r["user_id"]: r for r in svc.leaderboard()}
    for uid, cost in ((a, 100), (b, 200)):
        user = svc.get_user(uid)["balances"]
        expected = Decimal(str(user["TRY"])) + (Decimal(str(user["USD"])) + 10 * Decimal(cost)) * Decimal(str(rate))
        assert Decimal(str(rows[uid]["equity_try"])) == expected.quantize(Decimal("0.01"))
        assert rows[uid]["price_stale"] is True


# --------------------------------------------------------------------------- lig önbelleği
def test_leaderboard_cache_ttl_and_invalidation_after_money_move():
    calls = []
    prices = {"NVDA": 100.0}

    def provider(symbol):
        calls.append(symbol)
        return prices[symbol], "USD"

    svc = PortfolioService("sqlite://", provider, lambda: 34.0)
    uid = svc.create_user("onbellek_lig", password=PW)["id"]
    svc.buy(uid, "NVDA", quantity=1)
    first = svc.leaderboard(10)
    n = len(calls)
    prices["NVDA"] = 150.0
    assert svc.leaderboard(10) == first and len(calls) == n  # önbellekten
    mutated = svc.leaderboard(10)
    mutated[0]["stale_symbols"].append("X")  # dönen kopya önbelleği bozmaz
    assert svc.leaderboard(10) == first
    assert svc.leaderboard(5) != first  # başka limit ayrı hesaplanır (yeni fiyat)

    svc.log_event("HIZ_SINIRI_ASILDI", ip="1.2.3.4")  # para hareketi değil: önbellek korunur
    assert svc.leaderboard(10) == first

    ts, gen, rows = svc._board_cache[10]
    svc._board_cache[10] = (ts - portfolio_db.settings.leaderboard_cache_ttl - 1, gen, rows)  # TTL doldu
    assert svc.leaderboard(10) != first

    svc.leaderboard(10)
    n = len(calls)
    svc.leaderboard(10)
    assert len(calls) == n  # önbellekten
    svc.buy(uid, "NVDA", quantity=1)  # para hareketi → geçersiz
    n = len(calls)
    svc.leaderboard(10)
    assert len(calls) == n + 1  # yeniden hesaplandı


def test_leaderboard_cache_disabled_with_zero_ttl(monkeypatch):
    monkeypatch.setattr(portfolio_db, "settings", dataclasses.replace(portfolio_db.settings, leaderboard_cache_ttl=0))
    prices = {"NVDA": 100.0}
    svc = PortfolioService("sqlite://", lambda s: (prices[s], "USD"), lambda: 34.0)
    svc.buy(svc.create_user("ttl_sifir", password=PW)["id"], "NVDA", quantity=1)
    first = svc.leaderboard()
    prices["NVDA"] = 300.0
    assert svc.leaderboard() != first


# --------------------------------------------------------------------------- kurlar
def _slow_counting(monkeypatch, delay: float = 0.3):
    calls: list[str] = []
    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def fake(symbol, period, interval):
        with lock:
            calls.append((symbol, period, interval))
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(delay)
        with lock:
            active["now"] -= 1
        return synthetic_ohlcv(symbol, period, interval)

    monkeypatch.setattr(market_data, "_download", fake)
    return calls, active


def test_usdtry_single_cache_key_even_during_prime(monkeypatch):
    calls, _ = _slow_counting(monkeypatch)
    primer = threading.Thread(target=market_data.prime, args=("USDTRY=X", 10))
    primer.start()
    time.sleep(0.05)
    market_data.get_usdtry()
    market_data.get_history("USDTRY=X", "1y", "1d")
    market_data.get_quote(market_data.GRAM_ALTIN)
    primer.join()
    assert [c for c in calls if c[0] == "USDTRY=X"] == [("USDTRY=X", "2y", "1d")]


def test_cold_portfolio_fetches_usd_and_eur_in_parallel(monkeypatch):
    calls, active = _slow_counting(monkeypatch)
    svc = main.create_portfolio_service("sqlite://")
    uid = svc.create_user("paralel_kur", password=PW)["id"]
    started = time.monotonic()
    p = svc.get_portfolio(uid)
    assert time.monotonic() - started < 0.55  # sıralı olsaydı ≥ 0.6 sn
    assert active["max"] >= 2 and p["eur_rate"] is not None
    assert sorted(c[0] for c in calls) == ["EURTRY=X", "USDTRY=X"]


# --------------------------------------------------------------------------- şema
def test_price_as_of_columns_and_last_prices_table_migrated(tmp_path):
    url = f"sqlite:///{(tmp_path / 'eski2.db').as_posix()}"
    engine = create_engine(url)
    with engine.begin() as conn:  # price_as_of sütunları ve last_prices tablosu olmayan eski şema
        conn.execute(text("CREATE TABLE transactions (id INTEGER PRIMARY KEY, user_id INTEGER, kind VARCHAR(20), "
                          "symbol VARCHAR(32), currency VARCHAR(3), quantity NUMERIC(28,6), price NUMERIC(24,6), "
                          "amount NUMERIC(20,2), fx_rate NUMERIC(20,6), realized_pnl NUMERIC(20,2), note VARCHAR(255), "
                          "created_at DATETIME)"))
    engine.dispose()
    svc = PortfolioService(url, lambda s: (100.0, "USD"), lambda: 34.0)
    insp = inspect(svc.engine)
    assert "price_as_of" in {c["name"] for c in insp.get_columns("transactions")}
    assert "price_as_of" in {c["name"] for c in insp.get_columns("order_audit")}
    assert "last_prices" in insp.get_table_names()
    uid = svc.create_user("eski_sema", password=PW)["id"]
    svc.buy(uid, "NVDA", quantity=1)
    assert svc.transactions(uid)[0]["price_as_of"] is not None
    svc.engine.dispose()


def test_provider_unavailable_without_store_still_503(monkeypatch):
    monkeypatch.setattr(market_data, "_download", _rate_limited)
    with pytest.raises(ProviderUnavailableError):
        market_data.get_quote("AAPL")


def test_broker_path_keeps_retry_after_when_price_turns_stale_after_pricing():
    from backend.services.brokers.paper import PaperBroker
    from backend.services.order_service import OrderService

    state = {"calls": 0}

    def provider(symbol):  # ilk çağrı (fiyatlama) taze, broker'daki ikinci çağrı yedek fiyat
        state["calls"] += 1
        return 100.0, "USD", {"as_of": _iso_ago(1), "stale": state["calls"] > 1}

    svc = PortfolioService("sqlite://", provider, lambda: 34.0)
    uid = svc.create_user("broker_yas", password=PW)["id"]
    orders = OrderService(svc, PaperBroker(svc))
    with pytest.raises(PortfolioError) as exc:
        orders.submit(uid, "NVDA", "AL", quantity=1)
    assert exc.value.status_code == 503 and exc.value.retry_after >= 1
    assert svc.list_orders(uid)[0]["status"] == "HATA"
