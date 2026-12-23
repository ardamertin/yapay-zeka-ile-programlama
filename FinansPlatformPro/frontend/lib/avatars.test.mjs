// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import * as avatars from "./avatars.ts";
import { findGalleryAvatar } from "./avatarCatalog.ts";

const {
  GENERATED_STYLES, defaultGeneratedAvatar, encodeGeneratedAvatar, normalizeSeed, parseGeneratedAvatar, randomSeed,
} = avatars;

test("emoji avatar seti kaldırıldı", () => {
  assert.equal("AVATARS" in avatars, false);
  assert.equal("findAvatar" in avatars, false);
});

test("eski kayıtlı kimlik (ör. marvel-1) tanınmaz ve kullanıcı adından üretilen varsayılan avatara düşülür", () => {
  for (const legacy of ["marvel-1", "disney-3", "anime-6", "img:marvel:1", "img:", "rastgele"]) {
    assert.equal(findGalleryAvatar(legacy), null, legacy);
    assert.equal(parseGeneratedAvatar(legacy), null, legacy);
  }
  const fallback = defaultGeneratedAvatar("arda_34");
  assert.deepEqual(fallback, { style: "thumbs", seed: "arda_34" });
  assert.ok(GENERATED_STYLES.some((s) => s.key === fallback.style));
  assert.equal(defaultGeneratedAvatar("   ").seed, "?");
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
