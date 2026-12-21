import { test } from "node:test";
import assert from "node:assert/strict";
import { FALLBACK_PRICE_NOTE, orderResultMessage, priceTime } from "./priceTime.ts";

const TZ = "Europe/Istanbul";
const NOW = new Date("2026-12-21T12:00:00Z");

test("bugünkü fiyat yalnızca saatle gösterilir", () => {
  assert.equal(priceTime("2026-12-21T11:32:05+00:00", NOW, TZ), "14:32:05");
});

test("önceki günün fiyatı tarihle gösterilir", () => {
  assert.equal(priceTime("2026-12-20T08:15:00Z", NOW, TZ), "20.12.2026 11:15");
});

test("boş veya geçersiz zaman gösterilmez", () => {
  assert.equal(priceTime(null, NOW, TZ), null);
  assert.equal(priceTime(undefined, NOW, TZ), null);
  assert.equal(priceTime("zaman-yok", NOW, TZ), null);
});

test("emir sonucu fiyat zamanını ekler, zaman yoksa mesaj aynı kalır", () => {
  const msg = "THYAO.IS için 1 lot alım işlemi gerçekleşti.";
  assert.equal(orderResultMessage(msg, "2026-12-21T11:32:05Z", NOW, TZ), `${msg} Fiyat zamanı: 14:32:05.`);
  assert.equal(orderResultMessage(msg, null, NOW, TZ), msg);
});

test("yedek fiyat notu Türkçe ve emir verilmeyeceğini söyler", () => {
  assert.match(FALLBACK_PRICE_NOTE, /Son kayıtlı fiyat/);
  assert.match(FALLBACK_PRICE_NOTE, /emir verilmez/);
});
