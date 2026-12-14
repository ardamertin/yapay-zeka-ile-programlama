"""Risk (VaR) doğruluk karnesi (komut satırı; ürüne uç nokta eklemez, modeli değiştirmez).

Ürünün Monte Carlo risk konisindeki VaR'ını (`ai_engine.forecast` → `risk.var_95_pct`) walk-forward geriye dönük
test eder:
- Model üründeki gibi çağrılır: son 2 yıllık pencere, `settings.monte_carlo_simulations` senaryo, tohum 42,
  ufuk üründeki varsayılan 30 gün. Getiri varsayımı modelindir: sürüklenme + son 120 günün oynaklığı,
  Student-t (df=5) şoklar; VaR = ufuk sonu basit getirinin %5'lik diliminin eksi işaretlisi.
- %99 düzeyi ürün tarafından gösterilmez; aynı simülasyon dağılımının %1'lik dilimidir. Dağılım, modelin döndürdüğü
  `daily_drift` ve `daily_volatility` ile modeldeki tohum ve şok tanımından yeniden üretilir; yeniden üretilen %95
  VaR modelinkiyle tutmazsa betik durur (model değişmişse sessizce yanlış ölçmez).
- İhlal: gerçekleşen ufuk getirisi (kapanış(t) → kapanış(t+ufuk)) < −VaR.
- Ufuk 1 günden uzun olduğundan değerlendirme günleri ufuk kadar aralıklıdır: pencereler çakışmaz
  (çakışan pencereler ihlalleri yapay olarak kümeler, bağımsızlık testini bozar).
- Tabanlar aynı günlerde, yalnızca o güne kadarki veriyle: tarihsel simülasyon (son 250 günde biten ufuk
  getirileri) ve RiskMetrics EWMA (λ=0,94, sıfır ortalama, normal dağılım, karekök-zaman ölçeği).

Kullanım (proje kökünden):
    .venv/Scripts/python -m scripts.var_dogruluk [--horizon 30] [--time-budget SANİYE]
Çıktı: reports/var_dogruluk_<YYYY-AA-GG>.json ve .md, konsol özeti.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import date
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("EXTERNAL_TIMEOUT", "30")
os.environ.setdefault("WARMUP_ENABLED", "false")

from backend.core.config import settings  # noqa: E402
from backend.services import ai_engine  # noqa: E402
from scripts.toplu_backtest import ASSET_GROUPS, EVAL_YEARS, HISTORY_PERIOD  # noqa: E402

HORIZON_DAYS = 30           # ürün: Monte Carlo kartının varsayılan ufku (/api/v1/ai/forecast horizon=30)
FORECAST_WINDOW_YEARS = 2   # ürün: /api/v1/ai/forecast period=2y
MODEL_SEED = 42             # ürün: forecast(..., seed=42)
LEVELS = (95, 99)
HS_WINDOW = 250
EWMA_LAMBDA = 0.94
EWMA_SEED_DAYS = 30
SIGNIFICANCE = 0.05
REPRO_TOLERANCE = 1e-4      # yeniden üretilen %95 VaR ile modelinki arasındaki en büyük fark (oran)
DEFAULT_TIME_BUDGET_S = 1800

METHODS = {
    "model": "Monte Carlo modeli (ürün)",
    "tarihsel": f"Tarihsel simülasyon (son {HS_WINDOW} gün)",
    "ewma": "RiskMetrics EWMA (λ=0,94, normal)",
}
REPORT_GROUPS = {"ABD": "ABD", "ABD-ek": "ABD", "BIST": "BIST", "Kripto": "Kripto"}

VERDICT_OK = "Hedefe uygun"
VERDICT_UNDER = "Riski olduğundan az gösteriyor"
VERDICT_OVER = "Riski olduğundan fazla gösteriyor"
VERDICT_NO_DATA = "Veri yetersiz"
INDEPENDENT = "İhlaller arasında kümelenme kanıtı yok"
CLUSTERED = "İhlaller kümeleniyor"


# --------------------------------------------------------------------------- VaR hesapları (saf)
def model_var(window: pd.DataFrame, horizon: int, simulations: int, seed: int = MODEL_SEED) -> tuple[dict[int, float], float]:
    """Ürün modelinin VaR'ı (oran) seviye → değer; ikinci değer yeniden üretim farkıdır (|%95 yeniden − model|)."""
    res = ai_engine.forecast(window, horizon=horizon, simulations=simulations, seed=seed)
    drift, sigma = float(res["daily_drift"]), float(res["daily_volatility"])
    rng = np.random.default_rng(seed)  # forecast ile aynı tohum ve aynı çekiliş sırası
    shocks = rng.standard_t(5, size=(simulations, horizon)) / math.sqrt(5 / 3)
    terminal = np.exp(np.sum(drift + sigma * shocks, axis=1)) - 1
    out = {lvl: max(0.0, -float(np.percentile(terminal, 100 - lvl))) for lvl in LEVELS}
    diff = abs(out[95] - res["risk"]["var_95_pct"] / 100)
    if diff > REPRO_TOLERANCE:
        raise RuntimeError(f"Modelin VaR dağılımı yeniden üretilemedi (fark {diff:.6f}); ai_engine.forecast değişmiş olabilir.")
    out[95] = res["risk"]["var_95_pct"] / 100  # %95'te modelin kendi çıktısı kullanılır
    return out, diff


