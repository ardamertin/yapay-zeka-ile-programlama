// Ağa çıkmayan birim testi: profil fotoğrafı yardımcıları.
import { test } from "node:test";
import assert from "node:assert/strict";
import { coverCrop, dataUriBytes, fileProblem, isSafeImageDataUri, MAX_FILE_BYTES, UPLOAD_NOTE } from "./avatarImage.ts";

test("yalnızca JPEG, PNG ve WebP dosyaları kabul edilir", () => {
  for (const type of ["image/jpeg", "image/png", "image/webp"]) assert.equal(fileProblem({ type, size: 1000 }), null);
  for (const type of ["image/svg+xml", "image/gif", "text/html", ""]) assert.match(fileProblem({ type, size: 1000 }), /JPEG, PNG veya WebP/);
});

test("boş ve çok büyük dosyalar reddedilir", () => {
  assert.match(fileProblem({ type: "image/png", size: 0 }), /boş/);
  assert.match(fileProblem({ type: "image/png", size: MAX_FILE_BYTES + 1 }), /10 MB/);
});

test("kapak kırpma ortadaki en büyük kareyi seçer", () => {
  assert.deepEqual(coverCrop(800, 600), { sx: 100, sy: 0, side: 600 });
  assert.deepEqual(coverCrop(300, 500), { sx: 0, sy: 100, side: 300 });
  assert.deepEqual(coverCrop(256, 256), { sx: 0, sy: 0, side: 256 });
});

test("data URI bayt uzunluğu dolgu dikkate alınarak hesaplanır", () => {
  assert.equal(dataUriBytes("data:image/png;base64,QUJD"), 3);
  assert.equal(dataUriBytes("data:image/png;base64,QUI="), 2);
  assert.equal(dataUriBytes("data:image/png;base64,QQ=="), 1);
});

test("yalnızca güvenli görsel data URI'leri gösterilir (SVG/HTML/URL asla)", () => {
  assert.ok(isSafeImageDataUri("data:image/webp;base64,UklGRg=="));
  for (const bad of ["data:image/svg+xml;base64,PHN2Zz4=", "data:text/html;base64,PGI+", "https://ornek.com/a.png",
    "javascript:alert(1)", "data:image/png;base64,QUJD\" onerror=\"x", null, 5]) {
    assert.equal(isSafeImageDataUri(bad), false, String(bad));
  }
});

test("yükleme notu istenen metindir", () => {
  assert.equal(UPLOAD_NOTE, "Yalnızca kendi görselini yükle; başkasına ait veya telifli görseller yüklememelisin.");
});
