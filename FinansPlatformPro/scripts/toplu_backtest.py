"""Toplu geriye dönük test araştırması (komut satırı; ürüne uç nokta eklemez).

Kayıtlı stratejileri ÖNCEDEN SABİTLENMİŞ bir varlık listesinde, aynı kurallar ve aynı maliyetlerle çalıştırır.
Değerlendirme dönemi son 2 yıldır; öncesindeki veri yalnızca ısınma içindir (strateji görür, işlem sayılmaz).
2 yıl ayrıca 1. yıl / 2. yıl olarak ikiye bölünür; her yarı da kendinden önceki tüm veriyle ısınır.
Her ölçüm nakit getirisi olmadan ve grup bazlı nakit getirisi VARSAYIMIYLA iki kez yapılır.
Parametre ayarı ya da tekrar deneme yapılmaz (aşırı uydurma yasak).

Kullanım (proje kökünden):
    .venv/Scripts/python -m scripts.toplu_backtest [--time-budget SANİYE]
Çıktı: reports/toplu_backtest_<YYYY-AA-GG>.md ve konsol özeti.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Kullanıcı beklemediği için toplu araştırmada dış veri zaman aşımı ürünün 5 sn'sinden uzun tutulur
# (soğuk başlangıçta ilk indirmeler 5 sn'yi aşabiliyor). Ortam değişkeni verilmişse o geçerlidir.
os.environ.setdefault("EXTERNAL_TIMEOUT", "30")
os.environ.setdefault("WARMUP_ENABLED", "false")

from backend.services.backtest import BacktestParams, run_backtest  # noqa: E402
from backend.services.strategies import STRATEGIES, STRATEGY_MIN_LOOKBACK  # noqa: E402
from scripts.arastirma_istatistik import bootstrap_median_excess_ci, ci_verdict, sign_test_p  # noqa: E402

ASSET_GROUPS: dict[str, list[str]] = {
    "ABD": ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "JPM", "XOM", "KO"],
    # Yanlılığı azaltmak için eklendi: geçmişte zayıf kalmış ya da yatay gitmiş, önceden sabit yazılmış 10 ABD hissesi.
    "ABD-ek": ["INTC", "PFE", "BA", "T", "VZ", "DIS", "NKE", "PYPL", "F", "WBA"],
    "BIST": ["THYAO.IS", "GARAN.IS", "ASELS.IS", "EREGL.IS", "BIMAS.IS"],
    "Kripto": ["BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD"],
}
PERIODS_PER_YEAR = {"ABD": 252, "ABD-ek": 252, "BIST": 252, "Kripto": 365}

# Nakit getirisi VARSAYIMLARI (yıllık %, pozisyon dışındayken). Dönem boyunca sabit kabul edilir.
CASH_YIELD_ASSUMPTIONS: dict[str, float] = {"ABD": 4.0, "ABD-ek": 4.0, "BIST": 36.0, "Kripto": 0.0}
CASH_YIELD_SOURCES = (
    "ABD %4,0: kısa vadeli ABD hazine bonosu/para piyasası getirisi için yuvarlak varsayım. "
    "BIST %36,0: TCMB politika faizi; 10 Aralık 2026 PPK kararında %36'da sabit tutuldu "
    "(Forbes Türkiye, https://www.forbes.com.tr/ekonomi/merkez-bankasi-yilin-son-toplantisinda-politika-faizini-yuzde-36-da-sabit-tuttu ; "
    "İş Yatırım, https://arastirma.isyatirim.com.tr/2026/12/10/aralik-ppk-faiz-sabit-tl-cazip/). "
    "Değerlendirme döneminin önceki aylarında faiz daha yüksekti; tek sabit oran bu nedenle nakit getirisini olduğundan düşük gösterebilir. "
    "Kripto %0: varsayım."
)
SCENARIOS = {"faizsiz": "Nakit getirisi yok", "faizli": "Nakit getirisi varsayımlı"}

HISTORY_PERIOD = "5y"  # yalnızca ısınma için; değerlendirme son EVAL_YEARS yıldır
EVAL_YEARS = 2
WINDOWS = {"tam": "2 yıl (tamamı)", "yil1": "1. yıl", "yil2": "2. yıl"}
MIN_EVAL_CANDLES = 60  # bir pencerede bundan az değerlendirme mumu varsa ölçülmez
DEFAULT_TIME_BUDGET_S = 1800


@dataclass(frozen=True)
class RunResult:
    symbol: str
    group: str
    strategy: str
    window: str
    scenario: str
    strategy_return_pct: float
    buy_hold_return_pct: float
    strategy_max_dd_pct: float
    buy_hold_max_dd_pct: float
    trade_count: int
    win_rate_pct: float
    # Bootstrap için günlük getiriler (değerlendirme dönemi, maliyetler dahil); karşılaştırmaya katılmaz.
    strategy_daily: tuple[float, ...] = field(default=(), compare=False, repr=False)
    buy_hold_daily: tuple[float, ...] = field(default=(), compare=False, repr=False)
    # Değerlendirme döneminin ilk ve son günü (ISO tarih); makine okunur özet için.
    eval_start_date: str = field(default="", compare=False)
    eval_end_date: str = field(default="", compare=False)

    @property
    def diff_pct(self) -> float:
        return self.strategy_return_pct - self.buy_hold_return_pct


# --------------------------------------------------------------------------- saf yardımcılar
def max_drawdown_pct(values) -> float:
    """Değer serisinin zirveden en büyük düşüşü (yüzde, ≤ 0)."""
    values = np.asarray(values, dtype=float)
    if values.size == 0:
        return 0.0
    return float((values / np.maximum.accumulate(values) - 1).min() * 100)


def eval_windows(df: pd.DataFrame, eval_years: int = EVAL_YEARS) -> dict[str, tuple[pd.DataFrame, int]]:
    """Pencere adı → (stratejiye verilecek veri, değerlendirme başlangıç satırı).

    'tam': son `eval_years` yıl; 'yil1': bunun ilk yılı (veri yılın sonunda kesilir); 'yil2': son yıl.
    Her pencerede başlangıçtan önceki tüm satırlar ısınma verisidir.
    """
    last = df.index[-1]
    full_start = int(df.index.searchsorted(last - pd.DateOffset(years=eval_years), side="right"))
    cut = int(df.index.searchsorted(last - pd.DateOffset(years=eval_years - 1), side="right"))
    return {"tam": (df, full_start), "yil1": (df.iloc[:cut], full_start), "yil2": (df, cut)}


def buy_hold_daily_returns(opens: np.ndarray, closes: np.ndarray, start: int, params: BacktestParams) -> np.ndarray:
    """Hizalı al-tut'un günlük getirileri: `start + 1` açılışında maliyetli alım, son kapanışta maliyetli çıkış.

    Dizi `run_backtest` özkaynak eğrisinin günlük getirileriyle aynı hizadadır (uzunluk n - start - 1).
    """
    entry = start + 1
    rets = np.empty(len(closes) - entry)
    rets[0] = closes[entry] / (opens[entry] * (1 + params.slippage_pct) * (1 + params.commission_pct)) - 1
    rets[1:] = closes[entry + 1:] / closes[entry:-1] - 1
    rets[-1] = (1 + rets[-1]) * (1 - params.slippage_pct) * (1 - params.commission_pct) - 1
    return rets


def evaluate(symbol: str, group: str, strategy: str, window: str, scenario: str,
             df: pd.DataFrame, start: int) -> RunResult | None:
    """Tek varlık × strateji × pencere × senaryo; ısınma ya da değerlendirme verisi yetersizse None."""
    lookback = STRATEGY_MIN_LOOKBACK[strategy]
    if start < lookback or len(df) - start < MIN_EVAL_CANDLES:
        return None
    params = BacktestParams(
        min_lookback=lookback, periods_per_year=PERIODS_PER_YEAR[group],
        cash_yield_annual_pct=CASH_YIELD_ASSUMPTIONS[group] if scenario == "faizli" else 0.0,
    )
    result = run_backtest(df, STRATEGIES[strategy], params, eval_start=start)
    m = result["metrics"]
    values = np.array([pt["value"] for pt in result["equity_curve"]], dtype=float)
    strat_daily = values[1:] / values[:-1] - 1
    if result["open_position"] is not None:  # açık pozisyon çıkış maliyetiyle kapatılmış sayılır
        strat_daily[-1] = (1 + strat_daily[-1]) * (1 - params.slippage_pct) * (1 - params.commission_pct) - 1
    bh_daily = buy_hold_daily_returns(df["Open"].to_numpy(float), df["Close"].to_numpy(float), start, params)
    return RunResult(
        symbol=symbol, group=group, strategy=strategy, window=window, scenario=scenario,
        strategy_return_pct=float(m.get("total_return_after_exit_costs_pct", m["total_return_pct"])),
        buy_hold_return_pct=float(m["buy_hold_aligned_return_pct"]),
        strategy_max_dd_pct=float(m["max_drawdown_pct"]),
        buy_hold_max_dd_pct=max_drawdown_pct(np.concatenate([[1.0], np.cumprod(1 + bh_daily)])),
        trade_count=int(m["trade_count"]),
        win_rate_pct=float(m["win_rate_pct"]),
        strategy_daily=tuple(strat_daily.tolist()),
        buy_hold_daily=tuple(bh_daily.tolist()),
        eval_start_date=_iso(df.index[start]),
        eval_end_date=_iso(df.index[-1]),
    )


def _iso(value) -> str:
    return value.date().isoformat() if hasattr(value, "date") else str(value)


def summarize(results: list[RunResult], n_boot: int = 2000) -> dict:
    """Bir sonuç kümesinin özet istatistikleri ve bootstrap güven aralığı (saf, sabit seed)."""
    n = len(results)
    if n == 0:
        return {"n": 0}
    diffs = [r.diff_pct for r in results]
    beats = sum(d > 0 for d in diffs)
    traded = [r.win_rate_pct for r in results if r.trade_count > 0]
    ci = bootstrap_median_excess_ci([(np.array(r.strategy_daily), np.array(r.buy_hold_daily)) for r in results
                                     if r.strategy_daily], n_boot=n_boot)
    return {
        "n": n,
        "median_diff": statistics.median(diffs),
        "mean_diff": statistics.fmean(diffs),
        "ci": ci,
        "beat_pct": beats / n * 100,
        "sign_p": sign_test_p(beats, n),
        "mean_dd_strategy": statistics.fmean(r.strategy_max_dd_pct for r in results),
        "median_dd_strategy": statistics.median(r.strategy_max_dd_pct for r in results),
        "mean_dd_buy_hold": statistics.fmean(r.buy_hold_max_dd_pct for r in results),
        "median_dd_buy_hold": statistics.median(r.buy_hold_max_dd_pct for r in results),
        "mean_trades": statistics.fmean(r.trade_count for r in results),
        "mean_win_rate": statistics.fmean(traded) if traded else None,
        "positive_pct": sum(r.strategy_return_pct > 0 for r in results) / n * 100,
    }


def aggregate(results: list[RunResult], n_boot: int = 2000) -> dict[str, dict]:
    """Strateji × senaryo bazında genel, grup ve yarı dönem kırılımlı özet (saf fonksiyon).

    Anahtarlar: "genel"[(s, senaryo)], "ek_haric"[(s, senaryo)] (yanlılık karşılaştırması için ABD-ek hariç),
    "grup"[(s, grup, senaryo)], "donem"[(s, pencere, senaryo)]. "genel"/"grup" yalnızca 'tam' penceresini kullanır.
    """
    strategies = sorted({r.strategy for r in results})
    groups = [g for g in ASSET_GROUPS if any(r.group == g for r in results)] or sorted({r.group for r in results})
    scenarios = [s for s in SCENARIOS if any(r.scenario == s for r in results)]
    full = [r for r in results if r.window == "tam"]

    def pick(rs, **kw):
        return [r for r in rs if all(getattr(r, k) == v for k, v in kw.items())]

    return {
        "genel": {(s, sc): summarize(pick(full, strategy=s, scenario=sc), n_boot) for s in strategies for sc in scenarios},
        "ek_haric": {(s, sc): summarize([r for r in pick(full, strategy=s, scenario=sc) if r.group != "ABD-ek"], n_boot)
                     for s in strategies for sc in scenarios},
        "grup": {(s, g, sc): summarize(pick(full, strategy=s, group=g, scenario=sc), n_boot)
                 for s in strategies for g in groups for sc in scenarios},
        "donem": {(s, w, sc): summarize(pick(results, strategy=s, window=w, scenario=sc), n_boot)
                  for s in strategies for w in ("yil1", "yil2") for sc in scenarios},
    }


def summary_json(results: list[RunResult], skipped: list[tuple[str, str]], report_date: str,
                 unfinished: list[str] | None = None, n_boot: int = 2000) -> dict:
    """Makine okunur özet (anahtarlar İngilizce, metinler Türkçe); markdown raporuyla aynı hesaplardan üretilir."""
    agg = aggregate(results, n_boot)
    full = [r for r in results if r.window == "tam" and r.eval_start_date]

    def stats(st: dict) -> dict:
        ci = st.get("ci")
        return {
            "assets": st.get("n", 0),
            "median_diff_pct_points": _round(st.get("median_diff")),
            "ci_low": _round(ci[1]) if ci else None,
            "ci_high": _round(ci[2]) if ci else None,
            "beat_buy_hold_pct": _round(st.get("beat_pct")),
            "sign_test_p": _round(st.get("sign_p"), 4),
            "verdict": verdict(st),
        }

    strategies = sorted({r.strategy for r in results})
    return {
        "kind": "toplu_backtest",
        "generated_at": report_date,
        "data_period": {"start": min((r.eval_start_date for r in full), default=None),
                        "end": max((r.eval_end_date for r in full), default=None)},
        "comparison": "strateji − hizalı al-tut toplam getiri farkı (yüzde puan), son 2 yıl",
        "strategies": {
            s: {sc: {"overall": stats(agg["genel"][(s, sc)]), "excluding_extra_us": stats(agg["ek_haric"][(s, sc)])}
                for sc in SCENARIOS if (s, sc) in agg["genel"]}
            for s in strategies
        },
        "cash_yield_assumptions_pct": dict(CASH_YIELD_ASSUMPTIONS),
        "skipped": [{"symbol": sym, "reason": why} for sym, why in skipped],
        "unfinished": list(unfinished or []),
    }


def _round(x: float | None, digits: int = 2) -> float | None:
    return None if x is None else round(float(x), digits)


def verdict(stats: dict) -> str:
    """Bootstrap %95 güven aralığı 0'ı içeriyorsa "ayırt edilemez"; aksi halde yön."""
    if not stats.get("n"):
        return "veri yok"
    return ci_verdict(stats.get("ci"))


