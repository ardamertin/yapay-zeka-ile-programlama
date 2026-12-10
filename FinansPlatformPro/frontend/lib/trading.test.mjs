// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import { dailyLossUsage, isStaleData } from "./trading.ts";

test("kârlı günlerde kullanım oranı sıfırdır", () => {
  assert.deepEqual(dailyLossUsage(1500, 10000), { usedTry: 0, usedPct: 0 });
});

test("zarar limitin bir kısmını kullanıyorsa oran ve tutar doğru hesaplanır", () => {
  const v = dailyLossUsage(-2500, 10000);
  assert.equal(v.usedTry, 2500);
  assert.equal(v.usedPct, 25);
});

test("zarar limiti aştıysa oran %100'de sabitlenir", () => {
  assert.equal(dailyLossUsage(-15000, 10000).usedPct, 100);
});

test("limit tanımsız veya sıfırsa oran sıfır döner (bölme hatası olmaz)", () => {
  assert.equal(dailyLossUsage(-5000, 0).usedPct, 0);
  assert.equal(dailyLossUsage(-5000, null).usedPct, 0);
  assert.equal(dailyLossUsage(-5000, undefined).usedPct, 0);
});

test("pnl tanımsızsa zarar yok kabul edilir", () => {
  assert.deepEqual(dailyLossUsage(null, 10000), { usedTry: 0, usedPct: 0 });
  assert.deepEqual(dailyLossUsage(undefined, 10000), { usedTry: 0, usedPct: 0 });
});

test("hata varken eski veri gösteriliyorsa eski kabul edilir", () => {
  assert.equal(isStaleData("hata", { foo: "bar" }), true);
});

test("hata yoksa veri eski kabul edilmez", () => {
  assert.equal(isStaleData(null, { foo: "bar" }), false);
});

test("hata var ama hiç veri yoksa eski kabul edilmez (gösterilecek eski bilgi yok)", () => {
  assert.equal(isStaleData("hata", null), false);
});
