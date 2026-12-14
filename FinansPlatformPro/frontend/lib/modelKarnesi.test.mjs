// Ağa çıkmayan birim testi: Model Karnesi yardımcıları.
import { test } from "node:test";
import assert from "node:assert/strict";
import { axisFor, ciRelation, pctText, pointsText, position, summarizeScorecard, VAR_NOT_MEASURED } from "./modelKarnesi.ts";

const dm = (label, acc, lo, hi) => ({ name: label, label, observations: 100, accuracy_pct: acc, ci_low: lo, ci_high: hi, naive_accuracy_pct: 50, verdict: "" });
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
    var_levels: [{ label: "x" }],
  });
  assert.equal(s.tone, "notr");
  assert.match(s.lines[0], /%55,5 isabetle.*Kripto sinyali/);
  assert.ok(s.lines.some((l) => l.includes("geçen strateji: İyi")));
  assert.ok(s.lines.some((l) => l.includes("gerisinde kalan strateji: Kötü")));
  assert.equal(s.lines.at(-1), "Risk (VaR) ölçümü aşağıdaki kartta.");
});
