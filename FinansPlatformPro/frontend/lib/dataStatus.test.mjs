import { test } from "node:test";
import assert from "node:assert/strict";
import { CACHED_DATA_LABEL, OFFLINE_ORDER_NOTE, cachedDataLabel, isReachable, offlineOrderNote, tabScrollLeft } from "./dataStatus.ts";

test("güncel veri gösterilirken ve arka planda yenilenirken etiket yok", () => {
  assert.equal(cachedDataLabel({ data: [1] }), null);
  assert.equal(cachedDataLabel({ data: [1], error: null, online: true }), null);
});

test("ekranda veri yokken etiket yok", () => {
  assert.equal(cachedDataLabel({ data: null, error: "Hata", online: false }), null);
  assert.equal(cachedDataLabel({ data: undefined, online: false }), null);
});

test("sunucu sonradan düşerse bu ekranda alınmış veri de etiketlenir, dönünce etiket kalkar", () => {
  const data = { price: 300 };
  assert.equal(cachedDataLabel({ data, error: null, online: true }), null);
  assert.equal(cachedDataLabel({ data, error: null, online: false }), CACHED_DATA_LABEL);
  assert.equal(cachedDataLabel({ data, error: "Sunucuya bağlanılamadı.", online: true }), CACHED_DATA_LABEL);
  assert.equal(cachedDataLabel({ data, error: null, online: true }), null);
  assert.equal(CACHED_DATA_LABEL, "Son alınan veri gösteriliyor");
});

test("sunucuya ulaşılamazken emir notu", () => {
  assert.equal(offlineOrderNote(true), null);
  assert.equal(offlineOrderNote(false), OFFLINE_ORDER_NOTE);
  assert.equal(OFFLINE_ORDER_NOTE, "Sunucuya ulaşılamıyor; emir verilemez.");
});

test("görünür sekme için kaydırma yapılmaz", () => {
  assert.equal(tabScrollLeft({ scrollLeft: 0, clientWidth: 390, scrollWidth: 1400 }, { offsetLeft: 100, width: 150 }), 0);
});

test("görünmeyen sekme ortalanır ve sınırlar aşılmaz", () => {
  assert.equal(tabScrollLeft({ scrollLeft: 0, clientWidth: 400, scrollWidth: 1400 }, { offsetLeft: 600, width: 100 }), 450);
  assert.equal(tabScrollLeft({ scrollLeft: 0, clientWidth: 400, scrollWidth: 1400 }, { offsetLeft: 1300, width: 100 }), 1000);
  assert.equal(tabScrollLeft({ scrollLeft: 800, clientWidth: 400, scrollWidth: 1400 }, { offsetLeft: 0, width: 100 }), 0);
  assert.equal(tabScrollLeft({ scrollLeft: 0, clientWidth: 400, scrollWidth: 300 }, { offsetLeft: 500, width: 100 }), 0);
});

test("ağ hatası ulaşılamaz, HTTP yanıtı ulaşılabilir sayılır", () => {
  assert.equal(isReachable(0), false);
  assert.equal(isReachable(503), true);
  assert.equal(isReachable(404), true);
});
