import pytest

from backend.services.portfolio_db import PortfolioError, PortfolioService

PRICES = {"THYAO.IS": (300.0, "TRY"), "NVDA": (100.0, "USD"), "BTC-USD": (90000.0, "USD"), "^GDAXI": (19000.0, "EUR")}
RATE = 34.0
PW = "Yildiz7Kule"


@pytest.fixture
def prices():
    return dict(PRICES)


@pytest.fixture
def svc(prices):
    return PortfolioService("sqlite://", lambda s: prices[s], lambda: RATE)


def test_new_user_gets_initial_balances(svc):
    user = svc.create_user("Arda_1", "Arda", password=PW)
    assert user["username"] == "arda_1"
    assert user["balances"] == {"TRY": 100000.0, "USD": 10000.0}
    with pytest.raises(PortfolioError, match="zaten kullanımda"):
        svc.create_user("arda_1", password=PW)
    with pytest.raises(PortfolioError, match="3–24 karakter"):
        svc.create_user("a!", password=PW)


def test_fx_swap_both_directions(svc):
    uid = svc.create_user("fx_user", password=PW)["id"]
    r = svc.fx_swap(uid, "TRY", 3400)
    assert r["received"] == 100.0 and r["balances"] == {"TRY": 96600.0, "USD": 10100.0}
    assert "hesabınıza aktarıldı" in r["message"]
    r = svc.fx_swap(uid, "USD", 100)
    assert r["balances"] == {"TRY": 100000.0, "USD": 10000.0}
    with pytest.raises(PortfolioError, match="Yetersiz USD"):
        svc.fx_swap(uid, "USD", 1_000_000)


def test_fx_swap_applies_spread(svc, monkeypatch):
    import dataclasses
    from decimal import Decimal
    from backend.services import portfolio_db
    monkeypatch.setattr(portfolio_db, "settings", dataclasses.replace(portfolio_db.settings, fx_spread=Decimal("0.002")))
    uid = svc.create_user("spread_user", password=PW)["id"]
    assert svc.fx_swap(uid, "TRY", 3400)["received"] == 99.80
    assert svc.fx_swap(uid, "USD", 100)["received"] == 3393.20


def test_fractional_buy_sell_and_avg_cost(svc, prices):
    uid = svc.create_user("trader", password=PW)["id"]
    svc.buy(uid, "NVDA", quantity=2.5)
    prices["NVDA"] = (200.0, "USD")
    r = svc.buy(uid, "NVDA", amount=500)  # 2,5 lot
    assert r["holding"]["quantity"] == 5.0 and r["holding"]["avg_cost"] == 150.0
    assert r["balances"]["USD"] == 10000 - 250 - 500
    s = svc.sell(uid, "NVDA", quantity=1.25)
    assert s["realized_pnl"] == 62.5 and s["remaining_quantity"] == 3.75
    assert "kâr" in s["message"] and "1,25 lot" in s["message"]
    s = svc.sell(uid, "NVDA", sell_all=True)
    assert s["remaining_quantity"] == 0 and svc.get_portfolio(uid)["holdings"] == []
    kinds = [t["kind_label"] for t in svc.transactions(uid)]
    assert kinds == ["Satış", "Satış", "Alış", "Alış"]


def test_trade_errors_are_turkish(svc):
    uid = svc.create_user("err_user", password=PW)["id"]
    with pytest.raises(PortfolioError, match="Yetersiz TRY bakiyesi"):
        svc.buy(uid, "THYAO.IS", quantity=10_000)
    with pytest.raises(PortfolioError, match="bulunmuyor"):
        svc.sell(uid, "THYAO.IS", quantity=1)
    with pytest.raises(PortfolioError, match="yalnızca biri"):
        svc.buy(uid, "THYAO.IS", quantity=1, amount=100)
    with pytest.raises(PortfolioError, match="EUR"):
        svc.buy(uid, "^GDAXI", quantity=1)
    svc.buy(uid, "THYAO.IS", quantity=1)
    with pytest.raises(PortfolioError, match="Yetersiz lot"):
        svc.sell(uid, "THYAO.IS", quantity=2)
    with pytest.raises(PortfolioError, match="Kullanıcı bulunamadı"):
        svc.get_portfolio(999)


