import numpy as np
import pandas as pd
import pytest

from backend.services import ai_engine, market_data
from backend.services.ai_engine import AIEngineError


@pytest.fixture
def thyao():
    return market_data.get_history("THYAO.IS", "2y", "1d")


def test_turkish_number_format():
    assert ai_engine.tr_number(1234567.891) == "1.234.567,89"
    assert ai_engine.tr_pct(4.25) == "%4,25"
    assert ai_engine.tr_pct(-3.1) == "\u2212%3,10" and ai_engine.tr_pct(-0.001) == "%0,00"
    assert ai_engine.tr_pct(1.2, signed=True) == "+%1,20"


def test_forecast_monte_carlo_and_var(thyao):
    res = ai_engine.forecast(thyao, horizon=30, investment=100_000, seed=1)
    assert res["simulations"] == 1000
    assert len(res["risk_cone"]) == 30 and len(res["trend_line"]) == 30
    for p in res["risk_cone"]:
        assert p["p5"] <= p["p25"] <= p["p50"] <= p["p75"] <= p["p95"]
    assert pd.Timestamp(res["risk_cone"][0]["time"]).day_of_week < 5  # borsa takvimi
    risk = res["risk"]
    assert 0 < risk["var_95_pct"] <= risk["cvar_95_pct"]
    assert risk["var_95_amount"] == pytest.approx(100_000 * risk["var_95_pct"] / 100, rel=1e-3)
    assert res["trend_label"] in {"Yükseliş", "Düşüş", "Yatay"}
    assert "VaR" in res["summary"] and res["disclaimer"]
    assert ai_engine.forecast(thyao, seed=1)["expected_price"] == ai_engine.forecast(thyao, seed=1)["expected_price"]


def test_forecast_crypto_uses_calendar_days():
    btc = market_data.get_history("BTC-USD", "1y", "1d")
    times = [pd.Timestamp(p["time"]) for p in ai_engine.forecast(btc, horizon=10, seed=0)["risk_cone"]]
    assert all((b - a).days == 1 for a, b in zip(times, times[1:]))


def test_forecast_requires_enough_data(thyao):
    with pytest.raises(AIEngineError, match="en az 60"):
        ai_engine.forecast(thyao.tail(20))


