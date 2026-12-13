"""Toplu geriye dönük test araştırması (komut satırı; ürüne uç nokta eklemez).

Kayıtlı stratejileri ÖNCEDEN SABİTLENMİŞ bir varlık listesinde, aynı kurallar ve aynı maliyetlerle çalıştırır;
2 yıllık günlük veriyi ayrıca ilk yıl / ikinci yıl olarak ikiye bölüp her yarıyı ayrı ölçer.
Parametre ayarı ya da tekrar deneme yapılmaz (aşırı uydurma yasak).

Kullanım (proje kökünden):
    .venv/Scripts/python -m scripts.toplu_backtest
Çıktı: reports/toplu_backtest_<YYYY-AA-GG>.md ve konsol özeti.
"""
from __future__ import annotations

import argparse
import math
import os
import statistics
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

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

ASSET_GROUPS: dict[str, list[str]] = {
    "ABD": ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "JPM", "XOM", "KO"],
    "BIST": ["THYAO.IS", "GARAN.IS", "ASELS.IS", "EREGL.IS", "BIMAS.IS"],
    "Kripto": ["BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD"],
}
PERIODS_PER_YEAR = {"ABD": 252, "BIST": 252, "Kripto": 365}

WINDOWS = {"tam": "2 yıl (tamamı)", "yil1": "1. yıl", "yil2": "2. yıl"}
MIN_EXTRA_CANDLES = 20  # stratejinin ilk sinyalinden sonra en az bu kadar mum yoksa pencere ölçülmez
MIN_HISTORY_CANDLES = 300  # 2 yıllık günlük veride bunun altı "eksik veri" sayılır
INDISTINCT_MARGIN_PCT = 2.0  # medyan fark bu kadar puanın altındaysa sonuç "ayırt edilemez"


@dataclass(frozen=True)
class RunResult:
    symbol: str
    group: str
    strategy: str
    window: str
    strategy_return_pct: float
    buy_hold_return_pct: float
    strategy_max_dd_pct: float
    buy_hold_max_dd_pct: float
    trade_count: int
    win_rate_pct: float

    @property
    def diff_pct(self) -> float:
        return self.strategy_return_pct - self.buy_hold_return_pct


# --------------------------------------------------------------------------- saf yardımcılar
def max_drawdown_pct(values: pd.Series) -> float:
    """Serinin zirveden en büyük düşüşü (yüzde, ≤ 0)."""
    values = values.astype(float)
    if values.empty:
        return 0.0
    dd = values / values.cummax() - 1
    return float(dd.min() * 100)