def historical_var(close: np.ndarray, horizon: int, window: int = HS_WINDOW) -> dict[int, float] | None:
    """Son `window` günde biten `horizon` günlük basit getirilerin ampirik dilimi."""
    if len(close) < window + horizon:
        return None
    rets = close[-window:] / close[-window - horizon:-horizon] - 1
    return {lvl: max(0.0, -float(np.percentile(rets, 100 - lvl))) for lvl in LEVELS}


def ewma_var(close: np.ndarray, horizon: int, lam: float = EWMA_LAMBDA) -> dict[int, float] | None:
    """RiskMetrics: σ²(t+1) = λσ²(t) + (1−λ)r(t)², sıfır ortalama, normal; ufuk σ√h; VaR = 1 − exp(−zσ√h)."""
    r = np.diff(np.log(close))
    if len(r) < EWMA_SEED_DAYS + 1:
        return None
    var = float(np.mean(r[:EWMA_SEED_DAYS] ** 2))
    for x in r[EWMA_SEED_DAYS:]:
        var = lam * var + (1 - lam) * x * x
    sd = math.sqrt(var * horizon)
    return {lvl: 1 - math.exp(-NormalDist().inv_cdf(lvl / 100) * sd) for lvl in LEVELS}


# --------------------------------------------------------------------------- walk-forward (ağsız, saf)
def walk_forward(df: pd.DataFrame, eval_start: int, horizon: int = HORIZON_DAYS, simulations: int | None = None,
                 deadline: float | None = None, clock=time.monotonic) -> pd.DataFrame:
    """`eval_start` satırından itibaren her `horizon` günde bir (çakışmayan pencereler) VaR'ları o güne kadarki veriyle hesaplar.

    Sütunlar: date (VaR günü), end (ufuk sonu), ret, repro_diff ve her yöntem/seviye için `<yöntem>_<seviye>` (oran). Ufku tamamlanmayan son
    pencere değerlendirilmez.
    """
    simulations = simulations or settings.monte_carlo_simulations
    df = df.sort_index()
    close = df["Close"].astype(float).to_numpy()
    index = df.index
    rows = []
    for t in range(eval_start, len(df) - horizon, horizon):
        if deadline is not None and clock() > deadline:
            break
        now = index[t]
        history = df.iloc[: t + 1]  # bugün dahil; gelecek satır yok
        window = history[history.index > now - pd.DateOffset(years=FORECAST_WINDOW_YEARS)]
        hs = historical_var(close[: t + 1], horizon)
        ew = ewma_var(window["Close"].astype(float).to_numpy(), horizon)
        try:
            mv, diff = model_var(window, horizon, simulations)
        except ai_engine.AIEngineError:
            mv, diff = None, np.nan
        row = {"date": now, "end": index[t + horizon], "ret": close[t + horizon] / close[t] - 1, "repro_diff": diff}
        for name, values in (("model", mv), ("tarihsel", hs), ("ewma", ew)):
            for lvl in LEVELS:
                row[f"{name}_{lvl}"] = values[lvl] if values else np.nan
        rows.append(row)
    cols = ["date", "end", "ret", "repro_diff"] + [f"{m}_{lvl}" for m in METHODS for lvl in LEVELS]
    return pd.DataFrame(rows, columns=cols)


