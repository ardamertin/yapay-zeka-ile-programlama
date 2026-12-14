"""VaR doğruluk betiği — ağsız (sentetik seriler, sahte veri kaynağı)."""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from backend.services import ai_engine
from scripts import var_dogruluk as vd


def make_df(n: int, crypto: bool = False, seed: int = 1, vol: float = 0.015) -> pd.DataFrame:
    idx = pd.date_range(end="2026-12-10", periods=n, freq="D" if crypto else "B")
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    return pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * 0.999, "Close": close,
                         "Volume": np.full(n, 1e6)}, index=idx)


# --------------------------------------------------------------------------- VaR hesapları
def test_model_var_urundeki_yuzde95_ile_ayni_ve_yuzde99_daha_buyuk():
    df = make_df(500)
    out, diff = vd.model_var(df, horizon=30, simulations=1000)
    res = ai_engine.forecast(df, horizon=30, simulations=1000, seed=42)
    assert out[95] == res["risk"]["var_95_pct"] / 100
    assert diff < vd.REPRO_TOLERANCE
    assert out[99] > out[95] > 0


def test_model_degisirse_yeniden_uretim_durur(monkeypatch):
    real = ai_engine.forecast

    def changed(*a, **kw):
        res = real(*a, **kw)
        res["risk"]["var_95_pct"] += 1.0  # model dağılımı değişmiş gibi
        return res

    monkeypatch.setattr(ai_engine, "forecast", changed)
    with pytest.raises(RuntimeError, match="yeniden üretilemedi"):
        vd.model_var(make_df(300), horizon=30, simulations=500)


def test_tarihsel_var_son_250_gunun_ufuk_getirilerinden():
    close = np.concatenate([np.full(100, 50.0), 100 * np.exp(np.linspace(0, 0.1, 300))])
    hs = vd.historical_var(close, 10)
    rets = close[-250:] / close[-260:-10] - 1
    assert hs[95] == max(0.0, -float(np.percentile(rets, 5)))
    assert vd.historical_var(close[:200], 10) is None


def test_ewma_normal_karekok_zaman():
    r = np.full(200, 0.01)
    close = 100 * np.exp(np.concatenate([[0], np.cumsum(r)]))
    ew = vd.ewma_var(close, 25)
    sd = 0.01 * math.sqrt(25)  # sabit |r| → σ = 0,01
    assert ew[99] == pytest.approx(1 - math.exp(-2.3263478740 * sd), rel=1e-6)
    assert ew[95] == pytest.approx(1 - math.exp(-1.6448536270 * sd), rel=1e-6)


# --------------------------------------------------------------------------- testler
def test_kupiec_bilinen_degerler():
    lr, p = vd.kupiec_pof(5, 100, 0.05)
    assert lr == pytest.approx(0.0, abs=1e-12) and p == pytest.approx(1.0)
    lr, p = vd.kupiec_pof(15, 100, 0.05)
    expected_lr = -2 * (85 * math.log(0.95) + 15 * math.log(0.05) - 85 * math.log(0.85) - 15 * math.log(0.15))
    assert lr == pytest.approx(expected_lr)
    assert p == pytest.approx(math.erfc(math.sqrt(expected_lr / 2)))
    assert p < 0.05
    assert vd.kupiec_pof(0, 0, 0.05) is None
    assert vd.kupiec_pof(0, 200, 0.01)[1] < 0.05  # hiç ihlal yoksa da fazla temkinli


def test_christoffersen_kumelenmeyi_yakalar_ve_varliklar_arasi_gecis_saymaz():
    clustered = [np.array([0] * 40 + [1] * 6 + [0] * 40)]
    assert vd.christoffersen_ind(clustered)[1] < 0.05
    spread = [np.array(([0] * 9 + [1]) * 9)]
    assert vd.christoffersen_ind(spread)[1] > 0.05
    # İki ayrı varlık: birinin sonu ile ötekinin başı geçiş sayılmaz
    a, b = np.array([0, 0, 1]), np.array([1, 0, 0])
    lr_sep = vd.christoffersen_ind([a, b])[0]
    lr_joined = vd.christoffersen_ind([np.concatenate([a, b])])[0]
    assert lr_sep != lr_joined
    assert vd.christoffersen_ind([np.array([1])]) is None


