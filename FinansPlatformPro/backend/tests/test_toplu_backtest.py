"""Toplu backtest araştırma betiği — saf özet fonksiyonları; ağa çıkmaz (sahte veri kaynağı)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts import toplu_backtest as tb
from scripts.toplu_backtest import RunResult


def rr(diff: float, strategy: str = "s1", group: str = "ABD", window: str = "tam", *, ret: float | None = None,
       trades: int = 5, win: float = 50.0, sdd: float = -10.0, bdd: float = -20.0) -> RunResult:
    strategy_return = ret if ret is not None else 10.0 + diff
    return RunResult("X", group, strategy, window, strategy_return, strategy_return - diff, sdd, bdd, trades, win)


def make_df(n: int, crypto: bool = False, seed: int = 1) -> pd.DataFrame:
    idx = pd.date_range(end="2026-12-10", periods=n, freq="D" if crypto else "B")
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close), "Low": np.minimum(open_, close),
                         "Close": close, "Volume": 1e6}, index=idx)


def test_varlik_listesi_sabit_ve_beklenen_buyuklukte():
    assert [len(v) for v in tb.ASSET_GROUPS.values()] == [10, 5, 4]
    assert tb.PERIODS_PER_YEAR["Kripto"] == 365


def test_max_drawdown_pct():
    assert tb.max_drawdown_pct(pd.Series([100, 120, 90, 130])) == pytest.approx(-25.0)
    assert tb.max_drawdown_pct(pd.Series([1, 2, 3])) == 0.0
    assert tb.max_drawdown_pct(pd.Series([], dtype=float)) == 0.0


def test_split_years_son_yili_ayirir_ve_ortusmez():
    df = make_df(504)
    parts = tb.split_years(df)
    assert len(parts["yil1"]) + len(parts["yil2"]) == len(df)
    assert parts["yil1"].index.max() < parts["yil2"].index.min()
    assert parts["yil2"].index.min() > df.index[-1] - pd.DateOffset(years=1)


def test_sign_test_p():
    assert tb.sign_test_p(5, 10) == pytest.approx(1.0)
    assert tb.sign_test_p(10, 10) == pytest.approx(2 / 1024)
    assert tb.sign_test_p(0, 0) == 1.0


def test_summarize_ozet_istatistikleri():
    results = [rr(4, trades=4, win=50, ret=5), rr(-2, trades=0, win=0, ret=-3), rr(10, trades=2, win=100, ret=12)]
    st = tb.summarize(results)
    assert st["n"] == 3
    assert st["median_diff"] == pytest.approx(4)
    assert st["mean_diff"] == pytest.approx(4)
    assert st["beat_pct"] == pytest.approx(200 / 3)
    assert st["mean_trades"] == pytest.approx(2)
    assert st["mean_win_rate"] == pytest.approx(75)  # işlemsiz varlık kazanma oranı ortalamasına girmez
    assert st["positive_pct"] == pytest.approx(200 / 3)
    assert st["mean_dd_strategy"] == pytest.approx(-10) and st["mean_dd_buy_hold"] == pytest.approx(-20)


def test_summarize_bos_kume():
    assert tb.summarize([]) == {"n": 0}


def test_aggregate_pencere_ve_grup_kirilimi():
    results = [rr(5, "a", "ABD"), rr(3, "a", "BIST"), rr(-1, "a", "ABD", "yil1"), rr(2, "a", "ABD", "yil2"),
               rr(-4, "b", "Kripto")]
    agg = tb.aggregate(results)
    assert agg["genel"]["a"]["n"] == 2  # yalnızca tam pencere
    assert agg["grup"][("a", "BIST")]["n"] == 1
    assert agg["grup"][("b", "ABD")] == {"n": 0}
    assert agg["donem"][("a", "yil1")]["median_diff"] == pytest.approx(-1)
    assert agg["donem"][("b", "yil2")] == {"n": 0}


@pytest.mark.parametrize("diffs, expected", [
    ([5, 6, 7, 8, -1], "al-tut'u geçti"),
    ([-5, -6, -7, -8, 1], "al-tut'un gerisinde"),
    ([1.0, -0.5, 1.5, 0.2, -1], "ayırt edilemez"),     # küçük fark
    ([10, 10, -5, -5], "ayırt edilemez"),              # medyan +2,5 ama yalnızca %50 geçme: çelişkili
    ([-13, -20, 4, 6, -15], "al-tut'un gerisinde"),    # büyük negatif medyan, %40 geçme
])
def test_verdict(diffs, expected):
    assert tb.verdict(tb.summarize([rr(d) for d in diffs])) == expected


def test_interpretation_ayirt_edilemez_ve_kucuk_orneklem_uyarisi():
    results = [rr(d, "s", "ABD") for d in (0.5, -0.3, 1.0, -1.0)]
    results += [rr(d, "s", "ABD", w) for w in ("yil1", "yil2") for d in (0.5, -0.5)]
    text = tb.interpretation(tb.aggregate(results))
    assert "ayırt edilemez" in text
    assert "Örneklem küçüktür" in text


def test_collect_ag_hatasi_ve_eksik_veriyi_atlar(monkeypatch):
    monkeypatch.setattr(tb, "ASSET_GROUPS", {"ABD": ["IYI", "HATA", "KISA"], "Kripto": ["KRIPTO"]})

    def fake_fetch(symbol):
        if symbol == "HATA":
            raise ConnectionError("ağ yok")
        if symbol == "KISA":
            return make_df(50)
        return make_df(730 if symbol == "KRIPTO" else 504, crypto=symbol == "KRIPTO")

    results, skipped = tb.collect(fake_fetch)
    assert [s for s, _ in skipped] == ["HATA", "KISA"]
    assert "veri alınamadı" in skipped[0][1] and "eksik veri" in skipped[1][1]
    symbols = {r.symbol for r in results}
    assert symbols == {"IYI", "KRIPTO"}
    assert {r.window for r in results} == {"tam", "yil1", "yil2"}
    assert {r.strategy for r in results} == set(tb.STRATEGIES)


def test_render_markdown_bolumleri_icerir():
    results = [rr(3, "a", "ABD"), rr(1, "a", "ABD", "yil1"), rr(-1, "a", "ABD", "yil2")]
    md = tb.render_markdown(results, [("XOM", "veri alınamadı: zaman aşımı")], "2026-12-11")
    for heading in ("## Yöntem", "## Genel (2 yıl)", "## Varlık grubuna göre", "## Yarı döneme göre", "## Atlananlar", "## Yorum"):
        assert heading in md
    assert "XOM: atlandı" in md
    assert "yatırım tavsiyesi değildir" in md