def violations(records: pd.DataFrame, method: str, level: int) -> np.ndarray:
    """İhlal dizisi (1/0), zaman sırasıyla; VaR'ı hesaplanamayan günler hariç."""
    col = f"{method}_{level}"
    ok = records[col].notna() & records["ret"].notna()
    return (records["ret"][ok] < -records[col][ok]).to_numpy(int)


# --------------------------------------------------------------------------- testler (saf)
def _xlogy(x: float, y: float) -> float:
    return 0.0 if x == 0 else x * math.log(y)


def kupiec_pof(x: int, n: int, p: float) -> tuple[float, float] | None:
    """Kupiec (1995) ihlal oranı testi: (LR, p-değeri; χ² 1 sd). H0: ihlal olasılığı p."""
    if n == 0:
        return None
    ph = x / n
    lr = max(0.0, -2 * ((_xlogy(n - x, 1 - p) + _xlogy(x, p)) - (_xlogy(n - x, 1 - ph) + _xlogy(x, ph))))
    return lr, math.erfc(math.sqrt(lr / 2))


def christoffersen_ind(sequences: list[np.ndarray]) -> tuple[float, float] | None:
    """Christoffersen (1998) bağımsızlık testi: (LR, p-değeri; χ² 1 sd). Geçişler yalnızca varlık içinde sayılır."""
    n = np.zeros((2, 2))
    for s in sequences:
        s = np.asarray(s, int)
        for a, b in zip(s[:-1], s[1:]):
            n[a, b] += 1
    total = n.sum()
    if total == 0:
        return None
    pi0 = n[0, 1] / n[0].sum() if n[0].sum() else 0.0
    pi1 = n[1, 1] / n[1].sum() if n[1].sum() else 0.0
    pi = (n[0, 1] + n[1, 1]) / total
    ll0 = _xlogy(n[0, 0] + n[1, 0], 1 - pi) + _xlogy(n[0, 1] + n[1, 1], pi)
    ll1 = _xlogy(n[0, 0], 1 - pi0) + _xlogy(n[0, 1], pi0) + _xlogy(n[1, 0], 1 - pi1) + _xlogy(n[1, 1], pi1)
    lr = max(0.0, -2 * (ll0 - ll1))
    return lr, math.erfc(math.sqrt(lr / 2))


def coverage_verdict(observed_pct: float | None, expected_pct: float, kupiec_p: float | None) -> str:
    if kupiec_p is None or observed_pct is None:
        return VERDICT_NO_DATA
    if kupiec_p >= SIGNIFICANCE:
        return VERDICT_OK
    return VERDICT_UNDER if observed_pct > expected_pct else VERDICT_OVER


def evaluate(per_asset: dict[str, pd.DataFrame], method: str, level: int) -> dict:
    """Bir yöntem ve seviye için havuzlanmış ölçüm (varlıklar birleştirilir, geçişler varlık içinde)."""
    seqs = [violations(df, method, level) for df in per_asset.values()]
    n = int(sum(len(s) for s in seqs))
    x = int(sum(int(s.sum()) for s in seqs))
    expected = 100 - level
    pof = kupiec_pof(x, n, expected / 100)
    ind = christoffersen_ind(seqs)
    observed = round(100 * x / n, 2) if n else None
    vals = np.concatenate([df[f"{method}_{level}"].dropna().to_numpy(float) for df in per_asset.values()]) if per_asset else np.array([])
    out = {
        "observations": n, "violations": x, "expected_violation_pct": float(expected), "observed_violation_pct": observed,
        "kupiec_p": round(pof[1], 4) if pof else None,
        "christoffersen_p": round(ind[1], 4) if ind else None,
        "conditional_coverage_p": round(math.exp(-(pof[0] + ind[0]) / 2), 4) if pof and ind else None,
        "mean_var_pct": round(float(vals.mean()) * 100, 2) if len(vals) else None,
    }
    out["verdict"] = coverage_verdict(observed, expected, out["kupiec_p"])
    out["independence_verdict"] = (VERDICT_NO_DATA if ind is None else INDEPENDENT if ind[1] >= SIGNIFICANCE else CLUSTERED)
    return out