def test_karar_metinleri():
    assert vd.coverage_verdict(5.2, 5.0, 0.8) == "Hedefe uygun"
    assert vd.coverage_verdict(9.0, 5.0, 0.001) == "Riski olduğundan az gösteriyor"
    assert vd.coverage_verdict(1.0, 5.0, 0.001) == "Riski olduğundan fazla gösteriyor"
    assert vd.coverage_verdict(None, 5.0, None) == "Veri yetersiz"


# --------------------------------------------------------------------------- walk-forward
def test_walk_forward_gelecek_veri_kullanmaz_ve_pencereler_cakismaz(monkeypatch):
    df = make_df(800)
    seen = []

    def fake_model_var(window, horizon, simulations, seed=42):
        seen.append(window.index[-1])
        return {95: 0.05, 99: 0.08}, 0.0

    monkeypatch.setattr(vd, "model_var", fake_model_var)
    rec = vd.walk_forward(df, 500, horizon=20, simulations=10)
    assert list(rec["date"]) == seen  # model yalnızca o güne kadarki veriyi gördü
    gaps = np.diff([df.index.get_loc(d) for d in rec["date"]])
    assert set(gaps) == {20}  # çakışmayan pencereler
    assert all(df.index.get_loc(e) - df.index.get_loc(d) == 20 for d, e in zip(rec["date"], rec["end"]))
    t = df.index.get_loc(rec["date"].iloc[0])
    assert rec["ret"].iloc[0] == pytest.approx(df["Close"].iloc[t + 20] / df["Close"].iloc[t] - 1)
    assert df.index.get_loc(rec["end"].iloc[-1]) <= len(df) - 1


def test_ihlal_tanimi_ret_eksi_var_altinda():
    rec = pd.DataFrame({"ret": [-0.06, -0.04, -0.05, 0.02], "model_95": [0.05, 0.05, 0.05, np.nan]})
    assert list(vd.violations(rec, "model", 95)) == [1, 0, 0]


def test_collect_ve_ozet_uctan_uca_sahte_veriyle(monkeypatch):
    monkeypatch.setattr(vd, "ASSET_GROUPS", {"ABD": ["A"], "ABD-ek": ["B"], "BIST": ["C.IS"], "Kripto": ["X-USD", "BOS"]})
    data = {"A": make_df(1300, seed=1), "B": make_df(1300, seed=2), "C.IS": make_df(1300, seed=3, vol=0.03),
            "X-USD": make_df(1800, crypto=True, seed=4, vol=0.04)}

    def fetch(sym):
        if sym == "BOS":
            raise RuntimeError("ağ yok")
        return data[sym]

    per_asset, groups, skipped, unfinished = vd.collect(fetch, horizon=30, simulations=200)
    assert set(per_asset) == {"A", "B", "C.IS", "X-USD"} and unfinished == []
    assert groups["B"] == "ABD" and skipped[0][0] == "BOS"
    s = vd.summary_json(per_asset, groups, skipped, "2026-12-14", 30, 200)
    assert list(s["by_group"]) == ["ABD", "BIST", "Kripto"]
    assert s["by_group"]["ABD"]["assets"] == 2
    lvl = s["overall"]["95"]["model"]
    assert set(lvl) >= {"observations", "violations", "expected_violation_pct", "observed_violation_pct", "kupiec_p",
                        "christoffersen_p", "verdict"}
    assert lvl["observations"] == sum(len(d) for d in per_asset.values())
    assert s["overall"]["99"]["model"]["expected_violation_pct"] == 1.0
    assert s["reproduction_max_diff_pct"] < vd.REPRO_TOLERANCE * 100
    text = json.dumps(s, ensure_ascii=False)
    assert len(text.encode()) < 30 * 1024
    md = vd.render_markdown(s)
    assert "Kupiec" in md and "Çakışmayan pencereler" in md and "yatırım tavsiyesi değildir" in md


def test_sure_butcesi_asilirsa_kismi_sonuc(monkeypatch):
    monkeypatch.setattr(vd, "ASSET_GROUPS", {"ABD": ["A", "B"], "ABD-ek": [], "BIST": [], "Kripto": []})
    ticks = iter(range(0, 10_000, 100))
    per_asset, _, _, unfinished = vd.collect(lambda s: make_df(1300), horizon=30, simulations=50, time_budget_s=150,
                                             clock=lambda: next(ticks))
    assert unfinished and unfinished[-1] == "B"
