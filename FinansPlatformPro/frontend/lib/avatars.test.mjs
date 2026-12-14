// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  AVATARS, GENERATED_STYLES, encodeGeneratedAvatar, findAvatar, normalizeSeed, parseGeneratedAvatar, randomSeed,
} from "./avatars.ts";

test("mevcut 24 avatar korunur", () => {
  assert.equal(AVATARS.length, 24);
  assert.equal(findAvatar("marvel-1")?.id, "marvel-1");
});

test("altı çizim stili var ve her birinin lisansı CC0 1.0 ya da CC BY 4.0", () => {
  assert.equal(GENERATED_STYLES.length, 6);
  for (const s of GENERATED_STYLES) {
    assert.ok(["CC0 1.0", "CC BY 4.0"].includes(s.license), s.key);
    assert.equal(s.attributionRequired, s.license === "CC BY 4.0");
    assert.ok(s.designer && s.source && s.sourceUrl.startsWith("https://") && s.licenseUrl.startsWith("https://"));
  }
});

test("kodlama ve çözme birbirinin tersidir (Türkçe karakter ve iki nokta dahil)", () => {
  const id = encodeGeneratedAvatar("micah", "Çağrı: Şahin");
  assert.ok(id.startsWith("db:micah:"));
  assert.deepEqual(parseGeneratedAvatar(id), { style: "micah", seed: "Çağrı: Şahin" });
});

test("geçersiz stil ya da boş tohum kaydedilmez", () => {
  assert.equal(encodeGeneratedAvatar("avataaars", "x"), null);
  assert.equal(encodeGeneratedAvatar("lorelei", "   "), null);
});

test("bozuk ya da yabancı kimlikler üretilmiş avatar sayılmaz", () => {
  for (const id of [null, "marvel-1", "db:", "db:lorelei", "db::x", "db:bilinmeyen:x", "db:lorelei:%E0%A4%A", "db:lorelei:"]) {
    assert.equal(parseGeneratedAvatar(id), null, String(id));
  }
});

test("tohum kırpılır, kontrol karakterleri silinir ve 40 karakterle sınırlanır", () => {
  assert.equal(normalizeSeed("  a\u0000b\n  "), "ab");
  assert.equal(normalizeSeed("x".repeat(60)).length, 40);
});

test("rastgele tohum Türkçe sıfat + isim + sayı biçimindedir ve sabit rastgelelikte tekrarlanır", () => {
  const fixed = () => 0;
  assert.equal(randomSeed(fixed), "Cesur Kartal 0");
  assert.match(randomSeed(), /^\S+ \S+ \d{1,2}$/);
});
