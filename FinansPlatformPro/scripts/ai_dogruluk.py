"""AI tahmin doğruluk karnesi (komut satırı; ürüne uç nokta eklemez, yeni model yazmaz).

Ürünün mevcut iki çıktısını walk-forward ölçer:
- `ai_engine.forecast`: günlük sürüklenme (`daily_drift`) işareti → ertesi gün yön tahmini.
  Üründeki gibi son 2 yıllık pencereyle çağrılır.
- `ai_engine.explain_decision`: AL/SAT/TUT kararı (haber duygusu OLMADAN; geçmiş haber arşivi yok).
  Üründeki gibi son 1 yıllık pencereyle çağrılır; TRY varlıklarda USD/TRY serisi de verilir.
Her değerlendirme gününde YALNIZCA o güne kadarki veri kullanılır. Sonuç ertesi günün (ve 5 günün) gerçek
getirisiyle karşılaştırılır. Saf tahminler (hep yukarı, dünkü yön) aynı günlerde ölçülür.

Kullanım (proje kökünden):
    .venv/Scripts/python -m scripts.ai_dogruluk [--step 1] [--time-budget SANİYE]
Çıktı: reports/ai_dogruluk_<YYYY-AA-GG>.md ve konsol özeti.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("EXTERNAL_TIMEOUT", "30")
os.environ.setdefault("WARMUP_ENABLED", "false")

from backend.services import ai_engine  # noqa: E402
from scripts.arastirma_istatistik import bootstrap_pooled_mean_ci, ci_verdict  # noqa: E402
from scripts.toplu_backtest import ASSET_GROUPS, EVAL_YEARS, HISTORY_PERIOD  # noqa: E402

FORECAST_WINDOW_YEARS = 2  # ürün: /api/v1/ai/forecast period=2y
EXPLAIN_WINDOW_YEARS = 1   # ürün: /api/v1/ai/explain period=1y
FORECAST_SIMULATIONS = 200  # yön için yalnızca deterministik `daily_drift` kullanılır; simülasyon sayısı sonucu etkilemez
DEFAULT_TIME_BUDGET_S = 1800
MIN_OBSERVATIONS = 30

PREDICTORS = {
    "forecast": "Tahmin modeli (forecast, sürüklenme işareti)",
    "explain": "Karar modeli (explain, AL=yukarı / SAT=aşağı; TUT hariç)",
    "hep_yukari": "Saf: hep yukarı",
    "dunku_yon": "Saf: dünkü yön",
}


# --------------------------------------------------------------------------- walk-forward (ağsız, saf)
def walk_forward(df: pd.DataFrame, eval_start: int, usdtry: pd.Series | None = None, currency: str = "USD",
                 step: int = 1, deadline: float | None = None, clock=time.monotonic) -> pd.DataFrame:
    """`eval_start` satırından itibaren her `step` günde modeli yalnızca o güne kadarki veriyle çağırır.

    Dönüş sütunları: date, drift, decision, composite, prev_ret, ret1, ret5 (ret5 yoksa NaN).
    Son gün (ertesi gün getirisi bilinmeyen) değerlendirilmez. `deadline` aşılırsa o ana kadarkiler döner.
    """
    df = df.sort_index()
    close = df["Close"].astype(float).to_numpy()
    index = df.index
    rows = []
    for t in range(eval_start, len(df) - 1, step):
        if deadline is not None and clock() > deadline:
            break
        now = index[t]
        history = df.iloc[: t + 1]  # bugün dahil; gelecek satır yok
        f_window = history[history.index > now - pd.DateOffset(years=FORECAST_WINDOW_YEARS)]
        e_window = history[history.index > now - pd.DateOffset(years=EXPLAIN_WINDOW_YEARS)]
        fx = None
        if usdtry is not None:
            fx = usdtry[(usdtry.index <= now) & (usdtry.index > now - pd.DateOffset(years=EXPLAIN_WINDOW_YEARS))]
        try:
            drift = ai_engine.forecast(f_window, horizon=5, simulations=FORECAST_SIMULATIONS, seed=42)["daily_drift"]
        except ai_engine.AIEngineError:
            drift = np.nan
        try:
            exp = ai_engine.explain_decision(e_window, currency, fx, None)
            decision, composite = exp["decision"], exp["composite_score"]
        except ai_engine.AIEngineError:
            decision, composite = None, np.nan
        rows.append({
            "date": now,
            "drift": drift,
            "decision": decision,
            "composite": composite,
            "prev_ret": close[t] / close[t - 1] - 1 if t > 0 else np.nan,
            "ret1": close[t + 1] / close[t] - 1,
            "ret5": close[t + 5] / close[t] - 1 if t + 5 < len(close) else np.nan,
        })
    return pd.DataFrame(rows, columns=["date", "drift", "decision", "composite", "prev_ret", "ret1", "ret5"])


# --------------------------------------------------------------------------- özetler (saf)
def hits(records: pd.DataFrame, predictor: str) -> np.ndarray:
    """Tahmincinin yön isabetleri (1/0), zaman sırasıyla. Getirisi tam 0 olan günler ve tahminsiz günler hariç."""
    r = records[records["ret1"] != 0]
    up = r["ret1"] > 0
    if predictor == "forecast":
        r_ok = r["drift"].notna() & (r["drift"] != 0)
        return ((r["drift"][r_ok] > 0) == up[r_ok]).to_numpy(float)
    if predictor == "explain":
        r_ok = r["decision"].isin(["AL", "SAT"])
        return ((r["decision"][r_ok] == "AL") == up[r_ok]).to_numpy(float)
    if predictor == "hep_yukari":
        return up.to_numpy(float)
    if predictor == "dunku_yon":
        r_ok = r["prev_ret"].notna() & (r["prev_ret"] != 0)
        return ((r["prev_ret"][r_ok] > 0) == up[r_ok]).to_numpy(float)
    raise ValueError(f"Bilinmeyen tahminci: {predictor}")


def paired_edge(records: pd.DataFrame, predictor: str, baseline: str) -> np.ndarray:
    """Aynı günlerde (ikisinin de tahmin verdiği) isabet farkı: tahminci − saf tahmin (−1/0/+1)."""
    r = records[(records["ret1"] != 0) & records["prev_ret"].notna() & (records["prev_ret"] != 0)]
    if predictor == "forecast":
        r = r[r["drift"].notna() & (r["drift"] != 0)]
    elif predictor == "explain":
        r = r[r["decision"].isin(["AL", "SAT"])]
    return hits(r, predictor) - hits(r, baseline)


def accuracy_table(per_asset: dict[str, pd.DataFrame], n_boot: int = 2000) -> dict[str, dict]:
    """Tahminci → {n, accuracy, ci, verdict, edge_vs_*} (saf, sabit seed)."""
    out: dict[str, dict] = {}
    for p in PREDICTORS:
        samples = [hits(df, p) for df in per_asset.values()]
        n = int(sum(len(x) for x in samples))
        ci = bootstrap_pooled_mean_ci(samples, n_boot=n_boot) if n >= MIN_OBSERVATIONS else None
        row = {"n": n, "accuracy": ci[0] if ci else (float(np.concatenate(samples).mean()) if n else None), "ci": ci,
               "verdict": ci_verdict(ci, 0.5, "%50'den yüksek", "%50'den düşük") if ci else "veri yetersiz"}
        if p in ("forecast", "explain"):
            for base in ("hep_yukari", "dunku_yon"):
                edges = [paired_edge(df, p, base) for df in per_asset.values()]
                ecount = sum(len(e) for e in edges)
                eci = bootstrap_pooled_mean_ci(edges, n_boot=n_boot) if ecount >= MIN_OBSERVATIONS else None
                row[f"edge_{base}"] = eci
                row[f"edge_{base}_verdict"] = ci_verdict(eci, 0.0, "daha iyi", "daha kötü") if eci else "veri yetersiz"
        out[p] = row
    return out


def naive_on_same_days(per_asset: dict[str, pd.DataFrame], predictor: str) -> float | None:
    """'Hep yukarı' saf tahmininin, tahmincinin tahmin verdiği günlerdeki isabeti (adil karşılaştırma)."""
    samples = []
    for df in per_asset.values():
        r = df[df["ret1"] != 0]
        if predictor == "forecast":
            r = r[r["drift"].notna() & (r["drift"] != 0)]
        elif predictor == "explain":
            r = r[r["decision"].isin(["AL", "SAT"])]
        samples.append((r["ret1"] > 0).to_numpy(float))
    pooled = np.concatenate(samples) if samples else np.array([])
    return float(pooled.mean()) if len(pooled) else None


def summary_json(per_asset: dict[str, pd.DataFrame], skipped: list[tuple[str, str]], report_date: str,
                 step: int = 1, unfinished: list[str] | None = None, n_boot: int = 2000) -> dict:
    """Makine okunur özet (anahtarlar İngilizce, metinler Türkçe); markdown raporuyla aynı hesaplardan üretilir."""
    table = accuracy_table(per_asset, n_boot)
    dates = [d for df in per_asset.values() if len(df) for d in (df["date"].min(), df["date"].max())]

    def pct(x):
        return None if x is None else round(float(x) * 100, 2)

    models = {}
    for p in PREDICTORS:
        row = table[p]
        ci = row["ci"]
        entry = {"label": PREDICTORS[p], "observations": row["n"], "accuracy_pct": pct(row["accuracy"]),
                 "ci_low": pct(ci[1]) if ci else None, "ci_high": pct(ci[2]) if ci else None, "verdict": row["verdict"]}
        if p in ("forecast", "explain"):
            entry["naive_accuracy_pct"] = pct(naive_on_same_days(per_asset, p))
            edge = row.get("edge_hep_yukari")
            entry["edge_vs_naive_pct_points"] = pct(edge[0]) if edge else None
            entry["edge_vs_naive_ci"] = [pct(edge[1]), pct(edge[2])] if edge else None
            entry["edge_vs_naive_verdict"] = row.get("edge_hep_yukari_verdict")
        models[p] = entry
    return {
        "kind": "ai_dogruluk",
        "generated_at": report_date,
        "data_period": {"start": _iso(min(dates)) if dates else None, "end": _iso(max(dates)) if dates else None},
        "step_days": step,
        "naive_baseline": "Saf: hep yukarı",
        "models": models,
        "skipped": [{"symbol": sym, "reason": why} for sym, why in skipped],
        "unfinished": list(unfinished or []),
    }


def _iso(value) -> str:
    return value.date().isoformat() if hasattr(value, "date") else str(value)[:10]


def decision_returns(per_asset: dict[str, pd.DataFrame], n_boot: int = 2000) -> dict[tuple[str, str], dict]:
    """(karar, ufuk) → ertesi 1/5 günlük ortalama getiri (%) ve güven aralığı; 'TÜMÜ' koşulsuz karşılaştırmadır."""
    out: dict[tuple[str, str], dict] = {}
    for decision in ("AL", "TUT", "SAT", "TÜMÜ"):
        for horizon in ("ret1", "ret5"):
            samples = []
            for df in per_asset.values():
                sel = df if decision == "TÜMÜ" else df[df["decision"] == decision]
                samples.append(sel[horizon].dropna().to_numpy(float) * 100)
            n = int(sum(len(x) for x in samples))
            ci = bootstrap_pooled_mean_ci(samples, n_boot=n_boot) if n >= MIN_OBSERVATIONS else None
            out[(decision, horizon)] = {"n": n, "mean": ci[0] if ci else None, "ci": ci,
                                        "verdict": ci_verdict(ci, 0.0, "pozitif", "negatif") if ci else "veri yetersiz"}
    return out


def interpretation(overall: dict[str, dict], by_group: dict[str, dict[str, dict]], dec: dict) -> str:
    """Tek paragraflık, abartısız yorum (saf)."""
    parts = []
    for p in ("forecast", "explain"):
        row = overall.get(p, {})
        if not row.get("ci"):
            parts.append(f"{PREDICTORS[p]}: ölçüm için yeterli gözlem yok")
            continue
        parts.append(
            f"{PREDICTORS[p]} yön doğruluğu {_pct(row['accuracy'])} (%95 GA {_pct(row['ci'][1])}–{_pct(row['ci'][2])}; "
            f"{row['verdict'] if row['verdict'] != 'ayırt edilemez' else '%50 ile ayırt edilemez'}); "
            f"'hep yukarı'ya göre {row['edge_hep_yukari_verdict']}, 'dünkü yön'e göre {row['edge_dunku_yon_verdict']}")
        groups_sig = [g for g, t in by_group.items() if t.get(p, {}).get("ci") and t[p]["verdict"] != "ayırt edilemez"]
        if groups_sig:
            parts[-1] += (f"; %50'den ayrışan gruplar: {', '.join(f'{g} ({by_group[g][p]['verdict']})' for g in groups_sig)} "
                          f"— {len(by_group)} grup × 2 model içinde tek tük anlamlı sonuç çoklu karşılaştırmada şansla da "
                          "beklenebilir; bağımsız bir dönemde doğrulanmadan bulgu sayılmamalıdır")
    al, sat = dec.get(("AL", "ret5"), {}), dec.get(("SAT", "ret5"), {})
    if al.get("ci") and sat.get("ci"):
        overlap = not (al["ci"][1] > sat["ci"][2] or sat["ci"][1] > al["ci"][2])
        parts.append(f"AL sonrası 5 günlük ortalama getiri %{_ret(al['mean'])}, SAT sonrası %{_ret(sat['mean'])}"
                     + ("; güven aralıkları örtüştüğünden kararların getiriyi ayırdığı söylenemez" if overlap
                        else "; güven aralıkları örtüşmüyor"))
    return ("; ".join(parts) + ". Güven aralığı %50'yi (ya da 0'ı) içeren her fark şansla açıklanabilir. "
            "Haber duygusu etkeni ölçülmedi; tek bir 2 yıllık dönem geleceğe dair kanıt değildir.")


# --------------------------------------------------------------------------- rapor
def _pct(x: float | None, digits: int = 1) -> str:
    return "—" if x is None else f"%{x * 100:.{digits}f}".replace(".", ",")


def _ci_pct(ci) -> str:
    return "—" if not ci else f"[{_pct(ci[1])}; {_pct(ci[2])}]"


def _edge(ci) -> str:
    return "—" if not ci else f"{ci[0] * 100:+.1f} [{ci[1] * 100:+.1f}; {ci[2] * 100:+.1f}]".replace(".", ",")


def _ret(x: float | None) -> str:
    return "—" if x is None else f"{x:+.3f}".replace(".", ",")


def _acc_rows(table: dict[str, dict]) -> list[str]:
    rows = []
    for p, label in PREDICTORS.items():
        r = table.get(p, {})
        edges = (f"{_edge(r.get('edge_hep_yukari'))} ({r.get('edge_hep_yukari_verdict', '—')}) | "
                 f"{_edge(r.get('edge_dunku_yon'))} ({r.get('edge_dunku_yon_verdict', '—')})") if p in ("forecast", "explain") else "— | —"
        rows.append(f"| {label} | {r.get('n', 0)} | {_pct(r.get('accuracy'))} | {_ci_pct(r.get('ci'))} | "
                    f"{r.get('verdict', '—')} | {edges} |")
    return rows


ACC_HEADER = ["| Tahminci | Gözlem | Yön doğruluğu | %95 GA | %50'ye göre | Hep yukarı'ya göre fark (puan) [GA] | "
              "Dünkü yön'e göre fark (puan) [GA] |", "|---|---|---|---|---|---|---|"]


def render_markdown(per_asset: dict[str, pd.DataFrame], groups: dict[str, str], skipped: list[tuple[str, str]],
                    report_date: str, step: int, unfinished: list[str] | None = None, n_boot: int = 2000) -> str:
    overall = accuracy_table(per_asset, n_boot)
    group_names = [g for g in ASSET_GROUPS if any(groups.get(s) == g for s in per_asset)]
    by_group = {g: accuracy_table({s: d for s, d in per_asset.items() if groups.get(s) == g}, n_boot) for g in group_names}
    dec = decision_returns(per_asset, n_boot)
    lines = [
        f"# AI tahmin doğruluk karnesi — {report_date}",
        "",
        "Araştırma çıktısıdır; yatırım tavsiyesi değildir. Geçmiş performans gelecekteki getiriyi garanti etmez.",
        "",
        "## Yöntem",
        f"- Varlıklar `toplu_backtest.ASSET_GROUPS` ile aynıdır (önceden sabit, {sum(len(v) for v in ASSET_GROUPS.values())} varlık). "
        f"Veri yalnızca `market_data.get_history(sembol, '{HISTORY_PERIOD}', '1d')` üzerinden alınır. Değerlendirme son {EVAL_YEARS} yıldır.",
        "- **Walk-forward:** her değerlendirme gününde modele yalnızca o güne kadarki (o gün dahil) veri verilir. "
        f"`forecast` üründeki gibi son {FORECAST_WINDOW_YEARS} yıllık, `explain_decision` son {EXPLAIN_WINDOW_YEARS} yıllık pencereyle çağrılır.",
        f"- Örnekleme adımı: **her {step} günde bir**" + (" (her gün)." if step == 1 else " (hesaplama süresi nedeniyle)."),
        "- Tahmin modeli yönü: `daily_drift` işareti (deterministik; Monte Carlo simülasyon sayısı sonucu değiştirmez). "
        "Karar modeli yönü: AL = yukarı, SAT = aşağı; TUT günleri yön doğruluğuna katılmaz.",
        "- **Haber duygusu etkeni ölçülmedi:** geçmiş tarihli haber arşivi yok. Karar, üründeki haber etkeni olmadan hesaplanmıştır.",
        "- Gerçek yön: kapanış(t) → kapanış(t+1); getirisi tam 0 olan günler hariç. 5 günlük getiri: kapanış(t) → kapanış(t+5).",
        "- Güven aralıkları (GA): varlıklar ve ~1 aylık 24 ortak zaman bloğu yeniden örneklenerek hesaplanan bootstrap. "
        "2000 tekrar, sabit seed. Örtüşen 5 günlük getiriler ve varlıklar arası bağımlılık böylece hesaba katılır. "
        "GA %50'yi (farklarda 0'ı) içeriyorsa sonuç **ayırt edilemez** sayılır.",
        "",
        "## Yön doğruluğu (tüm varlıklar)",
        *ACC_HEADER, *_acc_rows(overall),
        "",
        "## Kararların ertesi getirisi (karar modeli)",
        "| Karar | Gözlem (1 gün) | Ort. 1 günlük getiri (%) | %95 GA | Ort. 5 günlük getiri (%) | %95 GA | 5 günlükte 0'a göre |",
        "|---|---|---|---|---|---|---|",
        *[f"| {d} | {dec[(d, 'ret1')]['n']} | {_ret(dec[(d, 'ret1')]['mean'])} | "
          f"{'—' if not dec[(d, 'ret1')]['ci'] else '[' + _ret(dec[(d, 'ret1')]['ci'][1]) + '; ' + _ret(dec[(d, 'ret1')]['ci'][2]) + ']'} | "
          f"{_ret(dec[(d, 'ret5')]['mean'])} | "
          f"{'—' if not dec[(d, 'ret5')]['ci'] else '[' + _ret(dec[(d, 'ret5')]['ci'][1]) + '; ' + _ret(dec[(d, 'ret5')]['ci'][2]) + ']'} | "
          f"{dec[(d, 'ret5')]['verdict']} |" for d in ("AL", "TUT", "SAT", "TÜMÜ")],
        "",
        "'TÜMÜ' satırı karardan bağımsız koşulsuz ortalamadır. AL'ın değeri, bu satırdan anlamlı biçimde yüksek olmasına bağlıdır.",
        "",
        "## Varlık grubuna göre yön doğruluğu",
    ]
    for g in group_names:
        lines += [f"### {g} ({sum(1 for s in per_asset if groups.get(s) == g)} varlık)", *ACC_HEADER, *_acc_rows(by_group[g]), ""]
    lines += ["## Atlananlar", *([f"- {s}: atlandı ({r})" for s, r in skipped] or ["- Yok."])]
    if unfinished:
        lines += ["", "## Süre aşımı — KISMİ SONUÇ",
                  f"Süre bütçesi doldu; işlenemeyen ya da yarıda kalan varlıklar (kalınan yer ilk sıradaki): {', '.join(unfinished)}."]
    lines += ["", "## Yorum", interpretation(overall, by_group, dec), ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- çalıştırma (ağ yalnızca market_data üzerinden)
def collect(fetch=None, fetch_usdtry=None, currency_of=None, step: int = 1, time_budget_s: float | None = None,
            clock=time.monotonic):
    if fetch is None:
        from backend.services import market_data

        def fetch(symbol: str) -> pd.DataFrame:
            return market_data.get_history(symbol, HISTORY_PERIOD, "1d")

        def fetch_usdtry() -> pd.Series:
            return market_data.get_history("USDTRY=X", HISTORY_PERIOD, "1d")["Close"]

        def currency_of(symbol: str, df: pd.DataFrame) -> str:
            return market_data.resolve_currency(symbol, df)

    deadline = None if time_budget_s is None else clock() + time_budget_s
    per_asset: dict[str, pd.DataFrame] = {}
    groups: dict[str, str] = {}
    skipped: list[tuple[str, str]] = []
    usdtry_cache: list[pd.Series | None] = []
    queue = [(g, s) for g, symbols in ASSET_GROUPS.items() for s in symbols]
    for pos, (group, symbol) in enumerate(queue):
        if deadline is not None and clock() > deadline:
            return per_asset, groups, skipped, [s for _, s in queue[pos:]]
        try:
            df = fetch(symbol).sort_index()
        except Exception as exc:
            skipped.append((symbol, f"veri alınamadı: {exc}"))
            continue
        if df.empty or df.index[0] > df.index[-1] - pd.DateOffset(years=EVAL_YEARS + EXPLAIN_WINDOW_YEARS):
            skipped.append((symbol, f"yetersiz geçmiş veri ({len(df)} mum)"))
            continue
        currency = currency_of(symbol, df) if currency_of else "USD"
        usdtry = None
        if currency == "TRY":
            if not usdtry_cache:
                try:
                    usdtry_cache.append(fetch_usdtry() if fetch_usdtry else None)
                except Exception:
                    usdtry_cache.append(None)
            usdtry = usdtry_cache[0]
        start = int(df.index.searchsorted(df.index[-1] - pd.DateOffset(years=EVAL_YEARS), side="right"))
        records = walk_forward(df, start, usdtry, currency, step, deadline, clock)
        expected = len(range(start, len(df) - 1, step))
        per_asset[symbol], groups[symbol] = records, group
        if len(records) < expected:  # süre bu varlığın ortasında doldu
            return per_asset, groups, skipped, [f"{symbol} ({len(records)}/{expected} gün)"] + [s for _, s in queue[pos + 1:]]
    return per_asset, groups, skipped, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mevcut AI tahmin/karar modelinin walk-forward doğruluk karnesi.")
    parser.add_argument("--out", type=Path, default=ROOT / "reports")
    parser.add_argument("--step", type=int, default=1, help="Kaç günde bir değerlendirileceği (1 = her gün)")
    parser.add_argument("--time-budget", type=float, default=DEFAULT_TIME_BUDGET_S, help="Saniye; aşılırsa kısmi rapor")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    per_asset, groups, skipped, unfinished = collect(step=args.step, time_budget_s=args.time_budget)
    today = date.today().isoformat()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"ai_dogruluk_{today}.md"
    path.write_text(render_markdown(per_asset, groups, skipped, today, args.step, unfinished), encoding="utf-8")
    json_path = args.out / f"ai_dogruluk_{today}.json"
    json_path.write_text(json.dumps(summary_json(per_asset, skipped, today, args.step, unfinished), ensure_ascii=False,
                                    indent=2), encoding="utf-8")
    overall = accuracy_table(per_asset)
    for p, label in PREDICTORS.items():
        r = overall[p]
        print(f"{label:<55} n={r['n']:>6}  doğruluk={_pct(r['accuracy'])}  GA={_ci_pct(r['ci'])}  {r['verdict']}")
    if skipped:
        print("Atlananlar: " + ", ".join(f"{s} ({r})" for s, r in skipped))
    if unfinished:
        print(f"SÜRE AŞIMI: kısmi sonuç; kalınan yer: {', '.join(unfinished)}")
    print(f"\nRapor: {path}\nÖzet (JSON): {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