def table(per_asset: dict[str, pd.DataFrame]) -> dict[str, dict[str, dict]]:
    return {str(lvl): {m: evaluate(per_asset, m, lvl) for m in METHODS} for lvl in LEVELS}


def _iso(value) -> str:
    return value.date().isoformat() if hasattr(value, "date") else str(value)[:10]


def summary_json(per_asset: dict[str, pd.DataFrame], groups: dict[str, str], skipped: list[tuple[str, str]],
                 report_date: str, horizon: int, simulations: int, unfinished: list[str] | None = None) -> dict:
    """Makine okunur özet (anahtarlar İngilizce, metinler Türkçe)."""
    dates = [d for df in per_asset.values() if len(df) for d in (df["date"].min(), df["date"].max())]
    group_names = list(dict.fromkeys(REPORT_GROUPS[g] for g in ASSET_GROUPS))
    by_group = {}
    for g in group_names:
        members = {s: d for s, d in per_asset.items() if groups.get(s) == g}
        if members:
            by_group[g] = {"assets": len(members), "levels": table(members)}
    diffs = [float(v) for df in per_asset.values() for v in df["repro_diff"].dropna()]
    end_dates = [df["end"].max() for df in per_asset.values() if len(df)]
    return {
        "kind": "var_dogruluk",
        "generated_at": report_date,
        "data_period": {"start": _iso(min(dates)) if dates else None, "end": _iso(max(end_dates)) if end_dates else None},
        "horizon_days": horizon,
        "step_days": horizon,
        "non_overlapping": True,
        "simulations": simulations,
        "seed": MODEL_SEED,
        "methods": METHODS,
        "assets": len(per_asset),
        "overall": table(per_asset),
        "by_group": by_group,
        "reproduction_max_diff_pct": round(max(diffs) * 100, 6) if diffs else None,
        "skipped": [{"symbol": s, "reason": r} for s, r in skipped],
        "unfinished": list(unfinished or []),
    }


# --------------------------------------------------------------------------- rapor
def _p(x: float | None) -> str:
    return "—" if x is None else (f"{x:.4f}".replace(".", ",") if x >= 0.0001 else "<0,0001")


def _pc(x: float | None) -> str:
    return "—" if x is None else f"%{x:.2f}".replace(".", ",")


def _rows(levels: dict) -> list[str]:
    out = []
    for lvl in LEVELS:
        for m, label in METHODS.items():
            r = levels[str(lvl)][m]
            out.append(f"| %{lvl} | {label} | {r['observations']} | {r['violations']} | {_pc(r['expected_violation_pct'])} | "
                       f"{_pc(r['observed_violation_pct'])} | {_p(r['kupiec_p'])} | {_p(r['christoffersen_p'])} | "
                       f"{_pc(r['mean_var_pct'])} | {r['verdict']} |")
    return out


HEADER = ["| Güven | Yöntem | Gözlem | İhlal | Beklenen | Gerçekleşen | Kupiec p | Christoffersen p | Ort. VaR | Karar |",
          "|---|---|---|---|---|---|---|---|---|---|"]


