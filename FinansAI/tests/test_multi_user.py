"""Çok kullanıcılı çift cüzdan, döviz çevirici, para birimi duyarlı işlem ve liderlik tablosu."""
import dataclasses
import sqlite3

import numpy as np
import pytest

from execution.paper_trader import FX_SPREAD, PaperTrader, lot_step

RATE = 40.0


def _factor(symbol):  # EUR kotasyonlu DAX → USD (sabit, internetsiz)
    return 1.2 if symbol == "^GDAXI" else 1.0


@pytest.fixture
def pt(tmp_path):
    return PaperTrader(db_path=tmp_path / "multi.db", commission=0.001, slippage=0.0,
                       rate_provider=lambda: RATE, price_factor=_factor)


def test_users_start_with_dual_wallet(pt):
    ali = pt.create_user("ali")
    assert (ali["tl_balance"], ali["usd_balance"]) == (100_000.0, 10_000.0)
    assert set(pt.list_users()["username"]) == {"default", "ali"}
    with pytest.raises(ValueError):
        pt.create_user("ali")
    with pytest.raises(ValueError):
        pt.create_user("kötü ad; DROP")
    assert pt.ensure_user("veli")["usd_balance"] == 10_000.0


def test_convert_currency_with_spread_and_log(pt):
    pt.create_user("ali")
    r = pt.convert_currency("ali", "TL", "USD", 4_000)
    assert np.isclose(r.amount_to, 4_000 / (RATE * (1 + FX_SPREAD)))
    assert np.isclose(r.applied_rate, RATE * 1.002) and r.fee_try > 0
    assert np.isclose(pt.balance("TRY", "ali"), 96_000)
    assert np.isclose(pt.balance("USD", "ali"), 10_000 + r.amount_to)

    back = pt.convert_currency("ali", "USD", "TRY", 100, rate=41.0)
    assert np.isclose(back.amount_to, 100 * 41.0 * (1 - FX_SPREAD)) and np.isclose(back.fee_try, 100 * 41 * 0.002)
    fx = pt.fx_history("ali")
    assert list(fx["from_currency"]) == ["TRY", "USD"] and len(pt.fx_history()) == 0   # kullanıcıya özel

    with pytest.raises(ValueError, match="Yetersiz"):
        pt.convert_currency("ali", "USD", "TRY", 1e9)
    with pytest.raises(ValueError):
        pt.convert_currency("ali", "USD", "USD", 10)
    with pytest.raises(ValueError):
        pt.convert_currency("ali", "TRY", "USD", -5)
    with pytest.raises(ValueError):
        pt.convert_currency("ali", "EUR", "USD", 5)
    with pytest.raises(KeyError):
        pt.convert_currency("yok", "TRY", "USD", 5)


def test_round_trip_conversion_costs_two_spreads(pt):
    usd = pt.convert_currency("default", "TRY", "USD", 10_000).amount_to
    tl = pt.convert_currency("default", "USD", "TRY", usd).amount_to
    assert np.isclose(tl, 10_000 * (1 - FX_SPREAD) / (1 + FX_SPREAD))


def test_currency_aware_trading(pt):
    t1 = pt.buy("THYAO.IS", 100.0, quantity=10)
    assert t1.currency == "TRY" and np.isclose(pt.cash, 100_000 - 1000 * 1.001)
    t2 = pt.buy("NVDA", 200.0, quantity=5)
    assert t2.currency == "USD" and np.isclose(pt.usd_cash, 10_000 - 1000 * 1.001)
    assert np.isclose(pt.cash, 100_000 - 1000 * 1.001)                      # TL cüzdanı etkilenmedi

    g = pt.buy("GRAM-ALTIN", 5_500.0, amount=11_000)                        # kesirli gram
    assert g.currency == "TRY" and g.quantity == pytest.approx(1.99) and lot_step("GRAM-ALTIN") == 0.01
    btc = pt.buy("BTC-USD", 95_000.0, amount=2_000)                         # kesirli kripto
    assert btc.currency == "USD" and 0 < btc.quantity < 1
    assert pt.buy("^GDAXI", 20_000.0, quantity=1) is None                   # 24.000 USD > USD bakiyesi
    dax = pt.buy("^GDAXI", 2_000.0, quantity=1)                             # EUR → USD çarpanı (×1.2)
    assert dax.currency == "USD" and np.isclose(dax.price, 2_400.0)

    pos = pt.get_positions().set_index("ticker")
    assert pos.loc["NVDA", "currency"] == "USD" and pos.loc["THYAO.IS", "currency"] == "TRY"
    s = pt.sell("NVDA", 220.0)
    assert s.currency == "USD" and np.isclose(s.realized_pnl, 5 * 220 * 0.999 - 5 * 200 * 1.001)
    assert pt.buy("AAPL", 250.0, quantity=1_000) is None                     # yetersiz USD

    # SL/TP cüzdan fiyatıyla çalışır (DAX: EUR fiyatı × 1.2)
    assert pt.check_risk_exits("^GDAXI", 1_990.0, high=2_000.0, low=1_960.0) is None   # 2352 > SL 2328
    exit_ = pt.check_risk_exits("^GDAXI", 1_900.0, high=1_950.0, low=1_900.0)
    assert exit_.reason.startswith("Stop-Loss") and np.isclose(exit_.price, 2_400 * 0.97)


