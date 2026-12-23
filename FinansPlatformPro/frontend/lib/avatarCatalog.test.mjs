// Ağa çıkmayan birim testi: katalog, görsel dosyaları ve KAYNAKLAR.json birbiriyle tutarlı olmalı.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { GALLERY_AVATARS, GALLERY_CATEGORIES, findGalleryAvatar, galleryByCategory } from "./avatarCatalog.ts";

const PUBLIC = join(dirname(fileURLToPath(import.meta.url)), "..", "public");
const SOURCES = JSON.parse(readFileSync(join(PUBLIC, "avatars", "KAYNAKLAR.json"), "utf-8"));

/** WebP başlığından genişlik/yükseklik (VP8, VP8L, VP8X). */
function webpSize(buf) {
  assert.equal(buf.toString("ascii", 0, 4), "RIFF");
  assert.equal(buf.toString("ascii", 8, 12), "WEBP");
  const chunk = buf.toString("ascii", 12, 16);
  if (chunk === "VP8 ") return [buf.readUInt16LE(26) & 0x3fff, buf.readUInt16LE(28) & 0x3fff];
  if (chunk === "VP8L") {
    const b = buf.readUInt32LE(21);
    return [(b & 0x3fff) + 1, ((b >> 14) & 0x3fff) + 1];
  }
  if (chunk === "VP8X") return [buf.readUIntLE(24, 3) + 1, buf.readUIntLE(27, 3) + 1];
  throw new Error(`bilinmeyen WebP parçası: ${chunk}`);
}

test("altı kategori var ve her kategoride en az 4 görsel bulunur", () => {
  assert.deepEqual(GALLERY_CATEGORIES.map((c) => c.key), ["mitoloji", "masal", "hayvanlar", "uzay", "sanat", "finans"]);
  for (const c of GALLERY_CATEGORIES) assert.ok(galleryByCategory(c.key).length >= 4, c.key);
});

test("kimlikler img:<kategori>:<slug> biçiminde ve benzersizdir", () => {
  const ids = new Set();
  for (const a of GALLERY_AVATARS) {
    assert.match(a.id, /^img:[a-z]+:[a-z0-9-]+$/);
    assert.equal(a.id, `img:${a.category}:${a.slug}`);
    assert.equal(a.src, `/avatars/${a.category}/${a.slug}.webp`);
    assert.ok(!ids.has(a.id), a.id);
    ids.add(a.id);
    assert.equal(findGalleryAvatar(a.id), a);
  }
});

test("her görsel 256x256 WebP, en fazla 25 KB; toplam en fazla 3 MB; katalog dışı dosya yok", () => {
  let total = 0;
  for (const a of GALLERY_AVATARS) {
    const buf = readFileSync(join(PUBLIC, a.src));
    assert.ok(buf.length <= 25 * 1024, `${a.id}: ${buf.length} bayt`);
    assert.deepEqual(webpSize(buf), [256, 256], a.id);
    total += buf.length;
  }
  assert.ok(total <= 3 * 1024 * 1024, `toplam ${total} bayt`);
  const onDisk = readdirSync(join(PUBLIC, "avatars"))
    .filter((d) => statSync(join(PUBLIC, "avatars", d)).isDirectory())
    .flatMap((d) => readdirSync(join(PUBLIC, "avatars", d)).map((f) => `/avatars/${d}/${f}`));
  assert.deepEqual(onDisk.sort(), GALLERY_AVATARS.map((a) => a.src).sort());
});

test("KAYNAKLAR.json her görsel için başlık, yaratıcı, kaynak, CC0/kamu malı lisans ve indirme tarihi içerir", () => {
  assert.deepEqual(SOURCES.map((s) => s.id).sort(), GALLERY_AVATARS.map((a) => a.id).sort());
  for (const s of SOURCES) {
    assert.ok(s.title && s.creator && s.source, s.id);
    assert.match(s.source_url, /^https:\/\/(www\.metmuseum\.org|commons\.wikimedia\.org)\//, s.id);
    assert.match(s.license, /^(CC0 1\.0|Kamu malı)/, s.id);
    assert.match(s.license_url, /^https:\/\/creativecommons\.org\/publicdomain\//, s.id);
    assert.match(s.downloaded, /^\d{4}-\d{2}-\d{2}$/, s.id);
    assert.equal(s.file, findGalleryAvatar(s.id).src);
  }
});

test("bozuk, eski ya da bilinmeyen kimlikler null döner", () => {
  for (const id of [null, undefined, "", "marvel-1", "img:", "img:uzay", "img:uzay:yok", "db:lorelei:x"]) {
    assert.equal(findGalleryAvatar(id), null, String(id));
  }
});
