import { test } from "node:test";
import assert from "node:assert/strict";
import { STALE_PRICE_TAG, STALE_PRICE_WARNING, isPriceStale, stalePriceWarning } from "./stalePrice.ts";

test("bayat sembol yoksa uyarı yok", () => {
  assert.equal(stalePriceWarning([]), null);
  assert.equal(stalePriceWarning(undefined), null);
  assert.equal(stalePriceWarning(null), null);
  assert.equal(stalePriceWarning([""]), null);
});

test("bayat semboller uyarıda tekrarsız listelenir", () => {
  const text = stalePriceWarning(["AAPL", "THYAO.IS", "AAPL"]);
  assert.equal(text, `${STALE_PRICE_WARNING} Etkilenen: AAPL, THYAO.IS.`);
  assert.match(text, /güncel fiyatı alınamadı/);
});

test("satır işareti yalnızca açık true ise eski fiyat sayılır", () => {
  assert.equal(isPriceStale({ price_stale: true }), true);
  assert.equal(isPriceStale({ price_stale: false }), false);
  assert.equal(isPriceStale({}), false);
  assert.equal(isPriceStale(null), false);
  assert.equal(STALE_PRICE_TAG, "eski fiyat");
});
