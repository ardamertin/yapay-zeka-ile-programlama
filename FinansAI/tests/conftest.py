"""Ortak test fikstürleri (sentetik veri → internet gerektirmez, tekrarlanabilir)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.data_loader import add_indicators, generate_synthetic_data  # noqa: E402


@pytest.fixture(scope="session")
def ohlcv():
    return generate_synthetic_data("THYAO.IS", n_days=504, seed=7, end="2026-11-27")


@pytest.fixture(scope="session")
def indicators(ohlcv):
    return add_indicators(ohlcv)


@pytest.fixture(scope="session")
def model_outputs(ohlcv):
    from core.anomaly_detector import AnomalyDetector
    from core.hybrid_predictor import HybridPredictor
    from core.monte_carlo import MonteCarloSimulator

    anomaly = AnomalyDetector(random_state=0).fit_predict(ohlcv)
    forecast = HybridPredictor(horizon=10, use_lstm=False, random_state=0).fit_predict(ohlcv)
    mc = MonteCarloSimulator(horizon=10, random_state=0).simulate_from_forecast(ohlcv["Close"], forecast)
    return anomaly, forecast, mc
