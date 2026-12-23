import json

import pytest

from scripts import model_karnesi_olustur as mk

TB = {
    "kind": "toplu_backtest", "generated_at": "2026-12-14",
    "data_period": {"start": "2024-12-12", "end": "2026-12-12"},
    "strategies": {
        "ema_bollinger": {
            "faizsiz": {"overall": {"assets": 28, "median_diff_pct_points": -19.24, "ci_low": -59.6, "ci_high": 15.9,
                                    "verdict": "ayırt edilemez"}},
            "faizli": {"overall": {"assets": 28, "median_diff_pct_points": -15.98, "ci_low": -49.0, "ci_high": 23.4,
                                   "verdict": "ayırt edilemez"}},
        },
        "rsi_reversion": {
            "faizsiz": {"overall": {"assets": 28, "median_diff_pct_points": 5.0, "ci_low": 1.0, "ci_high": 9.0,
                                    "verdict": "al-tut'u geçti"}},
        },
    },
    "skipped": [{"symbol": "WBA", "reason": "veri alınamadı"}],
    "unfinished": [],
}
AI = {
    "kind": "ai_dogruluk", "generated_at": "2026-12-14", "step_days": 1,
    "data_period": {"start": "2024-12-10", "end": "2026-12-11"},
    "models": {
        "forecast": {"label": "x", "observations": 14842, "accuracy_pct": 49.9, "ci_low": 48.5, "ci_high": 51.3,
                     "verdict": "ayırt edilemez", "naive_accuracy_pct": 50.3, "edge_vs_naive_verdict": "ayırt edilemez"},
        "explain": {"label": "y", "observations": 5126, "accuracy_pct": 51.3, "ci_low": 48.6, "ci_high": 53.9,
                    "verdict": "ayırt edilemez", "naive_accuracy_pct": 49.5, "edge_vs_naive_verdict": "ayırt edilemez"},
        "hep_yukari": {"label": "z", "observations": 14842, "accuracy_pct": 50.4, "ci_low": 48.9, "ci_high": 52.2,
                       "verdict": "ayırt edilemez"},
    },
    "skipped": [{"symbol": "WBA", "reason": "veri alınamadı"}],
    "unfinished": [],
}


def test_sema_anahtarlari_ve_degerleri_kaynaktan_birebir():
    card = mk.build_scorecard(TB, AI, "2026-12-14")
    assert list(card) == ["generated_at", "data_period", "direction_models", "strategies", "var_levels", "notes"]
    assert card["data_period"] == {"start": "2024-12-10", "end": "2026-12-12"}
    assert card["var_levels"] == []

    f = card["direction_models"][0]
    assert set(f) == {"name", "label", "observations", "accuracy_pct", "ci_low", "ci_high", "naive_accuracy_pct", "verdict"}
    assert (f["name"], f["observations"], f["accuracy_pct"], f["ci_low"], f["ci_high"], f["naive_accuracy_pct"]) == (
        "forecast", 14842, 49.9, 48.5, 51.3, 50.3)
    assert f["verdict"] == "Yazı-turadan (%50) ayırt edilemez; saf tahminden ayırt edilemez"
    assert [m["name"] for m in card["direction_models"]] == ["forecast", "explain"]  # saf tahminler model değildir

    s = {x["name"]: x for x in card["strategies"]}
    assert set(s["ema_bollinger"]) == {"name", "label", "median_diff_pct_points", "ci_low", "ci_high", "verdict"}
    assert s["ema_bollinger"]["median_diff_pct_points"] == -19.24  # faizsiz senaryo
    assert s["ema_bollinger"]["verdict"] == "Al-tut'tan ayırt edilemez"
    assert s["rsi_reversion"]["verdict"] == "Al-tut'u anlamlı biçimde geçti"


def test_notlar_istenen_sinirliliklari_ve_sayilari_kaynaktan_icerir():
    text = " ".join(mk.notes(TB, AI))
    for word in ("Örneklem küçüktür", "Çoklu karşılaştırma", "temettü", "Haber duygusu", "geleceği garanti etmez",
                 "WBA", "28 varlık", "14.842 gözlem", "4 ayrı model"):
        assert word in text, word
    partial = dict(TB, unfinished=["SON"])
    assert any("kısmidir" in n for n in mk.notes(partial, AI))


