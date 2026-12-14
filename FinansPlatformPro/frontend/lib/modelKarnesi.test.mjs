// Ağa çıkmayan birim testi: Model Karnesi yardımcıları.
import { test } from "node:test";
import assert from "node:assert/strict";
import { axisFor, ciRelation, pctText, pointsText, position, pValueText, summarizeScorecard, VAR_NOT_MEASURED, varMeasuredNote, varSummaryLine } from "./modelKarnesi.ts";

const dm = (label, acc, lo, hi) => ({ name: label, label, observations: 100, accuracy_pct: acc, ci_low: lo, ci_high: hi, naive_accuracy_pct: 50, verdict: "" });
const vl = (conf, obs, verdict, exp = 5) => ({
  confidence_pct: conf, expected_violation_pct: exp, observed_violation_pct: obs, observations: 480, kupiec_p: 0.01,
  baseline_historical_violation_pct: 8, baseline_ewma_violation_pct: 7, verdict,
});
const st = (label, med, lo, hi) => ({ name: label, label, median_diff_pct_points: med, ci_low: lo, ci_high: hi, verdict: "" });

test("yüzde ve puan biçimleri Türkçe ve U+2212 eksi işaretli", () => {
  assert.equal(pctText(49.94), "%49,9");
  assert.equal(pctText(-3.25), "−%3,3");
  assert.equal(pctText(null), "—");
  assert.equal(pointsText(-19.24), "−19,2 puan");
  assert.equal(pointsText(3.72), "+3,7 puan");
  assert.equal(pointsText(0.01), "0,0 puan");
});

test("güven aralığı referansı içeriyorsa ayırt edilemez", () => {
  assert.equal(ciRelation(48.5, 51.3, 50), "ayirt_edilemez");
  assert.equal(ciRelation(52.2, 59.4, 50), "ustunde");
  assert.equal(ciRelation(-9, -1, 0), "altinda");
  assert.equal(ciRelation(null, 3, 0), "veri_yok");
});

test("eksen referansı ve tüm değerleri kapsar; konum 0–100 aralığında", () => {
  const ax = axisFor([48.5, 51.3, 53.9], 50, { floor: 0, ceil: 100 });
  assert.ok(ax.min <= 48.5 && ax.max >= 53.9);
  const sym = axisFor([-59.6, 15.9], 0, { symmetric: true });
  assert.equal(sym.max, -sym.min);
  assert.equal(position(50, { min: 40, max: 60 }), 50);
  assert.equal(position(999, { min: 40, max: 60 }), 100);
});

test("özet sayıları JSON'dan türetir; hepsi ayırt edilemezse uyarı tonu", () => {
  const s = summarizeScorecard({
    direction_models: [dm("A", 49.9, 48.5, 51.3), dm("B", 51.3, 48.6, 53.9)],
    strategies: [st("E", -19.2, -59.6, 15.9), st("R", 3.7, -63, 30)],
    var_levels: [],
  });
  assert.equal(s.tone, "uyari");
  assert.match(s.lines[0], /%49,9–%51,3 isabetle ölçüldü; bu oran yazı-turadan \(%50\) ayırt edilemiyor/);
  assert.match(s.lines[1], /Sınanan 2 stratejinin hiçbiri/);
  assert.equal(s.lines.at(-1), "Risk (VaR) doğruluğu henüz ölçülmedi.");
  assert.ok(VAR_NOT_MEASURED.startsWith("Risk doğruluğu henüz ölçülmedi"));
});

test("anlamlı sonuç varsa adıyla belirtilir ve sayı sabit yazılmaz", () => {
  const s = summarizeScorecard({
    direction_models: [dm("Kripto sinyali", 55.5, 52.2, 59.4)],
    strategies: [st("İyi", 5, 1, 9), st("Kötü", -5, -9, -1)],
    var_levels: [vl(95, 5.2, "Hedefe uygun")],
  });
  assert.equal(s.tone, "notr");
  assert.match(s.lines[0], /%55,5 isabetle.*Kripto sinyali/);
  assert.ok(s.lines.some((l) => l.includes("geçen strateji: İyi")));
  assert.ok(s.lines.some((l) => l.includes("gerisinde kalan strateji: Kötü")));
  assert.match(s.lines.at(-1), /^Risk \(VaR\) ölçümünde .*%95 düzeyinde %5,2 \(beklenen %5,0\) oranında aştı: hedefe uygun\.$/);
});

test("VaR riski az gösteriyorsa özet bunu açıkça söyler ve ton uyarıdır", () => {
  const levels = [vl(95, 10.83, "Riski olduğundan az gösteriyor"), vl(99, 4.38, "Riski olduğundan az gösteriyor", 1)];
  assert.equal(varSummaryLine(levels),
    "Risk (VaR) ölçümünde gerçekleşen kayıp modelin sınırını %95 düzeyinde %10,8 (beklenen %5,0) ve %99 düzeyinde %4,4 (beklenen %1,0) oranında aştı: model riski olduğundan az gösteriyor.");
  const s = summarizeScorecard({ direction_models: [dm("K", 55.5, 52.2, 59.4)], strategies: [], var_levels: levels });
  assert.equal(s.tone, "uyari");
  assert.match(varSummaryLine([vl(95, 5, "Hedefe uygun"), vl(99, 3, "Riski olduğundan az gösteriyor", 1)]), /%95: hedefe uygun; %99: model riski olduğundan az gösteriyor/);
  assert.equal(varSummaryLine([]), "Risk (VaR) doğruluğu henüz ölçülmedi.");
});

test("terminal notu %95 ölçümünden türer; ölçüm yoksa null", () => {
  assert.equal(varMeasuredNote([vl(95, 10.83, "Riski olduğundan az gösteriyor")]),
    "geçmiş ölçümde bu model riski olduğundan düşük gösterdi: kayıp bu sınırı %10,8 oranında aştı, beklenen %5,0");
  assert.match(varMeasuredNote([vl(95, 1, "Riski olduğundan fazla gösteriyor")]), /riski olduğundan yüksek gösterdi/);
  assert.match(varMeasuredNote([vl(95, 5.1, "Hedefe uygun")]), /hedefle uyumluydu/);
  assert.equal(varMeasuredNote([]), null);
  assert.equal(varMeasuredNote(undefined), null);
  assert.equal(varMeasuredNote([vl(99, 4, "Riski olduğundan az gösteriyor", 1)]), null);
});

test("Kupiec p biçimi", () => {
  assert.equal(pValueText(0), "<0,0001");
  assert.equal(pValueText(0.0305), "0,0305");
  assert.equal(pValueText(0.5), "0,50");
  assert.equal(pValueText(null), "—");
});
