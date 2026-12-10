"""GET /api/v1/backtest — üyelik duvarı, şema, periods_per_year seçimi, Türkçe hata mesajları."""
from __future__ import annotations

from backend import main
from backend.services import market_data
from backend.tests.conftest import synthetic_ohlcv
from backend.tests.test_api import client  # noqa: F401  (client: pytest fixture)


def test_backtest_valid_request_returns_schema_and_disclaimer(client):
    r = client.get("/api/v1/backtest?symbol=NVDA&period=1y")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["symbol"] == "NVDA"
    assert body["period"] == "1y"
    assert body["periods_per_year"] == 252
    assert "metrics" in body and "trades" in body and "equity_curve" in body and "open_position" in body
    assert body["disclaimer"] == main.BACKTEST_DISCLAIMER
    assert "geçmiş performans" in body["disclaimer"].lower()
    assert "yatırım tavsiyesi" in body["disclaimer"].lower()


def test_backtest_crypto_symbol_uses_365_periods_per_year(client):
    stock = client.get("/api/v1/backtest?symbol=NVDA&period=1y").json()
    crypto_yahoo = client.get("/api/v1/backtest?symbol=BTC-USD&period=1y").json()
    crypto_binance = client.get("/api/v1/backtest?symbol=BTCUSDT&period=1y").json()
    assert stock["periods_per_year"] == 252
    assert crypto_yahoo["periods_per_year"] == 365
    assert crypto_binance["periods_per_year"] == 365


def test_backtest_unknown_symbol_returns_turkish_404(client, monkeypatch):
    def empty(symbol: str, period: str, interval: str):
        return synthetic_ohlcv(symbol, period, interval).iloc[0:0]

    monkeypatch.setattr(market_data, "_download", empty)
    r = client.get("/api/v1/backtest?symbol=YOKBOYLE&period=1y")
    assert r.status_code == 404
    assert "bulunamadı" in r.json()["detail"]


def test_backtest_insufficient_data_returns_turkish_400(client, monkeypatch):
    def short(symbol: str, period: str, interval: str):
        return synthetic_ohlcv(symbol, period, interval).iloc[:10]

    monkeypatch.setattr(market_data, "_download", short)
    r = client.get("/api/v1/backtest?symbol=NVDA&period=1y")
    assert r.status_code == 400
    assert "yeterli veri" in r.json()["detail"]


def test_backtest_invalid_commission_pct_returns_turkish_422(client):
    r = client.get("/api/v1/backtest?symbol=NVDA&period=1y&commission_pct=0.5")
    assert r.status_code == 422
    assert r.json()["detail"] == "İstek doğrulanamadı."
    assert any("en fazla" in e["message"] for e in r.json()["errors"])


def test_backtest_invalid_period_returns_turkish_422(client):
    r = client.get("/api/v1/backtest?symbol=NVDA&period=3y")
    assert r.status_code == 422
    assert r.json()["detail"] == "İstek doğrulanamadı."