def interpretation(agg: dict[str, dict]) -> str:
    """Sonuçlardan tek paragraflık, abartısız yorum üretir (saf fonksiyon)."""
    parts: list[str] = []
    strategies = sorted({k[0] for k in agg["genel"]})
    for s in strategies:
        overall = {sc: agg["genel"].get((s, sc), {}) for sc in SCENARIOS}
        if not any(st.get("n") for st in overall.values()):
            continue
        text = f"{s}: " + ", ".join(
            f"{sc} {verdict(st)} (medyan {fmt(st['median_diff'])} puan, %95 GA {fmt_ci(st['ci'])})"
            for sc, st in overall.items() if st.get("n"))
        notable = [f"{g} ({sc}: {verdict(st)})" for (ss, g, sc), st in agg["grup"].items()
                   if ss == s and st.get("n") and verdict(st) != "ayırt edilemez"]
        text += f"; güven aralığı 0'ı dışlayan gruplar: {', '.join(notable)}" if notable else \
            "; hiçbir grupta güven aralığı 0'ı dışlamadı"
        halves = [verdict(agg["donem"].get((s, w, "faizsiz"), {})) for w in ("yil1", "yil2")]
        text += f"; yarı dönemler (faizsiz): 1. yıl {halves[0]}, 2. yıl {halves[1]}"
        with_ext = agg["genel"].get((s, "faizsiz"), {})
        without = agg["ek_haric"].get((s, "faizsiz"), {})
        if with_ext.get("n") and without.get("n") and with_ext["n"] != without["n"]:
            text += (f"; ek ABD hisseleri katılınca medyan fark {fmt(without['median_diff'])} → "
                     f"{fmt(with_ext['median_diff'])} puan")
        parts.append(text)
    if not parts:
        return "Ölçülebilir sonuç yok."
    return ("; ".join(parts) + ". Güven aralığı 0'ı içeren her sonuç şansla açıklanabilir ve 'ayırt edilemez' sayılmıştır. "
            "Faizli senaryoda strateji nakitteyken faiz alırken al-tut temettü almaz (fiyatlar temettüye göre "
            "düzeltilmemiştir); bu, faizli sonucu stratejinin lehine çarpıtır. Tek bir 2 yıllık dönem ve sınırlı "
            "varlık sayısıyla bu bulgular geleceğe dair kanıt değildir.")