def test_portfolio_valuation(svc, prices):
    uid = svc.create_user("val", password=PW)["id"]
    svc.buy(uid, "THYAO.IS", quantity=100)
    prices["THYAO.IS"] = (330.0, "TRY")
    p = svc.get_portfolio(uid)
    h = p["holdings"][0]
    assert h["unrealized_pnl"] == 3000.0 and h["unrealized_pnl_pct"] == 10.0
    assert p["totals"]["initial_equity_try"] == 100000 + 10000 * RATE
    assert p["totals"]["equity_try"] == 70000 + 33000 + 10000 * RATE
    assert p["totals"]["return_pct"] > 0


def test_leaderboard_and_copy_portfolio(svc, prices):
    leader = svc.create_user("lider", "Lider Yatırımcı", password=PW)["id"]
    follower = svc.create_user("takipci", password=PW)["id"]
    loser = svc.create_user("kaybeden", password=PW)["id"]
    svc.buy(leader, "THYAO.IS", amount=50_000)
    svc.buy(leader, "BTC-USD", amount=5_000)
    svc.buy(loser, "NVDA", amount=5_000)
    prices["THYAO.IS"] = (360.0, "TRY")
    prices["NVDA"] = (50.0, "USD")

    board = svc.leaderboard()
    assert [r["user_id"] for r in board][0] == leader and board[0]["title"] == "Lig Lideri"
    assert board[-1]["user_id"] == loser

    r = svc.copy_portfolio(follower)  # lider otomatik seçilir
    assert r["leader"]["user_id"] == leader and "başarıyla kopyalandı" in r["message"]
    lp, fp = svc.get_portfolio(leader), svc.get_portfolio(follower)
    lw = {h["symbol"]: h["weight_pct"] for h in lp["holdings"]}
    fw = {h["symbol"]: h["weight_pct"] for h in fp["holdings"]}
    assert set(lw) == set(fw)
    for sym in lw:  # takipçi sermayesi farklı olsa da ağırlıklar yakın olmalı
        assert fw[sym] == pytest.approx(lw[sym] * fp["totals"]["cash_try"] / fp["totals"]["cash_try"], abs=6)
    assert fp["user"]["balances"]["TRY"] >= 0 and fp["user"]["balances"]["USD"] >= 0
    assert fp["totals"]["equity_try"] == pytest.approx(100000 + 10000 * RATE, rel=1e-4)

    with pytest.raises(PortfolioError, match="Kendi portföyünüzü"):
        svc.copy_portfolio(leader, leader)
    with pytest.raises(PortfolioError, match="kopyalanacak varlık"):
        svc.copy_portfolio(leader, svc.create_user("bos", password=PW)["id"])


def test_copy_with_auto_fx_when_wallet_short(svc, prices):
    leader = svc.create_user("usd_lider", password=PW)["id"]
    follower = svc.create_user("usd_takip", password=PW)["id"]
    svc.fx_swap(leader, "TRY", 100_000)
    svc.buy(leader, "NVDA", amount=12_000)
    r = svc.copy_portfolio(follower, leader)
    assert r["executed"][0]["symbol"] == "NVDA"
    tx_kinds = {t["kind"] for t in svc.transactions(follower)}
    assert {"DOVIZ_TAKASI", "ALIS"} <= tx_kinds
    assert svc.get_portfolio(follower)["user"]["balances"]["USD"] >= 0


def test_portfolio_equity_in_eur_uses_eurtry_rate(prices):
    service = PortfolioService("sqlite://", lambda s: prices[s], lambda: RATE, lambda: 40.0)
    uid = service.create_user("euro_kullanici", password=PW)["id"]
    p = service.get_portfolio(uid)
    equity_try = p["totals"]["equity_try"]
    assert equity_try == 100000.0 + 10000.0 * RATE
    assert p["eur_rate"] == 40.0
    assert p["totals"]["equity_eur"] == round(equity_try / 40.0, 2)
    assert p["totals"]["equity_eur"] != equity_try  # TL tutarı € işaretiyle gösterilmez


def test_portfolio_eur_is_none_when_rate_unavailable(prices):
    def broken():
        raise ConnectionError("ağ yok")

    for provider in (broken, lambda: 0.0, None):
        service = PortfolioService("sqlite://", lambda s: prices[s], lambda: RATE, provider)
        uid = service.create_user("kur_yok", password=PW)["id"]
        p = service.get_portfolio(uid)
        assert p["eur_rate"] is None and p["totals"]["equity_eur"] is None
        assert p["totals"]["equity_try"] == 100000.0 + 10000.0 * RATE  # USD/TL değerlemesi etkilenmez