def test_portfolio_value_and_isolation_between_users(pt):
    pt.create_user("ali")
    pt.buy("NVDA", 100.0, quantity=10, username="ali")
    pt.buy("THYAO.IS", 50.0, quantity=100, username="ali")
    assert pt.get_positions().empty and len(pt.get_positions("ali")) == 2

    v = pt.portfolio_value({"NVDA": 110.0, "THYAO.IS": 55.0}, username="ali")
    tl = 100_000 - 5_000 * 1.001
    usd = 10_000 - 1_000 * 1.001
    assert np.isclose(v["total_equity"], tl + 5_500 + (usd + 1_100) * RATE)
    assert np.isclose(v["total_equity_usd"], v["total_equity"] / RATE)
    assert np.isclose(v["initial_equity"], 100_000 + 10_000 * RATE) and v["open_positions"] == 2
    assert np.isclose(pt.portfolio_value()["total_return_pct"], 0.0)


def test_leaderboard_ranks_by_net_worth(pt):
    for u in ("ali", "ayse"):
        pt.create_user(u)
    pt.buy("NVDA", 100.0, quantity=20, username="ali")         # ali NVDA kazanıyor
    pt.buy("THYAO.IS", 100.0, quantity=200, username="ayse")   # ayşe THYAO kaybediyor
    board = pt.get_leaderboard(prices={"NVDA": 150.0, "THYAO.IS": 80.0})
    assert list(board["username"]) == ["ali", "default", "ayse"] and list(board["rank"]) == [1, 2, 3]
    assert board["net_worth_tl"].is_monotonic_decreasing and board.attrs["usdtry"] == RATE
    assert board.set_index("username").at["ali", "trade_count"] == 1

    # Fiyat verilmezse sağlayıcıdan alınır; hata olursa maliyetten değerlenir
    board2 = pt.get_leaderboard(price_provider=lambda t: (_ for _ in ()).throw(ConnectionError()))
    assert len(board2) == 3


def test_cycle_respects_username_and_wallet(pt, ohlcv, model_outputs):
    anomaly, forecast, mc = model_outputs
    fc = dataclasses.replace(forecast, forecast=forecast.forecast.copy())
    fc.forecast.iloc[0, fc.forecast.columns.get_loc("Hybrid")] = fc.last_close * np.exp(0.01)
    an = anomaly.copy()
    an.iloc[-1, an.columns.get_loc("Is_Anomaly")] = False
    pt.create_user("ali")
    d = pt.run_cycle("THYAO.IS", ohlcv, fc, mc, an, username="ali")
    assert d.action == "BUY" and d.username == "ali" and d.currency == "TRY"
    assert pt.get_position("THYAO.IS") is None and pt.get_position("THYAO.IS", "ali") is not None
    assert len(pt.decision_log(username="ali")) == 1 and pt.decision_log().empty


def test_legacy_single_user_db_is_migrated(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE account (id INTEGER PRIMARY KEY, initial_cash REAL, cash REAL, created_at TEXT, updated_at TEXT);
        INSERT INTO account VALUES (1, 100000, 55000, 'x', 'x');
        CREATE TABLE positions (ticker TEXT PRIMARY KEY, quantity INTEGER, avg_price REAL, stop_loss REAL,
                                take_profit REAL, opened_at TEXT, updated_at TEXT);
    """)
    con.commit()
    con.close()
    pt = PaperTrader(db_path=db, rate_provider=lambda: RATE)
    assert pt.cash == 100_000 and pt.usd_cash == 10_000
    tables = {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"legacy_v1_account", "legacy_v1_positions", "users", "fx_transactions"} <= tables
