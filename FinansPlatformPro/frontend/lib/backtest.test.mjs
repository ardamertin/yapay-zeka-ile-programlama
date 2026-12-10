// Ağa çıkmayan birim testi: `npm test` (Node yerleşik test koşucusu, TypeScript tip ayıklamasıyla).
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatPct, effectiveStrategyReturn, summarizeBacktest } from "./backtest.ts";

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
