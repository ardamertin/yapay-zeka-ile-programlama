"""core.global_screener: fırsat skorlama ve çoklu varlık taraması (sentetik veri)."""
import numpy as np
import pytest

from core.global_screener import RESULT_COLUMNS, GlobalScreener, opportunity_score


def test_opportunity_score_properties():
    base, *_ = opportunity_score(2.0, 5.0, 0.1, 0, 55.0)
    assert 0 < base <= 100
    assert opportunity_score(-1.0, 5.0, 0.1)[0] == 0.0                       # negatif beklenti → 0
    assert opportunity_score(2.0, 5.0, 0.8)[0] < base                        # yüksek anomali riski cezası
    assert opportunity_score(2.0, 5.0, 0.1, recent_anomalies=5)[0] < base     # yakın geçmiş anomali cezası
    assert opportunity_score(2.0, 10.0, 0.1, 0, 55.0)[0] < base              # aynı getiri, daha yüksek volatilite
    assert opportunity_score(2.0, 5.0, 0.1, 0, 40.0)[0] < base               # zayıf yön doğruluğu
    assert np.isfinite(opportunity_score(1.0, 0.0, float("nan"), 0, float("nan"))[0])


@pytest.fixture(scope="module")
def scan_result():
    symbols = ["THYAO.IS", "ASELS.IS", "NVDA", "AAPL", "^GDAXI", "USDTRY=X", "GRAM-ALTIN", "BTC-USD"]
    progress = []
    sc = GlobalScreener(force_synthetic=True, use_lstm=False, n_simulations=200, random_state=0)
    res = sc.scan(symbols=symbols, progress=lambda i, n, s: progress.append((i, n, s)))
    return res, progress, symbols


def test_scan_returns_top5_scored_opportunities(scan_result):
    res, progress, symbols = scan_result
    assert list(res.table.columns) == RESULT_COLUMNS and not res.errors
    assert set(res.table["Symbol"]) == set(symbols)
    assert progress[0] == (0, len(symbols), symbols[0]) and progress[-1][0] == len(symbols)

    top = res.top
    assert len(top) <= 5 and top["Score"].is_monotonic_decreasing
    assert top["Eligible"].all() and (~top["Is_Anomaly"]).all() and (top["Expected_Return_Pct"] > 0).all()
    assert (top["VaR_Pct"] <= 35).all()
    # Uygun olmayan varlık skor almaz
    assert (res.table.loc[~res.table["Eligible"], "Score"] == 0).all()
    cur = res.table.set_index("Symbol")["Currency"]
    assert cur["NVDA"] == "USD" and cur["GRAM-ALTIN"] == "TRY" and cur["^GDAXI"] == "EUR"


def test_scan_by_category_and_error_isolation(monkeypatch):
    sc = GlobalScreener(force_synthetic=True, use_lstm=False, n_simulations=100, period="2y")
    calls = []

    def fake(asset, df=None):
        calls.append(asset.symbol)
        if asset.symbol == "ETH-USD":
            raise ValueError("veri yok")
        return {c: None for c in RESULT_COLUMNS} | {
            "Symbol": asset.symbol, "Score": 10.0 if asset.symbol == "BTC-USD" else 0.0,
            "Eligible": asset.symbol == "BTC-USD", "Expected_Return_Pct": 1.0}

    monkeypatch.setattr(sc, "analyze_asset", fake)
    res = sc.scan(categories=["Kripto"])
    assert calls == ["BTC-USD", "ETH-USD", "SOL-USD"]
    assert set(res.errors) == {"ETH-USD"} and list(res.top["Symbol"]) == ["BTC-USD"]
