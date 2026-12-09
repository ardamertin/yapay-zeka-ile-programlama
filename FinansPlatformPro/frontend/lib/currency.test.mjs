// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import { equityView } from "./currency.ts";

const totals = (over = {}) => ({
  cash_try: 0, holdings_try: 0, equity_try: 440000, equity_usd: 12941.18, equity_eur: 11000, initial_equity_try: 440000, return_pct: 0,
  ...over,
});

test("Euro seçiliyken sunucunun EUR/TRY kuruyla çevrilmiş tutar gösterilir", () => {
  const v = equityView(totals(), "EUR");
  assert.equal(v.primary, 11000);
  assert.equal(v.primaryCurrency, "EUR");
  assert.equal(v.secondaryCurrency, "TRY");
  assert.equal(v.fallback, false);
});

test("Euro kuru yoksa TL'ye dönülür ve uyarı bayrağı kalkar; TL tutarı € ile gösterilmez", () => {
  for (const equity_eur of [null, undefined, Number.NaN]) {
    const v = equityView(totals({ equity_eur }), "EUR");
    assert.equal(v.primary, 440000);
    assert.equal(v.primaryCurrency, "TRY");
    assert.equal(v.fallback, true);
  }
});

test("USD ve TL seçimleri değişmeden çalışır", () => {
  assert.deepEqual(equityView(totals(), "USD"), { primary: 12941.18, primaryCurrency: "USD", secondary: 440000, secondaryCurrency: "TRY", fallback: false });
  assert.equal(equityView(totals(), "TRY").primaryCurrency, "TRY");
});

test("Portföy henüz yüklenmediyse uyarı gösterilmez", () => {
  assert.equal(equityView(undefined, "EUR").fallback, false);
});
