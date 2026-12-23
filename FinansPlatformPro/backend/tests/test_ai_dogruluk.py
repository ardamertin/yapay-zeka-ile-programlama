"""AI doğruluk karnesi betiği — ağsız (sahte veri kaynağı, sentetik seriler)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts import ai_dogruluk as ad


def make_df(n: int, crypto: bool = False, seed: int = 1, end: str = "2026-12-10") -> pd.DataFrame:
    idx = pd.date_range(end=end, periods=n, freq="D" if crypto else "B")
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.015, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close) * 1.001, "Low": np.minimum(open_, close) * 0.999,
                         "Close": close, "Volume": np.full(n, 1e6)}, index=idx)


def records(drift, decision, ret1, prev=None, ret5=None) -> pd.DataFrame:
    n = len(ret1)
    return pd.DataFrame({
        "date": pd.bdate_range("2026-01-01", periods=n),
        "drift": drift, "decision": decision, "composite": np.zeros(n),
        "prev_ret": prev if prev is not None else np.full(n, 0.01),
        "ret1": ret1, "ret5": ret5 if ret5 is not None else ret1,
    })


# --------------------------------------------------------------------------- walk-forward
def test_walk_forward_modele_gelecek_veri_vermez(monkeypatch):
    df = make_df(900)
    seen = []

    def fake_forecast(window, **kw):
        seen.append(("f", window.index[-1], window.index[0]))
        return {"daily_drift": 0.001}

    def fake_explain(window, currency, fx, sentiment):
        assert sentiment is None  # haber duygusu ölçülmez
        seen.append(("e", window.index[-1], window.index[0]))
        return {"decision": "AL", "composite_score": 0.3}

    monkeypatch.setattr(ad.ai_engine, "forecast", fake_forecast)
    monkeypatch.setattr(ad.ai_engine, "explain_decision", fake_explain)
    start = 700
    rec = ad.walk_forward(df, start, step=10)
    assert list(rec["date"]) == list(df.index[start:len(df) - 1:10])
    for kind, last, first in seen:
        assert last in set(rec["date"])  # pencerenin son satırı değerlendirme günüdür
        years = ad.FORECAST_WINDOW_YEARS if kind == "f" else ad.EXPLAIN_WINDOW_YEARS
        assert first > last - pd.DateOffset(years=years)


def test_walk_forward_getirileri_dogru_hesaplar(monkeypatch):
    df = make_df(400)
    monkeypatch.setattr(ad.ai_engine, "forecast", lambda w, **kw: {"daily_drift": 0.0})
    monkeypatch.setattr(ad.ai_engine, "explain_decision", lambda w, c, fx, s: {"decision": "TUT", "composite_score": 0.0})
    rec = ad.walk_forward(df, 390)
    close = df["Close"].to_numpy()
    assert rec["ret1"].iloc[0] == pytest.approx(close[391] / close[390] - 1)
    assert rec["ret5"].iloc[0] == pytest.approx(close[395] / close[390] - 1)
    assert rec["prev_ret"].iloc[0] == pytest.approx(close[390] / close[389] - 1)
    assert np.isnan(rec["ret5"].iloc[-1])
    assert len(rec) == 399 - 390  # son gün (ertesi getirisi yok) değerlendirilmez


def test_walk_forward_usdtry_serisini_bugunle_sinirlar(monkeypatch):
    df = make_df(700)
    usdtry = pd.Series(np.linspace(30, 40, 700), index=df.index)
    captured = []
    monkeypatch.setattr(ad.ai_engine, "forecast", lambda w, **kw: {"daily_drift": 0.0})

    def fake_explain(window, currency, fx, sentiment):
        captured.append((window.index[-1], fx.index[-1], currency))
        return {"decision": "TUT", "composite_score": 0.0}

    monkeypatch.setattr(ad.ai_engine, "explain_decision", fake_explain)
    ad.walk_forward(df, 650, usdtry=usdtry, currency="TRY", step=7)
    assert captured and all(fx_last <= now and cur == "TRY" for now, fx_last, cur in captured)


def test_walk_forward_gercek_modelle_calisir():
    df = make_df(700, seed=3)
    rec = ad.walk_forward(df, 660, step=10)
    assert len(rec) == 4
    assert rec["decision"].isin(["AL", "SAT", "TUT"]).all()
    assert rec["drift"].notna().all()


def test_walk_forward_sure_dolunca_kismi_doner(monkeypatch):
    df = make_df(400)
    monkeypatch.setattr(ad.ai_engine, "forecast", lambda w, **kw: {"daily_drift": 0.0})
    monkeypatch.setattr(ad.ai_engine, "explain_decision", lambda w, c, fx, s: {"decision": "TUT", "composite_score": 0.0})
    ticks = iter(range(100))
    rec = ad.walk_forward(df, 300, deadline=3, clock=lambda: next(ticks))
    assert len(rec) == 4


# --------------------------------------------------------------------------- isabet ve özetler
def test_hits_tahmincilere_gore():
    rec = records(drift=[0.01, -0.01, 0.01, np.nan], decision=["AL", "SAT", "TUT", "AL"],
                  ret1=[0.02, 0.01, -0.01, 0.0], prev=[0.01, -0.01, 0.02, 0.01])
    assert list(ad.hits(rec, "forecast")) == [1.0, 0.0, 0.0]  # 4. gün getirisi 0 → hariç
    assert list(ad.hits(rec, "explain")) == [1.0, 0.0]        # TUT hariç
    assert list(ad.hits(rec, "hep_yukari")) == [1.0, 1.0, 0.0]
    assert list(ad.hits(rec, "dunku_yon")) == [1.0, 0.0, 0.0]
    with pytest.raises(ValueError):
        ad.hits(rec, "bilinmeyen")


def test_paired_edge_ayni_gunlerde_karsilastirir():
    rec = records(drift=[0.01, 0.01, -0.01], decision=["AL", "TUT", "SAT"], ret1=[0.02, -0.01, -0.01],
                  prev=[-0.01, 0.01, 0.01])
    edge = ad.paired_edge(rec, "explain", "hep_yukari")
    assert list(edge) == [0.0, 1.0]  # gün1: ikisi de doğru; gün3: SAT doğru, hep yukarı yanlış


def _synthetic_assets(accuracy: float, n_assets: int = 8, n: int = 300, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    out = {}
    for a in range(n_assets):
        ret1 = rng.normal(0, 0.01, n)
        correct = rng.random(n) < accuracy
        drift = np.where(correct, np.sign(ret1), -np.sign(ret1)) * 0.001
        decision = np.where(drift > 0, "AL", "SAT")
        out[f"V{a}"] = records(drift, decision, ret1, prev=rng.normal(0, 0.01, n))
    return out


def test_accuracy_table_rastgele_tahmini_ayirt_edilemez_bulur():
    table = ad.accuracy_table(_synthetic_assets(0.5), n_boot=300)
    assert table["forecast"]["verdict"] == "ayırt edilemez"
    assert table["forecast"]["ci"][1] < 0.5 < table["forecast"]["ci"][2]


def test_accuracy_table_gercek_ustunlugu_bulur():
    table = ad.accuracy_table(_synthetic_assets(0.75), n_boot=300)
    assert table["forecast"]["verdict"] == "%50'den yüksek"
    assert table["explain"]["edge_dunku_yon_verdict"] == "daha iyi"


def test_accuracy_table_az_gozlemde_hukum_vermez():
    table = ad.accuracy_table(_synthetic_assets(0.9, n_assets=1, n=10), n_boot=50)
    assert table["forecast"]["ci"] is None and table["forecast"]["verdict"] == "veri yetersiz"


def test_decision_returns_ortalama_ve_tumu_satiri():
    assets = {
        "A": records(drift=[0] * 40, decision=["AL"] * 20 + ["SAT"] * 20, ret1=[0.01] * 20 + [-0.01] * 20),
        "B": records(drift=[0] * 40, decision=["AL"] * 20 + ["SAT"] * 20, ret1=[0.01] * 20 + [-0.01] * 20),
    }
    dec = ad.decision_returns(assets, n_boot=100)
    assert dec[("AL", "ret1")]["mean"] == pytest.approx(1.0)
    assert dec[("SAT", "ret1")]["mean"] == pytest.approx(-1.0)
    assert dec[("TÜMÜ", "ret1")]["mean"] == pytest.approx(0.0)
    assert dec[("TUT", "ret1")]["n"] == 0 and dec[("TUT", "ret1")]["verdict"] == "veri yetersiz"


def test_interpretation_anlamsiz_farki_acikca_yazar():
    assets = _synthetic_assets(0.5)
    overall = ad.accuracy_table(assets, n_boot=200)
    text = ad.interpretation(overall, {"ABD": overall}, ad.decision_returns(assets, n_boot=200))
    assert "%50 ile ayırt edilemez" in text
    assert "Haber duygusu etkeni ölçülmedi" in text


# --------------------------------------------------------------------------- toplama ve rapor
def test_collect_atlar_ve_sure_asiminda_kalinan_yeri_yazar(monkeypatch):
    monkeypatch.setattr(ad, "ASSET_GROUPS", {"ABD": ["IYI", "HATA", "KISA"], "BIST": ["TL.IS", "SON.IS"]})
    monkeypatch.setattr(ad.ai_engine, "forecast", lambda w, **kw: {"daily_drift": 0.001})
    monkeypatch.setattr(ad.ai_engine, "explain_decision", lambda w, c, fx, s: {"decision": "AL", "composite_score": 0.2})

    def fetch(symbol):
        if symbol == "HATA":
            raise TimeoutError("zaman aşımı")
        return make_df(300 if symbol == "KISA" else 900)

    usd_calls = []

    def fetch_usdtry():
        usd_calls.append(1)
        return pd.Series(35.0, index=make_df(900).index)

    clock_values = iter([0] * 160 + [10_000] * 5000)  # IYI (~105 gün) biter, TL.IS ortasında süre dolar
    per_asset, groups, skipped, unfinished = ad.collect(
        fetch, fetch_usdtry, lambda s, df: "TRY" if s.endswith(".IS") else "USD", step=5, time_budget_s=60,
        clock=lambda: next(clock_values))
    assert [s for s, _ in skipped] == ["HATA", "KISA"]
    assert set(per_asset) >= {"IYI"} and groups["IYI"] == "ABD"
    assert usd_calls == [1]  # USD/TRY yalnızca bir kez çekilir
    assert unfinished[0].startswith("TL.IS (") and unfinished[-1] == "SON.IS"
    assert 0 < len(per_asset["TL.IS"]) < 104


def test_render_markdown_bolumleri():
    assets = _synthetic_assets(0.5, n_assets=4)
    groups = {s: ("ABD" if i < 2 else "Kripto") for i, s in enumerate(assets)}
    md = ad.render_markdown(assets, groups, [("WBA", "veri alınamadı: yok")], "2026-12-13", step=5,
                            unfinished=["SOL-USD (10/500 gün)"], n_boot=100)
    for heading in ("## Yöntem", "## Yön doğruluğu", "## Kararların ertesi getirisi", "## Varlık grubuna göre",
                    "### ABD", "### Kripto", "## Atlananlar", "## Süre aşımı", "## Yorum"):
        assert heading in md
    assert "her 5 günde bir" in md and "Haber duygusu etkeni ölçülmedi" in md
    assert "yatırım tavsiyesi değildir" in md


def test_summary_json_saf_tahmin_ayni_gunlerde_ve_yuzde_olarak():
    import json

    rng = np.random.default_rng(5)
    n = 200
    ret1 = rng.normal(0, 0.01, n)
    decision = np.where(np.arange(n) % 3 == 0, "TUT", np.where(rng.random(n) > 0.5, "AL", "SAT"))
    df = records(rng.normal(0, 1, n), decision, ret1, prev=np.r_[0.001, ret1[:-1]])
    df["date"] = pd.date_range("2025-01-01", periods=n, freq="B")
    out = ad.summary_json({"X": df}, [], "2026-12-14", n_boot=200)
    json.dumps(out, ensure_ascii=False)
    m = out["models"]
    assert set(m) == set(ad.PREDICTORS)
    table = ad.accuracy_table({"X": df}, n_boot=200)
    assert m["forecast"]["accuracy_pct"] == round(table["forecast"]["accuracy"] * 100, 2)
    assert m["forecast"]["observations"] == table["forecast"]["n"]
    # Karar modeli TUT günlerini atlar; saf tahmin aynı günler üzerinden hesaplanır
    sub = df[(df["ret1"] != 0) & df["decision"].isin(["AL", "SAT"])]
    assert m["explain"]["naive_accuracy_pct"] == round(float((sub["ret1"] > 0).mean()) * 100, 2)
    assert "naive_accuracy_pct" not in m["hep_yukari"]
    assert out["data_period"] == {"start": "2025-01-01", "end": df["date"].max().date().isoformat()}
