import json
import os

import pytest

from core.ai_analyst import GeminiAnalyst, build_context, fallback_analysis


@pytest.fixture(scope="module")
def context(indicators, model_outputs):
    anomaly, forecast, mc = model_outputs
    return build_context("THYAO.IS", indicators, anomaly, forecast, mc)


def test_context_is_json_serializable(context):
    s = json.dumps(context, ensure_ascii=False, allow_nan=False)
    for key in ("teknik", "anomali", "hibrit_tahmin", "monte_carlo"):
        assert key in context
    assert "VaR_95_pct" in context["monte_carlo"] and "EMA_9" in s


def test_fallback_without_client(context):
    a = GeminiAnalyst(api_key="placeholder")
    a.client = None
    r = a.analyze(context)
    assert r.source == "fallback" and "Görüş" in r.text
    assert a.ask("Risk nedir?", context).source == "fallback"
    assert "Yatırım tavsiyesi değildir" in fallback_analysis(context)


def test_bad_key_falls_back(context):
    r = GeminiAnalyst(api_key="invalid-key-for-test").analyze(context)
    assert r.source == "fallback" and r.error


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY yok")
def test_live_gemini(context):
    a = GeminiAnalyst()
    assert a.available, a.init_error
    r = a.analyze(context)
    assert r.source == "gemini", r.error
    assert len(r.text) > 200
    q = a.ask("Tek cümleyle: stop-loss seviyesi ne olmalı?", context)
    assert q.source == "gemini", q.error
    print("\n--- GEMINI ---\n", r.text[:600], "\n--- Q&A ---\n", q.text[:300])