def test_main_dosyayi_yazar_ve_30_kb_altinda(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "toplu_backtest_2026-12-01.json").write_text("{}", encoding="utf-8")  # eski özet seçilmemeli
    (reports / "toplu_backtest_2026-12-14.json").write_text(json.dumps(TB, ensure_ascii=False), encoding="utf-8")
    (reports / "ai_dogruluk_2026-12-14.json").write_text(json.dumps(AI, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "data" / "model_karnesi.json"
    assert mk.main(["--reports", str(reports), "--out", str(out)]) == 0
    card = json.loads(out.read_text(encoding="utf-8"))
    assert card["strategies"][0]["name"] == "ema_bollinger"
    assert out.stat().st_size <= mk.MAX_BYTES


def test_ozet_yoksa_anlasilir_hata(tmp_path):
    try:
        mk.latest_summary(tmp_path, "ai_dogruluk")
    except FileNotFoundError as exc:
        assert "önce scripts.ai_dogruluk" in str(exc)
    else:
        raise AssertionError("hata bekleniyordu")


def _lv(obs, viol, p, verdict, exp):
    return {"observations": obs, "violations": 0, "expected_violation_pct": exp, "observed_violation_pct": viol,
            "kupiec_p": p, "christoffersen_p": 0.9, "conditional_coverage_p": 0.1, "mean_var_pct": 9.0,
            "verdict": verdict, "independence_verdict": "x"}


VAR = {
    "kind": "var_dogruluk", "generated_at": "2026-12-14", "data_period": {"start": "2024-12-12", "end": "2026-12-05"},
    "horizon_days": 30, "step_days": 30, "non_overlapping": True, "simulations": 1000, "seed": 42,
    "overall": {
        "99": {"model": _lv(480, 4.38, 0.0, "Riski olduğundan az gösteriyor", 1.0),
               "tarihsel": _lv(480, 6.04, 0.0, "Riski olduğundan az gösteriyor", 1.0),
               "ewma": _lv(480, 4.58, 0.0, "Riski olduğundan az gösteriyor", 1.0)},
        "95": {"model": _lv(480, 10.83, 0.0, "Riski olduğundan az gösteriyor", 5.0),
               "tarihsel": _lv(480, 8.54, 0.0012, "Riski olduğundan az gösteriyor", 5.0),
               "ewma": _lv(480, 7.29, 0.0305, "Riski olduğundan az gösteriyor", 5.0)},
    },
    "by_group": {"BIST": {"assets": 5, "levels": {"95": {"model": _lv(80, 5.0, 1.0, "Hedefe uygun", 5.0)}}}},
    "skipped": [{"symbol": "WBA", "reason": "veri yok"}], "unfinished": [],
}


def test_var_levels_ozetten_birebir_ve_notlar_guncellenir():
    card = mk.build_scorecard(TB, AI, "2026-12-14", VAR)
    assert [v["confidence_pct"] for v in card["var_levels"]] == [95, 99]
    assert card["var_levels"][0] == {
        "confidence_pct": 95, "expected_violation_pct": 5.0, "observed_violation_pct": 10.83, "observations": 480,
        "kupiec_p": 0.0, "baseline_historical_violation_pct": 8.54, "baseline_ewma_violation_pct": 7.29,
        "verdict": "Riski olduğundan az gösteriyor"}
    text = " ".join(card["notes"])
    assert "henüz ölçülmedi" not in text
    for word in ("çakışmaz", "havuzlandı", "olduğundan küçük", "480 gözlem", "%99 VaR ürün ekranında gösterilmez",
                 "2 güven düzeyinde 3 yöntemle", "BIST %5,0 (80 gözlem)"):
        assert word in text, word
    assert card["data_period"]["end"] == "2026-12-12"


def test_var_ozeti_yoksa_liste_bos_ve_not_kalir():
    card = mk.build_scorecard(TB, AI, "2026-12-14")
    assert card["var_levels"] == []
    assert any("henüz ölçülmedi" in n for n in card["notes"])


def test_beklenmeyen_var_karari_reddedilir():
    bad = json.loads(json.dumps(VAR))
    bad["overall"]["95"]["model"]["verdict"] = "Güvenilir"
    with pytest.raises(ValueError):
        mk.build_scorecard(TB, AI, "2026-12-14", bad)


def test_main_var_ozetini_okur(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    for name, data in (("toplu_backtest", TB), ("ai_dogruluk", AI), ("var_dogruluk", VAR)):
        (reports / f"{name}_2026-12-14.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "model_karnesi.json"
    assert mk.main(["--reports", str(reports), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["var_levels"]) == 2
