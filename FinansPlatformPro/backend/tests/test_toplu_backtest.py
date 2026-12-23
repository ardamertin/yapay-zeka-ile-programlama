"""Toplu backtest araştırma betiği — saf özet fonksiyonları; ağa çıkmaz (sahte veri kaynağı)."""
from __future__ import annotations

import zlib

import numpy as np
import pandas as pd
import pytest

from backend.services.backtest import BacktestParams, run_backtest
from backend.services.strategies import STRATEGIES
from scripts import toplu_backtest as tb
from scripts.toplu_backtest import RunResult


def rr(diff: float, strategy: str = "s1", group: str = "ABD", window: str = "tam", scenario: str = "faizsiz", *,
       ret: float | None = None, trades: int = 5, win: float = 50.0, sdd: float = -10.0, bdd: float = -20.0,
       daily_edge: float | None = None) -> RunResult:
    strategy_return = ret if ret is not None else 10.0 + diff
    rng = np.random.default_rng(zlib.crc32(repr((diff, strategy, group, window)).encode()))
    bench = rng.normal(0, 0.01, 120)
    edge = diff / 100 / 120 if daily_edge is None else daily_edge
    return RunResult("X", group, strategy, window, scenario, strategy_return, strategy_return - diff, sdd, bdd, trades,
                     win, tuple((bench + edge).tolist()), tuple(bench.tolist()))


def make_df(n: int, crypto: bool = False, seed: int = 1, end: str = "2026-12-10") -> pd.DataFrame:
    idx = pd.date_range(end=end, periods=n, freq="D" if crypto else "B")
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close), "Low": np.minimum(open_, close),
                         "Close": close, "Volume": 1e6}, index=idx)


def test_varlik_listesi_sabit_ve_yanlilik_azaltan_grup_var():
    assert [len(v) for v in tb.ASSET_GROUPS.values()] == [10, 10, 5, 4]
    assert tb.ASSET_GROUPS["ABD-ek"] == ["INTC", "PFE", "BA", "T", "VZ", "DIS", "NKE", "PYPL", "F", "WBA"]
    assert tb.PERIODS_PER_YEAR["Kripto"] == 365
    assert set(tb.CASH_YIELD_ASSUMPTIONS) == set(tb.ASSET_GROUPS)
    assert tb.CASH_YIELD_ASSUMPTIONS["Kripto"] == 0.0


def test_max_drawdown_pct():
    assert tb.max_drawdown_pct([100, 120, 90, 130]) == pytest.approx(-25.0)
    assert tb.max_drawdown_pct([1, 2, 3]) == 0.0
    assert tb.max_drawdown_pct([]) == 0.0


def test_eval_windows_isinmali_ve_ortusmeyen_pencereler():
    df = make_df(1260)  # ~5 yıl iş günü
    w = tb.eval_windows(df)
    full_df, full_start = w["tam"]
    y1_df, y1_start = w["yil1"]
    y2_df, y2_start = w["yil2"]
    assert full_df is df and y2_df is df
    assert y1_start == full_start and full_start > 500  # 2 yıldan önceki veri ısınma
    assert len(y1_df) == y2_start  # 1. yıl 2. yılın başladığı yerde biter
    assert df.index[full_start] > df.index[-1] - pd.DateOffset(years=2)
    assert df.index[y2_start] > df.index[-1] - pd.DateOffset(years=1) >= df.index[y2_start - 1]


def test_buy_hold_gunluk_getirileri_hizali_al_tut_ile_tutarli():
    df = make_df(400)
    params = BacktestParams()
    rets = tb.buy_hold_daily_returns(df["Open"].to_numpy(), df["Close"].to_numpy(), 150, params)
    m = run_backtest(df, STRATEGIES["ema_bollinger"], params, eval_start=150)["metrics"]
    assert len(rets) == len(df) - 151
    assert (np.prod(1 + rets) - 1) * 100 == pytest.approx(m["buy_hold_aligned_return_pct"], abs=1e-3)


