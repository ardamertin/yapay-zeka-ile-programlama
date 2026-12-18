// Dürüst metinler: sinyal gücü, simülasyon payı, ortak yüzde biçimi (U+2212) ve atıf.
import { test } from "node:test";
import assert from "node:assert/strict";
import { pct } from "./format.ts";
import { formatPct } from "./backtest.ts";
import { pctText } from "./modelKarnesi.ts";
import {
  DATA_DELAY_NOTE, SERVER_CONNECTED, SIGNAL_STRENGTH_LABEL, SIGNAL_STRENGTH_NOTE, TRADINGVIEW_ATTRIBUTION,
  pctLocative, signalStrength, upScenarioText,
} from "./signalText.ts";

test("sinyal gücü 0–100 ölçeğinde ve olasılık olmadığını söyler", () => {
  assert.equal(signalStrength(72.6), "73/100");
  assert.equal(signalStrength(72.5), "73/100");
  assert.equal(signalStrength(150), "100/100");
  assert.equal(signalStrength(null), "—");
  assert.equal(SIGNAL_STRENGTH_LABEL, "Sinyal gücü");
  assert.match(SIGNAL_STRENGTH_NOTE, /olasılık değildir/);
  assert.doesNotMatch(SIGNAL_STRENGTH_LABEL + SIGNAL_STRENGTH_NOTE, /güven/i);
});

test("yükseliş olasılığı yerine simüle edilen senaryo payı, okunuşa uygun ekle", () => {
  assert.equal(upScenarioText(73.4), "Simüle edilen senaryoların %73,4'ünde yükseliş");
  for (const [v, d, s] of [[40, 0, "%40'ında"], [55.5, 1, "%55,5'inde"], [61.2, 1, "%61,2'sinde"], [9, 0, "%9'unda"],
    [100, 0, "%100'ünde"], [36.9, 1, "%36,9'unda"], [50.6, 1, "%50,6'sında"]]) {
    assert.equal(pctLocative(v, d), s);
  }
  assert.equal(upScenarioText(undefined), "—");
});

test("tek yüzde yardımcısı U+2212 eksi kullanır; diğer biçimler ona bağlıdır", () => {
  assert.equal(pct(-0.04, 2), "−%0,04");
  assert.equal(pct(-0.001, 2), "%0,00");
  assert.equal(pct(1.5, 2, true), "+%1,50");
  assert.equal(formatPct(-5.21), "−%5,21");
  assert.equal(pctText(-19.24), "−%19,2");
  assert.ok(!pct(-3, 1).includes("-"));
});

test("sunucu bağlantısı ve veri gecikmesi ayrı söylenir; grafik atfı", () => {
  assert.equal(SERVER_CONNECTED, "Sunucuya bağlı");
  assert.match(DATA_DELAY_NOTE, /gecikmeli olabilir/);
  assert.equal(TRADINGVIEW_ATTRIBUTION.text, "TradingView Lightweight Charts™");
  assert.equal(TRADINGVIEW_ATTRIBUTION.site, "tradingview.com");
  assert.ok(TRADINGVIEW_ATTRIBUTION.url.startsWith("https://www.tradingview.com"));
});