def interpretation(summary: dict) -> str:
    parts = []
    for lvl in LEVELS:
        lv = summary["overall"][str(lvl)]
        m = lv["model"]
        if m["observed_violation_pct"] is None:
            parts.append(f"%{lvl}: veri yetersiz")
            continue
        base = "; ".join(f"{METHODS[b]} {_pc(lv[b]['observed_violation_pct'])} ({lv[b]['verdict'].lower()})"
                         for b in ("tarihsel", "ewma"))
        parts.append(f"%{lvl} düzeyinde model {_pc(m['observed_violation_pct'])} ihlal üretti (beklenen "
                     f"{_pc(m['expected_violation_pct'])}, Kupiec p={_p(m['kupiec_p'])}): {m['verdict'].lower()}. Tabanlar: {base}")
    return ("; ".join(parts) + ". Varlıklar havuzlandı; ortak piyasa şokları ihlalleri varlıklar arasında ilişkilendirdiğinden "
            "p-değerleri olduğundan küçük (iyimser) olabilir. Tek bir 2 yıllık dönem geleceğe dair kanıt değildir.")


def render_markdown(summary: dict) -> str:
    h = summary["horizon_days"]
    lines = [
        f"# Risk (VaR) doğruluk karnesi — {summary['generated_at']}",
        "",
        "Araştırma çıktısıdır; yatırım tavsiyesi değildir. Geçmiş performans gelecekteki getiriyi garanti etmez.",
        "",
        "## Yöntem",
        f"- Varlıklar `toplu_backtest.ASSET_GROUPS` ile aynıdır ({sum(len(v) for v in ASSET_GROUPS.values())} varlık; "
        f"raporda ABD ve ABD-ek tek 'ABD' grubu). Veri: `market_data.get_history(sembol, '{HISTORY_PERIOD}', '1d')`; "
        f"değerlendirme son {EVAL_YEARS} yıl, öncesi ısınma verisidir.",
        f"- Model üründeki gibi çağrıldı: `ai_engine.forecast(son {FORECAST_WINDOW_YEARS} yıl, horizon={h}, "
        f"simulations={summary['simulations']}, seed={summary['seed']})`. Model değiştirilmedi. %95 VaR modelin kendi "
        "çıktısıdır; %99 VaR ürün tarafından gösterilmez, aynı simülasyon dağılımının %1'lik dilimidir (dağılım, modelin "
        "döndürdüğü sürüklenme ve oynaklıkla yeniden üretildi; %95'te modelle en büyük fark "
        f"{summary['reproduction_max_diff_pct']} yüzde puan).",
        f"- **Walk-forward:** her değerlendirme gününde yalnızca o güne kadarki veri kullanıldı. İhlal = gerçekleşen {h} günlük "
        "getiri < −VaR.",
        f"- **Çakışmayan pencereler:** değerlendirme günleri {h} gün aralıklıdır; ek örnek seyreltmesi yapılmadı. Bu yüzden "
        "gözlem sayısı küçüktür (varlık başına yaklaşık 2 yıl / ufuk).",
        f"- Tabanlar aynı günlerde: tarihsel simülasyon (son {HS_WINDOW} günde biten {h} günlük getirilerin dilimi) ve "
        "RiskMetrics EWMA (λ=0,94, sıfır ortalama, normal, karekök-zaman ölçeği).",
        "- Kupiec POF: ihlal oranı beklenenden farklı mı (χ², 1 sd). Christoffersen: ihlaller birbirini izliyor mu "
        "(geçişler varlık içinde; χ², 1 sd). Koşullu kapsama = ikisinin toplamı (χ², 2 sd). Eşik p = 0,05.",
        "",
        f"## Tüm varlıklar ({summary['assets']} varlık)",
        *HEADER, *_rows(summary["overall"]),
        "",
        "## Gruplara göre",
    ]
    for g, block in summary["by_group"].items():
        lines += [f"### {g} ({block['assets']} varlık)", *HEADER, *_rows(block["levels"]), ""]
    lines += ["## Atlananlar", *([f"- {s['symbol']}: {s['reason']}" for s in summary["skipped"]] or ["- Yok."])]
    if summary["unfinished"]:
        lines += ["", "## Süre aşımı — KISMİ SONUÇ", f"İşlenemeyen varlıklar: {', '.join(summary['unfinished'])}."]
    lines += ["", "## Yorum", interpretation(summary),
              f"Çoklu karşılaştırma: 2 güven düzeyi × 3 yöntem × {1 + len(summary['by_group'])} kırılım sınandı; "
              "tek tük p < 0,05 sonuçları şansla da çıkabilir.", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- çalıştırma (ağ yalnızca market_data üzerinden)
def collect(fetch=None, horizon: int = HORIZON_DAYS, simulations: int | None = None, time_budget_s: float | None = None,
            clock=time.monotonic):
    if fetch is None:
        from backend.services import market_data

        def fetch(symbol: str) -> pd.DataFrame:
            return market_data.get_history(symbol, HISTORY_PERIOD, "1d")

    deadline = None if time_budget_s is None else clock() + time_budget_s
    per_asset: dict[str, pd.DataFrame] = {}
    groups: dict[str, str] = {}
    skipped: list[tuple[str, str]] = []
    queue = [(REPORT_GROUPS[g], s) for g, symbols in ASSET_GROUPS.items() for s in symbols]
    for pos, (group, symbol) in enumerate(queue):
        if deadline is not None and clock() > deadline:
            return per_asset, groups, skipped, [s for _, s in queue[pos:]]
        try:
            df = fetch(symbol).sort_index()
        except Exception as exc:
            skipped.append((symbol, f"veri alınamadı: {exc}"))
            continue
        if df.empty:
            skipped.append((symbol, "veri yok"))
            continue
        start = int(df.index.searchsorted(df.index[-1] - pd.DateOffset(years=EVAL_YEARS), side="right"))
        if start < HS_WINDOW + horizon:
            skipped.append((symbol, f"yetersiz ısınma verisi ({start} mum)"))
            continue
        records = walk_forward(df, start, horizon, simulations, deadline, clock)
        expected = len(range(start, len(df) - horizon, horizon))
        per_asset[symbol], groups[symbol] = records, group
        if len(records) < expected:
            return per_asset, groups, skipped, [f"{symbol} ({len(records)}/{expected})"] + [s for _, s in queue[pos + 1:]]
    return per_asset, groups, skipped, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monte Carlo VaR modelinin walk-forward ihlal testi.")
    parser.add_argument("--out", type=Path, default=ROOT / "reports")
    parser.add_argument("--horizon", type=int, default=HORIZON_DAYS, help="Gün; üründe varsayılan 30")
    parser.add_argument("--time-budget", type=float, default=DEFAULT_TIME_BUDGET_S, help="Saniye; aşılırsa kısmi rapor")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    simulations = settings.monte_carlo_simulations
    per_asset, groups, skipped, unfinished = collect(horizon=args.horizon, simulations=simulations,
                                                     time_budget_s=args.time_budget)
    today = date.today().isoformat()
    summary = summary_json(per_asset, groups, skipped, today, args.horizon, simulations, unfinished)
    args.out.mkdir(parents=True, exist_ok=True)
    json_path = args.out / f"var_dogruluk_{today}.json"
    md_path = args.out / f"var_dogruluk_{today}.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(summary), encoding="utf-8")
    for lvl in LEVELS:
        for m, label in METHODS.items():
            r = summary["overall"][str(lvl)][m]
            print(f"%{lvl} {label:<38} n={r['observations']:>4} ihlal={_pc(r['observed_violation_pct']):>7} "
                  f"(beklenen {_pc(r['expected_violation_pct'])}) Kupiec p={_p(r['kupiec_p'])} "
                  f"Christoffersen p={_p(r['christoffersen_p'])}  {r['verdict']}")
    if skipped:
        print("Atlananlar: " + ", ".join(f"{s} ({r})" for s, r in skipped))
    if unfinished:
        print(f"SÜRE AŞIMI: kısmi sonuç; kalınan yer: {', '.join(unfinished)}")
    print(f"\nRapor: {md_path}\nÖzet (JSON): {json_path} ({json_path.stat().st_size} bayt)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
