"""Model Karnesi dosyasını (backend/data/model_karnesi.json) araştırma betiklerinin JSON özetlerinden üretir.

Kaynaklar: scripts/toplu_backtest.py ve scripts/ai_dogruluk.py'nin reports/ altına yazdığı en güncel
*_YYYY-MM-DD.json özetleri. Hiçbir sayı elle girilmez; markdown raporları ayrıştırılmaz.
VaR (risk) doğruluğu henüz ölçülmediği için `var_levels` boş listedir.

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


def _thousands(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def notes(tb: dict, ai: dict) -> list[str]:
    assets = max((sc["overall"]["assets"] for s in tb["strategies"].values() for sc in s.values()), default=0)
    observations = max((m["observations"] for m in ai["models"].values()), default=0)
    n_tests = len(DIRECTION_LABELS) + len(tb["strategies"])
    skipped = sorted({s["symbol"] for s in tb.get("skipped", []) + ai.get("skipped", [])})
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
        "tük 'anlamlı' görünen sonuçlar şansla da çıkabilir; bağımsız bir dönemde doğrulanmadan bulgu sayılmamalıdır.",
        "Fiyatlar temettüye göre düzeltilmemiştir: al-tut getirisi temettüleri içermez. Bu, karşılaştırmayı "
        "stratejiler lehine çarpıtabilir.",
        "Haber duygusu etkeni geçmişe dönük ölçülemediği için AL/SAT sinyal modeli haber etkeni olmadan ölçüldü.",
        "Risk (VaR) doğruluğu henüz ölçülmedi; ayrı bir çalışmada ölçülüp bu karneye eklenecek.",
        "Geçmiş veride ölçülen isabet geleceği garanti etmez. Bu karne yatırım tavsiyesi değildir.",
    ]
    if skipped:
        items.insert(1, f"Verisi alınamayan varlıklar ölçüme katılmadı: {', '.join(skipped)}.")
    if tb.get("unfinished") or ai.get("unfinished"):
        items.insert(1, "Ölçümlerden en az biri süre sınırına takıldı; sonuçlar kısmidir.")
    return items


def build_scorecard(tb: dict, ai: dict, generated_at: str) -> dict:
    """Saf fonksiyon: iki özetten karne şemasını üretir (anahtarlar İngilizce, metinler Türkçe)."""
    return {
        "generated_at": generated_at,
        "data_period": _span(tb.get("data_period"), ai.get("data_period")),
        "direction_models": direction_models(ai),
        "strategies": strategies(tb),
        "var_levels": [],
        "notes": notes(tb, ai),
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
    card = build_scorecard(tb, ai, date.today().isoformat())
    text = json.dumps(card, ensure_ascii=False, indent=2) + "\n"
    size = len(text.encode("utf-8"))
    if size > MAX_BYTES:
        print(f"HATA: karne {size} bayt; en fazla {MAX_BYTES} bayt olmalı.")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"Kaynaklar: {tb_path.name}, {ai_path.name}\nKarne: {args.out} ({size} bayt)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