# --------------------------------------------------------------------------- rapor
def fmt(x: float | None, digits: int = 2, signed: bool = True) -> str:
    if x is None:
        return "—"
    s = f"{x:+.{digits}f}" if signed else f"{x:.{digits}f}"
    return s.replace(".", ",")


def fmt_ci(ci: tuple[float, float, float] | None) -> str:
    return "—" if ci is None else f"[{fmt(ci[1], 1)}; {fmt(ci[2], 1)}]"


def _scenario_cells(st: dict) -> str:
    if not st.get("n"):
        return "— | — | —"
    return f"{fmt(st['median_diff'])} | {fmt_ci(st['ci'])} | {verdict(st)}"


def _comparison_table(first: str, rows: list[tuple[str, dict, dict]]) -> list[str]:
    out = [f"| {first} | Varlık | Faizsiz medyan fark | Faizsiz %95 GA | Faizsiz hüküm | Faizli medyan fark | "
           "Faizli %95 GA | Faizli hüküm | Al-tut'u geçme (faizsiz / faizli) | İşaret testi p (faizsiz / faizli) |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for label, a, b in rows:
        n = a.get("n") or b.get("n") or 0
        beat = f"%{a['beat_pct']:.0f} / %{b['beat_pct']:.0f}" if a.get("n") and b.get("n") else "—"
        p = f"{fmt(a['sign_p'], signed=False)} / {fmt(b['sign_p'], signed=False)}" if a.get("n") and b.get("n") else "—"
        out.append(f"| {label} | {n} | {_scenario_cells(a)} | {_scenario_cells(b)} | {beat} | {p} |")
    return out


def render_markdown(results: list[RunResult], skipped: list[tuple[str, str]], report_date: str,
                    unfinished: list[str] | None = None, n_boot: int = 2000) -> str:
    agg = aggregate(results, n_boot)
    strategies = sorted({r.strategy for r in results})
    groups = [g for g in ASSET_GROUPS if any(r.group == g for r in results)]
    G, E, GR, D = agg["genel"], agg["ek_haric"], agg["grup"], agg["donem"]
    risk_rows = []
    for s in strategies:
        a, b = G.get((s, "faizsiz"), {}), G.get((s, "faizli"), {})
        if not a.get("n"):
            continue
        risk_rows.append(
            f"| {s} | {fmt(a['mean_dd_strategy'], 1)} / {fmt(a['mean_dd_buy_hold'], 1)} | "
            f"{fmt(a['median_dd_strategy'], 1)} / {fmt(a['median_dd_buy_hold'], 1)} | {fmt(a['mean_trades'], 1, False)} | "
            f"{fmt(a['mean_win_rate'], 1, False)} | %{a['positive_pct']:.0f} / %{b.get('positive_pct', 0):.0f} |")
    detail = sorted((r for r in results if r.window == "tam" and r.scenario == "faizsiz"),
                    key=lambda r: (list(ASSET_GROUPS).index(r.group) if r.group in ASSET_GROUPS else 99, r.symbol, r.strategy))
    faizli = {(r.symbol, r.strategy): r for r in results if r.window == "tam" and r.scenario == "faizli"}
    lines = [
        f"# Toplu geriye dönük test — {report_date}",
        "",
        "Araştırma çıktısıdır; yatırım tavsiyesi değildir. Geçmiş performans gelecekteki getiriyi garanti etmez.",
        "",
        "## Yöntem",
        f"- Varlıklar önceden sabittir: ABD {len(ASSET_GROUPS['ABD'])}, ABD-ek {len(ASSET_GROUPS['ABD-ek'])}, "
        f"BIST {len(ASSET_GROUPS['BIST'])}, kripto {len(ASSET_GROUPS['Kripto'])}. **ABD-ek grubu (INTC, PFE, BA, T, VZ, DIS, "
        "NKE, PYPL, F, WBA), yanlılığı azaltmak için eklendi:** geçmişte zayıf kalmış ya da yatay gitmiş hisselerdir. "
        "İlk listedeki yükselişte olan büyük hisseler al-tut'u olduğundan güçlü gösterebilirdi.",
        f"- Veri: `market_data.get_history(sembol, '{HISTORY_PERIOD}', '1d')`. Değerlendirme son {EVAL_YEARS} yıldır. "
        "Öncesi **ısınma verisidir**: strateji görür, ama işlem, getiri ve al-tut yalnızca değerlendirme başlangıcından sayılır "
        "(`run_backtest(..., eval_start=...)`). 1. yıl ve 2. yıl pencereleri de kendilerinden önceki tüm veriyle ısınır. "
        "Böylece sma200_trend her pencerede ilk günden sinyal verebilir.",
        "- Maliyet: `BacktestParams` varsayılanları (komisyon + kayma). Sinyal gün kapanışında üretilir, işlem ertesi günün "
        "açılışında yapılır. Tek pozisyon, kaldıraçsız, yalnızca alım. Kriptoda yıllıklandırma 365 gün. Açık pozisyon "
        "çıkış maliyetiyle kapatılmış sayılır.",
        "- Fark = strateji getirisi − hizalı al-tut getirisi (puan). Hizalı al-tut, değerlendirmenin ilk işlem gününün "
        "açılışında aynı maliyetlerle alınır.",
        "- Anlamlılık: medyan farkın %95 güven aralığı (GA) bootstrap ile hesaplanır. 2000 tekrar, sabit seed. "
        "Her tekrarda varlıklar iadeli seçilir ve ~1 aylık 24 zaman bloğu tüm varlıklar için aynı takvim konumlarından "
        "örneklenir; böylece ortak piyasa hareketleri birlikte kalır. **GA 0'ı içeriyorsa sonuç 'ayırt edilemez' sayılır.** "
        "Bu aralık yalnızca hangi varlıkların seçildiğinin değil, piyasanın 2 yılda izleyebileceği farklı yolların "
        "belirsizliğini de içerir. Bu nedenle geniş ve muhafazakârdır. İşaret testi p-değeri ek bilgidir: varlıkları "
        "bağımsız saydığı için daha iyimserdir. İkisi çeliştiğinde (işaret testi anlamlı, GA 0'ı içeriyor) sonuç "
        "kesin kanıt sayılmaz.",
        "- Parametreler sabittir; ayar değiştirip tekrar deneme yapılmamıştır. Kazanma oranı ortalaması yalnızca en az bir "
        "işlemi kapanmış varlıklar üzerindendir.",
        "",
        "## Varsayımlar: nakit getirisi",
        "Faizli senaryoda strateji pozisyon dışındayken nakdi aşağıdaki yıllık oranla (VARSAYIM) birikir. "
        "Faizsiz senaryoda nakit getirisi sıfırdır. Al-tut her iki senaryoda aynıdır ve temettü içermez.",
        "",
        "| Grup | Yıllık nakit getirisi varsayımı |",
        "|---|---|",
        *[f"| {g} | %{fmt(v, 1, False)} |" for g, v in CASH_YIELD_ASSUMPTIONS.items()],
        "",
        f"Kaynak ve not: {CASH_YIELD_SOURCES}",
        "",
        "## Genel (2 yıl)",
        *_comparison_table("Strateji · kapsam", [
            row for s in strategies for row in (
                (f"{s} · tümü", G.get((s, "faizsiz"), {}), G.get((s, "faizli"), {})),
                (f"{s} · ABD-ek hariç", E.get((s, "faizsiz"), {}), E.get((s, "faizli"), {})),
            )]),
        "",
        "### Risk ve işlem (2 yıl, faizsiz; son sütun faizsiz / faizli)",
        "| Strateji | Ort. maks. düşüş strateji / al-tut (%) | Medyan maks. düşüş strateji / al-tut (%) | Ort. işlem | "
        "Ort. kazanma oranı (%) | Getirisi pozitif varlık |",
        "|---|---|---|---|---|---|",
        *risk_rows,
        "",
        "## Varlık grubuna göre (2 yıl)",
        *_comparison_table("Strateji · grup", [(f"{s} · {g}", GR.get((s, g, "faizsiz"), {}), GR.get((s, g, "faizli"), {}))
                                                for s in strategies for g in groups]),
        "",
        "## Yarı döneme göre (ısınmalı)",
        *_comparison_table("Strateji · dönem", [(f"{s} · {WINDOWS[w]}", D.get((s, w, "faizsiz"), {}), D.get((s, w, "faizli"), {}))
                                                 for s in strategies for w in ("yil1", "yil2")]),
        "",
        "## Varlık bazında ayrıntı (2 yıl)",
        "| Varlık | Grup | Strateji | Strateji getirisi faizsiz / faizli (%) | Hizalı al-tut (%) | Fark faizsiz / faizli (puan) | "
        "Maks. düşüş strateji / al-tut (%) | İşlem |",
        "|---|---|---|---|---|---|---|---|",
        *[f"| {r.symbol} | {r.group} | {r.strategy} | {fmt(r.strategy_return_pct)} / "
          f"{fmt(faizli[(r.symbol, r.strategy)].strategy_return_pct) if (r.symbol, r.strategy) in faizli else '—'} | "
          f"{fmt(r.buy_hold_return_pct)} | {fmt(r.diff_pct)} / "
          f"{fmt(faizli[(r.symbol, r.strategy)].diff_pct) if (r.symbol, r.strategy) in faizli else '—'} | "
          f"{fmt(r.strategy_max_dd_pct, 1)} / {fmt(r.buy_hold_max_dd_pct, 1)} | {r.trade_count} |" for r in detail],
        "",
        "## Atlananlar",
        *([f"- {sym}: atlandı ({reason})" for sym, reason in skipped] or ["- Yok."]),
    ]
    if unfinished:
        lines += ["", "## Süre aşımı — KISMİ SONUÇ",
                  f"Süre bütçesi doldu; işlenemeyen varlıklar (sırayla, kalınan yer ilk sıradaki): {', '.join(unfinished)}."]
    lines += ["", "## Yorum", interpretation(agg), ""]
    return "\n".join(lines)


def console_summary(results: list[RunResult], skipped: list[tuple[str, str]], n_boot: int = 2000) -> str:
    agg = aggregate(results, n_boot)
    out = ["Strateji          | Senaryo | Varlık | Medyan fark | %95 GA            | Hüküm"]
    for (s, sc), st in agg["genel"].items():
        if st.get("n"):
            out.append(f"{s:<17} | {sc:<7} | {st['n']:>6} | {fmt(st['median_diff']):>11} | {fmt_ci(st['ci']):<17} | {verdict(st)}")
    if skipped:
        out.append("Atlananlar: " + ", ".join(f"{s} ({r})" for s, r in skipped))
    return "\n".join(out)


# --------------------------------------------------------------------------- çalıştırma (ağ yalnızca market_data üzerinden)
def collect(fetch=None, time_budget_s: float | None = None, clock=time.monotonic
            ) -> tuple[list[RunResult], list[tuple[str, str]], list[str]]:
    """Tüm varlıklar × stratejiler × pencereler × senaryolar.

    `fetch(sembol) -> DataFrame` testte sahtelenebilir. Süre bütçesi aşılırsa kalan varlıklar işlenmez ve
    üçüncü dönüş değerinde (kalınan yer) listelenir.
    """
    if fetch is None:
        from backend.services import market_data

        def fetch(symbol: str) -> pd.DataFrame:
            return market_data.get_history(symbol, HISTORY_PERIOD, "1d")

    started = clock()
    results: list[RunResult] = []
    skipped: list[tuple[str, str]] = []
    queue = [(g, s) for g, symbols in ASSET_GROUPS.items() for s in symbols]
    for pos, (group, symbol) in enumerate(queue):
        if time_budget_s is not None and clock() - started > time_budget_s:
            return results, skipped, [s for _, s in queue[pos:]]
        try:
            df = fetch(symbol)
        except Exception as exc:  # ağ hatası, sağlayıcı hatası: varlık atlanır, rapora yazılır
            skipped.append((symbol, f"veri alınamadı: {exc}"))
            continue
        if df is None or df.empty:
            skipped.append((symbol, "veri yok"))
            continue
        df = df.sort_index()
        windows = eval_windows(df)
        warmup = windows["tam"][1]
        needed = max(STRATEGY_MIN_LOOKBACK.values())
        if warmup < needed or df.index[0] > df.index[-1] - pd.DateOffset(years=EVAL_YEARS):
            skipped.append((symbol, f"yetersiz ısınma verisi ({warmup} mum; en az {needed} gerekir)"))
            continue
        for window, (part, start) in windows.items():
            for strategy in STRATEGIES:
                for scenario in SCENARIOS:
                    result = evaluate(symbol, group, strategy, window, scenario, part, start)
                    if result is not None:
                        results.append(result)
    return results, skipped, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kayıtlı stratejileri sabit varlık listesinde toplu olarak test eder.")
    parser.add_argument("--out", type=Path, default=ROOT / "reports", help="Raporun yazılacağı klasör")
    parser.add_argument("--time-budget", type=float, default=DEFAULT_TIME_BUDGET_S, help="Saniye; aşılırsa kısmi rapor")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler bozulmasın

    results, skipped, unfinished = collect(time_budget_s=args.time_budget)
    today = date.today().isoformat()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"toplu_backtest_{today}.md"
    path.write_text(render_markdown(results, skipped, today, unfinished), encoding="utf-8")
    json_path = args.out / f"toplu_backtest_{today}.json"
    json_path.write_text(json.dumps(summary_json(results, skipped, today, unfinished), ensure_ascii=False, indent=2),
                         encoding="utf-8")
    print(console_summary(results, skipped))
    if unfinished:
        print(f"SÜRE AŞIMI: kısmi sonuç; işlenmeyen: {', '.join(unfinished)}")
    print(f"\nRapor: {path}\nÖzet (JSON): {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