def test_evaluate_gunluk_getirileri_metriklerle_tutarli_ve_faizli_senaryo_farkli():
    df = make_df(800, seed=4)
    start = tb.eval_windows(df)["tam"][1]
    a = tb.evaluate("X", "BIST", "sma200_trend", "tam", "faizsiz", df, start)
    b = tb.evaluate("X", "BIST", "sma200_trend", "tam", "faizli", df, start)
    assert (np.prod(1 + np.array(a.strategy_daily)) - 1) * 100 == pytest.approx(a.strategy_return_pct, abs=0.01)
    assert len(a.strategy_daily) == len(a.buy_hold_daily)
    assert a.buy_hold_return_pct == pytest.approx(b.buy_hold_return_pct)
    if a.trade_count < 2 and a.strategy_return_pct == 0:  # hiç pozisyona girmediyse faiz tümüyle fark yaratır
        assert b.strategy_return_pct > a.strategy_return_pct
    else:
        assert b.strategy_return_pct >= a.strategy_return_pct


def test_evaluate_isinma_yetersizse_none():
    df = make_df(300)
    assert tb.evaluate("X", "ABD", "sma200_trend", "tam", "faizsiz", df, 150) is None


def test_summarize_ozet_istatistikleri():
    results = [rr(4, trades=4, win=50, ret=5), rr(-2, trades=0, win=0, ret=-3), rr(10, trades=2, win=100, ret=12)]
    st = tb.summarize(results, n_boot=200)
    assert st["n"] == 3
    assert st["median_diff"] == pytest.approx(4)
    assert st["mean_diff"] == pytest.approx(4)
    assert st["beat_pct"] == pytest.approx(200 / 3)
    assert st["mean_trades"] == pytest.approx(2)
    assert st["mean_win_rate"] == pytest.approx(75)  # işlemsiz varlık kazanma oranı ortalamasına girmez
    assert st["positive_pct"] == pytest.approx(200 / 3)
    assert st["ci"] is not None and st["ci"][1] <= st["ci"][2]


def test_summarize_bos_kume():
    assert tb.summarize([]) == {"n": 0}


def test_aggregate_senaryo_pencere_ve_grup_kirilimi():
    results = [rr(5, "a", "ABD"), rr(3, "a", "BIST"), rr(-1, "a", "ABD", "yil1"), rr(2, "a", "ABD", "yil2"),
               rr(4, "a", "ABD", scenario="faizli"), rr(1, "a", "ABD-ek"), rr(-4, "b", "Kripto")]
    agg = tb.aggregate(results, n_boot=100)
    assert agg["genel"][("a", "faizsiz")]["n"] == 3  # yalnızca tam pencere, yalnızca o senaryo
    assert agg["genel"][("a", "faizli")]["n"] == 1
    assert agg["ek_haric"][("a", "faizsiz")]["n"] == 2
    assert agg["grup"][("a", "BIST", "faizsiz")]["n"] == 1
    assert agg["grup"][("b", "ABD", "faizsiz")] == {"n": 0}
    assert agg["donem"][("a", "yil1", "faizsiz")]["median_diff"] == pytest.approx(-1)


def test_verdict_guven_araligina_dayanir():
    strong = [rr(d, daily_edge=0.003) for d in (30, 35, 40, 32, 38, 36)]
    assert tb.verdict(tb.summarize(strong, n_boot=300)) == "al-tut'u geçti"
    weak = [rr(d, daily_edge=-0.003) for d in (-30, -35, -40, -32, -38, -36)]
    assert tb.verdict(tb.summarize(weak, n_boot=300)) == "al-tut'un gerisinde"
    noise = [rr(d, daily_edge=0.0) for d in (1, -1, 2, -2, 0.5, -0.5)]
    assert tb.verdict(tb.summarize(noise, n_boot=300)) == "ayırt edilemez"
    assert tb.verdict({"n": 0}) == "veri yok"


def test_interpretation_durust_uyarilari_icerir():
    results = [rr(d, "s", "ABD", daily_edge=0.0) for d in (0.5, -0.3, 1.0, -1.0)]
    results += [rr(d, "s", "ABD", w, daily_edge=0.0) for w in ("yil1", "yil2") for d in (0.5, -0.5)]
    text = tb.interpretation(tb.aggregate(results, n_boot=200))
    assert "ayırt edilemez" in text
    assert "temettü" in text
    assert "geleceğe dair kanıt değildir" in text


