// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatPct, effectiveStrategyReturn, summarizeBacktest, backtestAssumptions } from "./backtest.ts";

function makeMetrics(overrides = {}) {
  return {
    total_return_pct: 10,
    annualized_return_pct: 10,
    max_drawdown_pct: -5,
    sharpe_ratio: 1,
    trade_count: 20,
    win_rate_pct: 50,
    avg_win_pct: 3,
    avg_loss_pct: -2,
    time_in_market_pct: 60,
    buy_hold_return_pct: 8,
    buy_hold_aligned_return_pct: 8,
    ...overrides,
  };
}

function makeResult(metricsOverrides = {}) {
  return {
    symbol: "NVDA",
    period: "1y",
    periods_per_year: 252,
    metrics: makeMetrics(metricsOverrides),
    trades: [],
    equity_curve: [],
    open_position: null,
    disclaimer: "Geçmiş performans gelecekteki getiriyi garanti etmez. Yatırım tavsiyesi değildir.",
  };
}

test("formatPct Türkçe sayı biçiminde iki ondalıkla ve yüzde işaretiyle gösterir", () => {
  assert.equal(formatPct(12.34), "%12,34");
  assert.equal(formatPct(0), "%0,00");
});

test("formatPct negatif değerde U+2212 eksi işaretini yüzde işaretinden önce koyar", () => {
  assert.equal(formatPct(-5.21), "\u2212%5,21");
  assert.equal(formatPct(-1234.5), "\u2212%1.234,50");
});

test("formatPct sıfıra yuvarlanan negatif değerde eksi işareti göstermez", () => {
  assert.equal(formatPct(-0.001), "%0,00");
});

test("backtestAssumptions komisyon ve kaymayı Türkçe yüzde biçiminde yazar", () => {
  const text = backtestAssumptions(0.1, 0.05);
  assert.ok(text.includes("%0,10 komisyon + %0,05 kayma"));
  assert.ok(text.includes("ertesi günün açılışında"));
});

test("effectiveStrategyReturn çıkış maliyetli getiri yoksa toplam getiriyi döner", () => {
  assert.equal(effectiveStrategyReturn(makeMetrics({ total_return_pct: 7 })), 7);
});

test("effectiveStrategyReturn çıkış maliyetli getiri varsa onu döner", () => {
  const metrics = makeMetrics({ total_return_pct: 7, total_return_after_exit_costs_pct: 5.5 });
  assert.equal(effectiveStrategyReturn(metrics), 5.5);
});

test("fark +2 puan ve üzeriyse verdict 'ustun' döner", () => {
  const result = makeResult({ total_return_pct: 10, buy_hold_aligned_return_pct: 8 });
  assert.equal(summarizeBacktest(result).verdict, "ustun");
});

test("fark -2 puan ve altındaysa verdict 'zayif' döner", () => {
  const result = makeResult({ total_return_pct: 5, buy_hold_aligned_return_pct: 8 });
  assert.equal(summarizeBacktest(result).verdict, "zayif");
});

test("fark -2 ile +2 arasındaysa verdict 'benzer' döner", () => {
  const result = makeResult({ total_return_pct: 9, buy_hold_aligned_return_pct: 8 });
  assert.equal(summarizeBacktest(result).verdict, "benzer");
});

test("işlem sayısı 10'un altındaysa güvenilirlik uyarısı eklenir", () => {
  const result = makeResult({ trade_count: 5 });
  assert.ok(summarizeBacktest(result).messages.includes("İşlem sayısı az; sonuç istatistiksel olarak güvenilir değildir."));
});

test("işlem sayısı 10 ve üzerindeyse güvenilirlik uyarısı eklenmez", () => {
  const result = makeResult({ trade_count: 10 });
  assert.ok(!summarizeBacktest(result).messages.some((m) => m.includes("İşlem sayısı az")));
});

test("maksimum düşüş %-20 veya altındaysa yüksek düşüş uyarısı eklenir", () => {
  const result = makeResult({ max_drawdown_pct: -20 });
  assert.ok(summarizeBacktest(result).messages.some((m) => m.toLowerCase().includes("düşüş")));
});

test("verdict 'zayif' ise al-tut'un gerisinde kaldığına dair mesaj eklenir", () => {
  const result = makeResult({ total_return_pct: 2, buy_hold_aligned_return_pct: 8 });
  assert.ok(summarizeBacktest(result).messages.includes("Strateji bu dönemde al-tut'un gerisinde kaldı."));
});

test("her durumda son mesaj geçmiş performans uyarısıdır", () => {
  const messages = summarizeBacktest(makeResult()).messages;
  assert.equal(messages[messages.length - 1], "Geçmiş performans gelecekteki getiriyi garanti etmez.");
});

test("'ustun' ve strateji pozitifse etiket olumlu tonda korunur", () => {
  const summary = summarizeBacktest(makeResult({ total_return_pct: 10, buy_hold_aligned_return_pct: 5 }));
  assert.equal(summary.headline, "Strateji al-tut'tan daha iyi sonuç verdi");
  assert.equal(summary.tone, "olumlu");
});

test("'ustun' ama strateji negatifse 'az kaybettirdi' etiketi ve uyarı tonu kullanılır", () => {
  const summary = summarizeBacktest(makeResult({ total_return_pct: -3, buy_hold_aligned_return_pct: -12 }));
  assert.equal(summary.verdict, "ustun");
  assert.equal(summary.headline, "Strateji al-tut'tan az kaybettirdi (yine de zararda)");
  assert.equal(summary.tone, "uyari");
  assert.ok(summary.messages.some((m) => m.includes("zararla kapattı")));
});

test("'ustun' negatiflik kontrolü çıkış maliyetli getiriyi esas alır", () => {
  const summary = summarizeBacktest(makeResult({
    total_return_pct: 0.5, total_return_after_exit_costs_pct: -0.2, buy_hold_aligned_return_pct: -10,
  }));
  assert.equal(summary.tone, "uyari");
});

test("'ustun' ama işlem sayısı az ise ton nötr olur ve etikete temkin notu eklenir", () => {
  const summary = summarizeBacktest(makeResult({ total_return_pct: 10, buy_hold_aligned_return_pct: 5, trade_count: 3 }));
  assert.equal(summary.tone, "notr");
  assert.ok(summary.headline.includes("temkinli"));
});

test("'zayif' olumsuz, 'benzer' nötr tondadır", () => {
  assert.equal(summarizeBacktest(makeResult({ total_return_pct: 2, buy_hold_aligned_return_pct: 8 })).tone, "olumsuz");
  assert.equal(summarizeBacktest(makeResult({ total_return_pct: 9, buy_hold_aligned_return_pct: 8 })).tone, "notr");
});