def split_years(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Veriyi son tarihten bir yıl geriye kesip 'yil1' (eski) ve 'yil2' (son yıl) olarak ikiye böler."""
    cut = df.index[-1] - pd.DateOffset(years=1)
    return {"tam": df, "yil1": df[df.index <= cut], "yil2": df[df.index > cut]}


def sign_test_p(wins: int, n: int) -> float:
    """İki yönlü işaret testi p-değeri (H0: strateji al-tut'u geçme olasılığı %50)."""
    if n == 0:
        return 1.0
    k = min(wins, n - wins)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def evaluate(symbol: str, group: str, strategy: str, window: str, df: pd.DataFrame) -> RunResult | None:
    """Tek varlık × strateji × pencere için backtest çalıştırır; veri yetersizse None."""
    lookback = STRATEGY_MIN_LOOKBACK[strategy]
    if len(df) < lookback + MIN_EXTRA_CANDLES:
        return None
    params = BacktestParams(min_lookback=lookback, periods_per_year=PERIODS_PER_YEAR[group])
    m = run_backtest(df, STRATEGIES[strategy], params)["metrics"]
    strategy_return = m.get("total_return_after_exit_costs_pct", m["total_return_pct"])
    return RunResult(
        symbol=symbol, group=group, strategy=strategy, window=window,
        strategy_return_pct=float(strategy_return),
        buy_hold_return_pct=float(m["buy_hold_aligned_return_pct"]),
        strategy_max_dd_pct=float(m["max_drawdown_pct"]),
        # Al-tut düşüşü, hizalı al-tut ile aynı günden (stratejinin ilk işlem günü) itibaren ölçülür.
        buy_hold_max_dd_pct=max_drawdown_pct(df["Close"].iloc[lookback:]),
        trade_count=int(m["trade_count"]),
        win_rate_pct=float(m["win_rate_pct"]),
    )


def summarize(results: list[RunResult]) -> dict[str, float | int | None]:
    """Bir sonuç kümesinin özet istatistikleri (saf fonksiyon)."""
    n = len(results)
    if n == 0:
        return {"n": 0}
    diffs = [r.diff_pct for r in results]
    beats = sum(d > 0 for d in diffs)
    traded = [r.win_rate_pct for r in results if r.trade_count > 0]
    return {
        "n": n,
        "median_diff": statistics.median(diffs),
        "mean_diff": statistics.fmean(diffs),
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


def aggregate(results: list[RunResult]) -> dict[str, dict]:
    """Strateji bazında genel, grup ve yarı dönem kırılımlı özet (saf fonksiyon).

    Dönüş: {"genel": {strateji: özet}, "grup": {(strateji, grup): özet}, "donem": {(strateji, pencere): özet}}.
    "genel" ve "grup" yalnızca 2 yıllık tam pencereyi, "donem" ise 'yil1' ve 'yil2' pencerelerini kullanır.
    """
    strategies = sorted({r.strategy for r in results})
    full = [r for r in results if r.window == "tam"]
    groups = sorted({r.group for r in results})
    return {
        "genel": {s: summarize([r for r in full if r.strategy == s]) for s in strategies},
        "grup": {(s, g): summarize([r for r in full if r.strategy == s and r.group == g])
                 for s in strategies for g in groups},
        "donem": {(s, w): summarize([r for r in results if r.strategy == s and r.window == w])
                  for s in strategies for w in ("yil1", "yil2")},
    }


def verdict(stats: dict) -> str:
    """Özet istatistikten dürüst, kısa hüküm: medyan fark küçükse ya da yön işaretleri çelişiyorsa "ayırt edilemez".

    İstatistiksel anlamlılık ayrıca işaret testi p-değeriyle raporlanır; bu hüküm yalnızca yön ve büyüklüğü özetler.
    """
    if not stats.get("n"):
        return "veri yok"
    if abs(stats["median_diff"]) < INDISTINCT_MARGIN_PCT:
        return "ayırt edilemez"
    if stats["median_diff"] > 0 and stats["beat_pct"] > 50:
        return "al-tut'u geçti"
    if stats["median_diff"] < 0 and stats["beat_pct"] < 50:
        return "al-tut'un gerisinde"
    return "ayırt edilemez"


def interpretation(agg: dict[str, dict]) -> str:
    """Sonuçlardan tek paragraflık, abartısız yorum üretir (saf fonksiyon)."""
    parts: list[str] = []
    for s, overall in agg["genel"].items():
        if not overall.get("n"):
            continue
        by_group = {g: (verdict(st), st["n"]) for (ss, g), st in agg["grup"].items() if ss == s and st.get("n")}
        won = [f"{g} ({n} varlık)" for g, (v, n) in by_group.items() if v == "al-tut'u geçti"]
        lost = [f"{g} ({n} varlık)" for g, (v, n) in by_group.items() if v == "al-tut'un gerisinde"]
        halves = [verdict(agg["donem"][(s, w)]) for w in ("yil1", "yil2") if agg["donem"].get((s, w), {}).get("n")]
        consistent = len(halves) == 2 and halves[0] == halves[1]
        text = (f"{s}: genelde {verdict(overall)} (medyan fark {fmt(overall['median_diff'])} puan, "
                f"al-tut'u geçme oranı %{overall['beat_pct']:.0f}, işaret testi p={fmt(overall['sign_p'], signed=False)})")
        text += f"; geçtiği gruplar: {', '.join(won)}" if won else "; hiçbir grupta al-tut'u açıkça geçmedi"
        if lost:
            text += f"; geride kaldığı gruplar: {', '.join(lost)}"
        text += "; iki yarıda hüküm aynı" if consistent else "; iki yarı dönemde hüküm değişiyor (kararsız)"
        parts.append(text)
    if not parts:
        return "Ölçülebilir sonuç yok."
    return ("; ".join(parts) + ". Örneklem küçüktür (grup başına 4–10 varlık, tek 2 yıllık dönem); "
            "p-değerleri 0,05'in altında değilse farklar şansla açıklanabilir ve sonuçlar geleceğe dair kanıt değildir.")


# --------------------------------------------------------------------------- rapor
def fmt(x: float | None, digits: int = 2, signed: bool = True) -> str:
    if x is None:
        return "—"
    s = f"{x:+.{digits}f}" if signed else f"{x:.{digits}f}"
    return s.replace(".", ",")


def _row(label: str, st: dict) -> str:
    if not st.get("n"):
        return f"| {label} | 0 | — | — | — | — | — | — | — | — | — |"
    return (f"| {label} | {st['n']} | {fmt(st['median_diff'])} | {fmt(st['mean_diff'])} | %{st['beat_pct']:.0f} | "
            f"{fmt(st['sign_p'], signed=False)} | {fmt(st['mean_dd_strategy'], 1)} / {fmt(st['mean_dd_buy_hold'], 1)} | "
            f"{fmt(st['median_dd_strategy'], 1)} / {fmt(st['median_dd_buy_hold'], 1)} | {fmt(st['mean_trades'], 1, False)} | "
            f"{fmt(st['mean_win_rate'], 1, False) if st['mean_win_rate'] is not None else '—'} | %{st['positive_pct']:.0f} |")


TABLE_HEADER = (
    "| {first} | Varlık | Medyan fark (puan) | Ort. fark (puan) | Al-tut'u geçtiği | İşaret testi p | "
    "Ort. maks. düşüş strateji / al-tut (%) | Medyan maks. düşüş strateji / al-tut (%) | Ort. işlem | "
    "Ort. kazanma oranı (%) | Getirisi pozitif |\n|---|---|---|---|---|---|---|---|---|---|---|"
)


def render_markdown(results: list[RunResult], skipped: list[tuple[str, str]], report_date: str) -> str:
    agg = aggregate(results)
    lines = [
        f"# Toplu geriye dönük test — {report_date}",
        "",
        "Araştırma çıktısıdır; yatırım tavsiyesi değildir. Geçmiş performans gelecekteki getiriyi garanti etmez.",
        "",
        "## Yöntem",
        f"- Varlıklar (önceden sabit): ABD {len(ASSET_GROUPS['ABD'])}, BIST {len(ASSET_GROUPS['BIST'])}, "
        f"kripto {len(ASSET_GROUPS['Kripto'])}. Veri: `market_data.get_history(sembol, '2y', '1d')`.",
        "- Maliyet: `BacktestParams` varsayılanları (komisyon + kayma); sinyal gün kapanışında, işlem ertesi gün açılışında; "
        "tek pozisyon, kaldıraçsız, yalnızca alım. Kripto için yıllıklandırma 365 gün.",
        "- Fark = strateji getirisi − hizalı al-tut getirisi (puan). Hizalı al-tut, stratejinin ilk sinyal verebildiği "
        "günden başlar (ema_bollinger 21, sma200_trend 200, rsi_reversion 15 mum). Açık pozisyon çıkış maliyetiyle kapatılmış sayılır.",
        "- Yarı dönemler ayrı ayrı (ısınma verisi olmadan) çalıştırılır; bu nedenle sma200_trend her yarıda yalnızca "
        "200. mumdan sonrasını işler (hisselerde ~2 ay, kriptoda ~5 ay).",
        "- Parametreler sabittir; ayar değiştirip tekrar deneme yapılmamıştır. Kazanma oranı ortalaması yalnızca en az bir "
        "işlemi kapanmış varlıklar üzerindendir.",
        "",
        "## Genel (2 yıl)",
        TABLE_HEADER.format(first="Strateji"),
        *[_row(s, st) for s, st in agg["genel"].items()],
        "",
        "## Varlık grubuna göre (2 yıl)",
        TABLE_HEADER.format(first="Strateji · grup"),
        *[_row(f"{s} · {g}", st) for (s, g), st in agg["grup"].items()],
        "",
        "## Yarı döneme göre",
        TABLE_HEADER.format(first="Strateji · dönem"),
        *[_row(f"{s} · {WINDOWS[w]}", st) for (s, w), st in agg["donem"].items()],
        "",
        "## Varlık bazında ayrıntı (2 yıl)",
        "| Varlık | Grup | Strateji | Strateji getirisi (%) | Hizalı al-tut (%) | Fark (puan) | Maks. düşüş strateji / al-tut (%) | İşlem | Kazanma oranı (%) |",
        "|---|---|---|---|---|---|---|---|---|",
        *[f"| {r.symbol} | {r.group} | {r.strategy} | {fmt(r.strategy_return_pct)} | {fmt(r.buy_hold_return_pct)} | "
          f"{fmt(r.diff_pct)} | {fmt(r.strategy_max_dd_pct, 1)} / {fmt(r.buy_hold_max_dd_pct, 1)} | {r.trade_count} | "
          f"{fmt(r.win_rate_pct, 1, False)} |"
          for r in sorted(results, key=lambda r: (r.group, r.symbol, r.strategy)) if r.window == "tam"],
        "",
        "## Atlananlar",
        *([f"- {sym}: atlandı ({reason})" for sym, reason in skipped] or ["- Yok."]),
        "",
        "## Yorum",
        interpretation(agg),
        "",
    ]
    return "\n".join(lines)


def console_summary(results: list[RunResult], skipped: list[tuple[str, str]]) -> str:
    agg = aggregate(results)
    out = ["Strateji          | Varlık | Medyan fark | Geçtiği | p    | Hüküm"]
    for s, st in agg["genel"].items():
        if st.get("n"):
            out.append(f"{s:<17} | {st['n']:>6} | {fmt(st['median_diff']):>11} | %{st['beat_pct']:>5.0f} | "
                       f"{fmt(st['sign_p'], signed=False)} | {verdict(st)}")
    if skipped:
        out.append("Atlananlar: " + ", ".join(f"{s} ({r})" for s, r in skipped))
    return "\n".join(out)


# --------------------------------------------------------------------------- çalıştırma (ağ yalnızca market_data üzerinden)
def collect(fetch=None) -> tuple[list[RunResult], list[tuple[str, str]]]:
    """Tüm varlıklar × stratejiler × pencereler; `fetch(sembol) -> DataFrame` testte sahtelenebilir."""
    if fetch is None:
        from backend.services import market_data

        def fetch(symbol: str) -> pd.DataFrame:
            return market_data.get_history(symbol, "2y", "1d")

    results: list[RunResult] = []
    skipped: list[tuple[str, str]] = []
    for group, symbols in ASSET_GROUPS.items():
        for symbol in symbols:
            try:
                df = fetch(symbol)
            except Exception as exc:  # ağ hatası, sağlayıcı hatası: varlık atlanır, rapora yazılır
                skipped.append((symbol, f"veri alınamadı: {exc}"))
                continue
            if df is None or len(df) < MIN_HISTORY_CANDLES:
                skipped.append((symbol, f"eksik veri ({0 if df is None else len(df)} mum)"))
                continue
            df = df.sort_index()
            for window, part in split_years(df).items():
                for strategy in STRATEGIES:
                    result = evaluate(symbol, group, strategy, window, part)
                    if result is not None:
                        results.append(result)
    return results, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kayıtlı stratejileri sabit varlık listesinde toplu olarak test eder.")
    parser.add_argument("--out", type=Path, default=ROOT / "reports", help="Raporun yazılacağı klasör")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler bozulmasın

    results, skipped = collect()
    today = date.today().isoformat()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"toplu_backtest_{today}.md"
    path.write_text(render_markdown(results, skipped, today), encoding="utf-8")
    print(console_summary(results, skipped))
    print(f"\nRapor: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
