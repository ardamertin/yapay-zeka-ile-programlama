"""Model Karnesi dosyasını (backend/data/model_karnesi.json) araştırma betiklerinin JSON özetlerinden üretir.

Kaynaklar: scripts/toplu_backtest.py, scripts/ai_dogruluk.py ve scripts/var_dogruluk.py'nin reports/ altına yazdığı
en güncel *_YYYY-MM-DD.json özetleri. Hiçbir sayı elle girilmez; markdown raporları ayrıştırılmaz.
VaR özeti yoksa `var_levels` boş listedir ve karne bunu "henüz ölçülmedi" diye belirtir.

Kullanım:  .venv/Scripts/python -m scripts.model_karnesi_olustur
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "backend" / "data" / "model_karnesi.json"
MAX_BYTES = 30 * 1024

DIRECTION_LABELS = {
    "forecast": "Fiyat yönü modeli (Monte Carlo sürüklenmesi)",
    "explain": "AL/SAT sinyal modeli (TUT günleri hariç)",
}
STRATEGY_LABELS = {
    "ema_bollinger": "EMA9/EMA21 kesişimi + Bollinger",
    "sma200_trend": "200 günlük ortalama trendi",
    "rsi_reversion": "RSI dönüş stratejisi",
}
DIRECTION_VERDICTS = {
    "ayırt edilemez": "Yazı-turadan (%50) ayırt edilemez",
    "%50'den yüksek": "%50'den anlamlı biçimde yüksek",
    "%50'den düşük": "%50'den anlamlı biçimde düşük",
    "veri yetersiz": "Veri yetersiz",
}
NAIVE_VERDICTS = {
    "ayırt edilemez": "saf tahminden ayırt edilemez",
    "daha iyi": "saf tahminden anlamlı biçimde iyi",
    "daha kötü": "saf tahminden anlamlı biçimde kötü",
    "veri yetersiz": "saf tahminle karşılaştırma için veri yetersiz",
}
STRATEGY_VERDICTS = {
    "ayırt edilemez": "Al-tut'tan ayırt edilemez",
    "al-tut'u geçti": "Al-tut'u anlamlı biçimde geçti",
    "al-tut'un gerisinde": "Al-tut'un anlamlı biçimde gerisinde",
    "veri yok": "Veri yok",
}
VAR_VERDICTS = {"Hedefe uygun", "Riski olduğundan az gösteriyor", "Riski olduğundan fazla gösteriyor", "Veri yetersiz"}
STRATEGY_SCENARIO = "faizsiz"  # karne nakit getirisi varsayımı içermeyen (yanlılığı daha az) senaryoyu kullanır


def latest_summary(reports: Path, kind: str) -> Path:
    files = sorted(reports.glob(f"{kind}_????-??-??.json"))
    if not files:
        raise FileNotFoundError(f"{reports} altında {kind}_*.json özeti yok; önce scripts.{kind} betiğini çalıştırın.")
    return files[-1]


def _span(*periods: dict) -> dict:
    starts = [p["start"] for p in periods if p and p.get("start")]
    ends = [p["end"] for p in periods if p and p.get("end")]
    return {"start": min(starts) if starts else None, "end": max(ends) if ends else None}


def direction_models(ai: dict) -> list[dict]:
    out = []
    for name, label in DIRECTION_LABELS.items():
        m = ai["models"].get(name)
        if not m:
            continue
        verdict = DIRECTION_VERDICTS.get(m["verdict"], m["verdict"])
        naive = m.get("edge_vs_naive_verdict")
        if naive:
            verdict += "; " + NAIVE_VERDICTS.get(naive, naive)
        out.append({
            "name": name, "label": label, "observations": m["observations"], "accuracy_pct": m["accuracy_pct"],
            "ci_low": m["ci_low"], "ci_high": m["ci_high"], "naive_accuracy_pct": m.get("naive_accuracy_pct"),
            "verdict": verdict,
        })
    return out


def strategies(tb: dict) -> list[dict]:
    out = []
    for name, scenarios in tb["strategies"].items():
        st = scenarios.get(STRATEGY_SCENARIO, {}).get("overall")
        if not st:
            continue
        out.append({
            "name": name, "label": STRATEGY_LABELS.get(name, name),
            "median_diff_pct_points": st["median_diff_pct_points"], "ci_low": st["ci_low"], "ci_high": st["ci_high"],
            "verdict": STRATEGY_VERDICTS.get(st["verdict"], st["verdict"]),
        })
    return out


def var_levels(var: dict | None) -> list[dict]:
    """VaR özetinden karne kayıtları: modelin ihlal oranı, beklenen oran ve aynı günlerdeki iki taban."""
    if not var:
        return []
    out = []
    for level, methods in sorted(var["overall"].items(), key=lambda kv: int(kv[0])):
        m = methods["model"]
        if m["verdict"] not in VAR_VERDICTS:
            raise ValueError(f"Beklenmeyen VaR kararı: {m['verdict']}")
        out.append({
            "confidence_pct": int(level),
            "expected_violation_pct": m["expected_violation_pct"],
            "observed_violation_pct": m["observed_violation_pct"],
            "observations": m["observations"],
            "kupiec_p": m["kupiec_p"],
            "baseline_historical_violation_pct": methods["tarihsel"]["observed_violation_pct"],
            "baseline_ewma_violation_pct": methods["ewma"]["observed_violation_pct"],
            "verdict": m["verdict"],
        })
    return out


def _pct_tr(x: float | None) -> str:
    return "—" if x is None else f"%{x:.1f}".replace(".", ",")


def var_notes(var: dict) -> list[str]:
    h = var["horizon_days"]
    levels = sorted(var["overall"], key=int)
    n = var["overall"][levels[0]]["model"]["observations"]
    first = levels[0]
    groups = ", ".join(f"{g} {_pct_tr(b['levels'][first]['model']['observed_violation_pct'])} ({b['levels'][first]['model']['observations']} gözlem)"
                       for g, b in var.get("by_group", {}).items())
    items = [
        f"Risk (VaR): ürünün Monte Carlo modelinin {h} günlük VaR'ı her değerlendirme gününde yalnızca o güne kadarki veriyle "
        f"hesaplandı; ihlal, gerçekleşen {h} günlük getirinin −VaR'ın altında kalmasıdır. Değerlendirme günleri {h} gün "
        f"arayla seçildi: pencereler çakışmaz (çakışma ihlalleri yapay olarak kümeler). Bu yüzden gözlem sayısı küçüktür "
        f"({_thousands(n)} gözlem); ayrıca örnek seyreltmesi yapılmadı.",
        "%99 VaR ürün ekranında gösterilmez; modelin aynı simülasyon dağılımının %1'lik dilimidir. Tabanlar aynı günlerde "
        "hesaplandı: tarihsel simülasyon (son 250 gün) ve RiskMetrics EWMA (λ=0,94, normal dağılım). Karar Kupiec testine "
        "göredir: p ≥ 0,05 ise 'Hedefe uygun'.",
        "VaR testlerinde varlıklar havuzlandı. Ortak piyasa şokları ihlalleri varlıklar arasında ilişkilendirdiğinden "
        "p-değerleri olduğundan küçük (sonuç olduğundan kesin) görünebilir.",
    ]
    if groups:
        items.append(f"%{first} VaR'da modelin gruplara göre ihlal oranı (beklenen %{100 - int(first)}): {groups}. "
                     "Küçük gruplarda gözlem azdır; grup sonuçları tek başına bulgu sayılmamalıdır.")
    return items


def _thousands(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def notes(tb: dict, ai: dict, var: dict | None = None) -> list[str]:
    assets = max((sc["overall"]["assets"] for s in tb["strategies"].values() for sc in s.values()), default=0)
    observations = max((m["observations"] for m in ai["models"].values()), default=0)
    n_tests = len(DIRECTION_LABELS) + len(tb["strategies"])
    skipped = sorted({s["symbol"] for s in tb.get("skipped", []) + ai.get("skipped", []) + (var or {}).get("skipped", [])})
    var_tests = (f" Risk (VaR) ayrıca {len(var['overall'])} güven düzeyinde 3 yöntemle (model ve 2 taban) ve "
                 f"{len(var.get('by_group', {}))} grupta karşılaştırıldı.") if var else ""
    step = ai.get("step_days", 1)
    items = [
        f"Örneklem küçüktür: {assets} varlık ve yaklaşık 2 yıllık tek bir dönem ölçüldü (yön tahmininde "
        f"{_thousands(observations)} gözlem{', her ' + str(step) + ' günde bir' if step > 1 else ''}). Güven aralıkları bu yüzden geniştir.",
        "Yön tahmini, her gün yalnızca o güne kadarki veriyle (walk-forward) üretilip ertesi günün gerçek yönüyle "
        "karşılaştırıldı. Saf tahmin, aynı günlerde 'fiyat hep yükselir' demektir.",
        "Strateji sonuçları, strateji getirisinden aynı dönemdeki al-tut getirisinin çıkarılmasıyla bulunan farkın "
        "varlıklar arasındaki medyanıdır (yüzde puan); komisyon ve kayma dahildir, nakit faiz getirisi dahil değildir.",
        "Güven aralıkları varlıklar ve zaman blokları yeniden örneklenerek (bootstrap, %95, sabit tohum) hesaplandı; "
        "aralık referansı (%50 ya da 0) içeriyorsa sonuç 'ayırt edilemez' sayıldı.",
        f"Çoklu karşılaştırma: bu karnede {n_tests} ayrı model ve strateji sınandı. Çok sayıda test yapıldığında tek "
        "tük 'anlamlı' görünen sonuçlar şansla da çıkabilir; bağımsız bir dönemde doğrulanmadan bulgu sayılmamalıdır." + var_tests,
        "Fiyatlar temettüye göre düzeltilmemiştir: al-tut getirisi temettüleri içermez. Bu, karşılaştırmayı "
        "stratejiler lehine çarpıtabilir.",
        "Haber duygusu etkeni geçmişe dönük ölçülemediği için AL/SAT sinyal modeli haber etkeni olmadan ölçüldü.",
        *(var_notes(var) if var else ["Risk (VaR) doğruluğu henüz ölçülmedi; ayrı bir çalışmada ölçülüp bu karneye eklenecek."]),
        "Geçmiş veride ölçülen isabet geleceği garanti etmez. Bu karne yatırım tavsiyesi değildir.",
    ]
    if skipped:
        items.insert(1, f"Verisi alınamayan varlıklar ölçüme katılmadı: {', '.join(skipped)}.")
    if tb.get("unfinished") or ai.get("unfinished") or (var or {}).get("unfinished"):
        items.insert(1, "Ölçümlerden en az biri süre sınırına takıldı; sonuçlar kısmidir.")
    return items


def build_scorecard(tb: dict, ai: dict, generated_at: str, var: dict | None = None) -> dict:
    """Saf fonksiyon: özetlerden karne şemasını üretir (anahtarlar İngilizce, metinler Türkçe)."""
    return {
        "generated_at": generated_at,
        "data_period": _span(tb.get("data_period"), ai.get("data_period"), (var or {}).get("data_period")),
        "direction_models": direction_models(ai),
        "strategies": strategies(tb),
        "var_levels": var_levels(var),
        "notes": notes(tb, ai, var),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Model Karnesi JSON dosyasını araştırma özetlerinden üretir.")
    parser.add_argument("--reports", type=Path, default=ROOT / "reports")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    tb_path, ai_path = latest_summary(args.reports, "toplu_backtest"), latest_summary(args.reports, "ai_dogruluk")
    tb = json.loads(tb_path.read_text(encoding="utf-8"))
    ai = json.loads(ai_path.read_text(encoding="utf-8"))
    try:
        var_path = latest_summary(args.reports, "var_dogruluk")
        var = json.loads(var_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        var_path, var = None, None
    card = build_scorecard(tb, ai, date.today().isoformat(), var)
    text = json.dumps(card, ensure_ascii=False, indent=2) + "\n"
    size = len(text.encode("utf-8"))
    if size > MAX_BYTES:
        print(f"HATA: karne {size} bayt; en fazla {MAX_BYTES} bayt olmalı.")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"Kaynaklar: {tb_path.name}, {ai_path.name}, {var_path.name if var_path else 'VaR özeti yok'}\nKarne: {args.out} ({size} bayt)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