def test_anomalies_detect_injected_spike(thyao):
    res = ai_engine.detect_anomalies(thyao)
    assert res["anomaly_count"] == len(res["markers"]) > 0
    spike_day = thyao.index[len(thyao) // 2].strftime("%Y-%m-%d")
    spike = next(a for a in res["anomalies"] if a["time"] == spike_day)
    joined = " ".join(spike["reasons"])
    assert "Sert fiyat yükselişi" in joined and "Hacim patlaması" in joined
    marker = next(m for m in res["markers"] if m["time"] == spike_day)
    assert marker["position"] == "aboveBar" and marker["text"].startswith("Anomali")


def test_anomalies_without_volume():
    fx = market_data.get_history("USDTRY=X", "1y", "1d")
    res = ai_engine.detect_anomalies(fx)
    assert all("Hacim" not in r for a in res["anomalies"] for r in a["reasons"])


def test_xai_breakdown_sums_to_100(thyao):
    usdtry = market_data.get_history("USDTRY=X", "2y", "1d")["Close"]
    res = ai_engine.explain_decision(thyao, "TRY", usdtry)
    assert res["decision"] in {"AL", "SAT", "TUT"}
    labels = [b["label"] for b in res["breakdown"]]
    assert labels == ["Trend Momentumu", "Volatilite Dengesi", "Hacim Anomalisi", "Dolar Bazlı Değerleme"]
    assert sum(b["weight_pct"] for b in res["breakdown"]) == 100
    assert "dolar bazlı" in res["breakdown"][3]["explanation"]
    assert 0 <= res["confidence_pct"] <= 100


def test_xai_decisions_follow_trend():
    idx = pd.bdate_range(end="2026-11-27", periods=200)
    rng = np.random.default_rng(3)
    up = 100 * np.exp(np.cumsum(rng.normal(0.004, 0.01, 200)))
    down = 100 * np.exp(np.cumsum(rng.normal(-0.004, 0.01, 200)))
    make = lambda c: pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
    assert ai_engine.explain_decision(make(down))["composite_score"] < ai_engine.explain_decision(make(up))["composite_score"]


def _prices():
    return pd.DataFrame({s: market_data.get_history(s, "1y", "1d")["Close"] for s in ["THYAO.IS", "GARAN.IS", "ASELS.IS", "BIMAS.IS"]}).dropna()


@pytest.mark.parametrize("profile", ["dusuk", "orta", "yuksek"])
def test_markowitz_constraints(profile):
    res = ai_engine.optimize_portfolio(_prices(), 100_000, profile)
    weights = [a["weight_pct"] for a in res["allocations"]]
    assert sum(weights) == pytest.approx(100, abs=0.05)
    assert max(weights) <= ai_engine.RISK_PROFILES[profile]["max_weight"] * 100 + 0.01
    assert sum(a["amount"] for a in res["allocations"]) == pytest.approx(100_000, abs=1)
    assert len(res["correlation_matrix"]["matrix"]) == 4
    assert res["risk_profile_label"] in {"Düşük", "Orta", "Yüksek"}


def test_markowitz_low_risk_has_lower_volatility():
    prices = _prices()
    low = ai_engine.optimize_portfolio(prices, 50_000, "dusuk")["metrics"]["annual_volatility_pct"]
    high = ai_engine.optimize_portfolio(prices, 50_000, "yuksek")["metrics"]["annual_volatility_pct"]
    assert low <= high + 1e-6


def test_markowitz_validation():
    prices = _prices()
    with pytest.raises(AIEngineError, match="en az 2"):
        ai_engine.optimize_portfolio(prices[["THYAO.IS"]], 1000)
    with pytest.raises(AIEngineError, match="Bütçe"):
        ai_engine.optimize_portfolio(prices, 0)
    with pytest.raises(AIEngineError, match="risk profili"):
        ai_engine.optimize_portfolio(prices, 1000, "asiri")


@pytest.mark.parametrize("value, expected", [
    (73.4, "%73,4'ünde"), (40.0, "%40,0'ında"), (55.5, "%55,5'inde"), (61.2, "%61,2'sinde"), (100.0, "%100,0'ında"),
    (36.9, "%36,9'unda"), (50.6, "%50,6'sında"), (12.3, "%12,3'ünde"),
])
def test_tr_pct_locative_follows_spoken_number(value, expected):
    assert ai_engine.tr_pct_locative(value, 1) == expected


@pytest.mark.parametrize("value, expected", [
    (73, "%73'ünde"), (40, "%40'ında"), (100, "%100'ünde"), (9, "%9'unda"), (60, "%60'ında"), (2, "%2'sinde"),
])
def test_tr_pct_locative_integers(value, expected):
    assert ai_engine.tr_pct_locative(value, 0) == expected


def test_forecast_summary_speaks_of_simulated_scenarios_not_probability(thyao):
    res = ai_engine.forecast(thyao, horizon=30, seed=1)
    share = ai_engine.tr_pct_locative(res["probability_up_pct"], 1)
    assert f"simüle edilen senaryoların {share} yükseliş var" in res["summary"]
    assert "olasılığı" not in res["summary"] and "beklenen eğilim" not in res["summary"]


def test_explain_summary_uses_signal_strength_not_confidence(thyao):
    res = ai_engine.explain_decision(thyao, "TRY")
    strength = int(res["confidence_pct"] + 0.5)
    assert res["summary"].startswith(f"Model {res['decision']} sinyali verdi; sinyal gücü {strength}/100 (olasılık değildir).")
    assert "güvenle" not in res["summary"] and "kararı üretti" not in res["summary"]