def test_collect_ag_hatasi_kisa_veri_ve_sure_asimini_raporlar(monkeypatch):
    monkeypatch.setattr(tb, "ASSET_GROUPS", {"ABD": ["IYI", "HATA", "KISA"], "Kripto": ["KRIPTO", "SON"]})

    def fake_fetch(symbol):
        if symbol == "HATA":
            raise ConnectionError("ağ yok")
        if symbol == "KISA":
            return make_df(600)  # 2 yıllık değerlendirme var ama ısınma yok
        crypto = symbol in ("KRIPTO", "SON")
        return make_df(1500 if crypto else 1000, crypto=crypto)

    ticks = iter([0, 0, 0, 0, 0, 10_000])  # 5. varlıktan önce süre biter
    results, skipped, unfinished = tb.collect(fake_fetch, time_budget_s=60, clock=lambda: next(ticks))
    assert [s for s, _ in skipped] == ["HATA", "KISA"]
    assert "veri alınamadı" in skipped[0][1] and "ısınma" in skipped[1][1]
    assert unfinished == ["SON"]
    assert {r.symbol for r in results} == {"IYI", "KRIPTO"}
    assert {r.window for r in results} == {"tam", "yil1", "yil2"}
    assert {r.scenario for r in results} == {"faizsiz", "faizli"}
    assert {r.strategy for r in results} == set(tb.STRATEGIES)
    # Isınma sayesinde sma200_trend her pencerede ölçülür.
    assert {r.window for r in results if r.strategy == "sma200_trend"} == {"tam", "yil1", "yil2"}


def test_render_markdown_bolumleri_ve_varsayimlari_icerir():
    results = [rr(3, "a", "ABD"), rr(2, "a", "ABD", scenario="faizli"), rr(1, "a", "ABD", "yil1"),
               rr(-1, "a", "ABD", "yil2"), rr(0.5, "a", "ABD-ek")]
    md = tb.render_markdown(results, [("WBA", "veri alınamadı: yok")], "2026-12-13", unfinished=["SOL-USD"], n_boot=100)
    for heading in ("## Yöntem", "## Varsayımlar: nakit getirisi", "## Genel (2 yıl)", "## Varlık grubuna göre",
                    "## Yarı döneme göre", "## Atlananlar", "## Süre aşımı", "## Yorum"):
        assert heading in md
    assert "yanlılığı azaltmak için eklendi" in md
    assert "VARSAYIM" in md and "%36" in md
    assert "WBA: atlandı" in md and "SOL-USD" in md
    assert "yatırım tavsiyesi değildir" in md


def test_summary_json_makine_okunur_ve_md_ile_ayni_hesap():
    import dataclasses
    import json

    results = []
    for i, d in enumerate([-5.0, -2.0, 1.0, 3.0, -8.0]):
        for sc in ("faizsiz", "faizli"):
            r = rr(d + i * 0.01, strategy="s1", scenario=sc)
            results.append(dataclasses.replace(r, eval_start_date=f"2024-12-1{i}", eval_end_date="2026-12-10"))
    out = tb.summary_json(results, [("WBA", "veri alınamadı")], "2026-12-14", n_boot=200)
    json.dumps(out, ensure_ascii=False)  # serileştirilebilir
    assert out["generated_at"] == "2026-12-14"
    assert out["data_period"] == {"start": "2024-12-10", "end": "2026-12-10"}
    overall = out["strategies"]["s1"]["faizsiz"]["overall"]
    stats = tb.summarize([r for r in results if r.scenario == "faizsiz"], n_boot=200)
    assert overall["median_diff_pct_points"] == round(stats["median_diff"], 2)
    assert overall["assets"] == 5 and overall["verdict"] == tb.verdict(stats)
    assert overall["ci_low"] is not None and overall["ci_low"] <= overall["ci_high"]
    assert out["skipped"] == [{"symbol": "WBA", "reason": "veri alınamadı"}]
    assert set(out["strategies"]["s1"]) == {"faizsiz", "faizli"}
