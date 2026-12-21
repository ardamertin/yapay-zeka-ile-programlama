import { test } from "node:test";
import assert from "node:assert/strict";
import { CACHED_DATA_LABEL, OFFLINE_ORDER_NOTE, cachedDataLabel, isReachable, offlineOrderNote, tabScrollLeft } from "./dataStatus.ts";

test("güncel veri gösterilirken etiket yok", () => {
  assert.equal(cachedDataLabel({ fromCache: false }), null);
  assert.equal(cachedDataLabel({ fromCache: false, error: "Hata", online: false }), null);
});

test("önbellek verisi yenilenirken etiket yok", () => {
  assert.equal(cachedDataLabel({ fromCache: true, error: null, online: true }), null);
});

test("güncel istek başarısızsa ya da sunucu yoksa önbellek etiketi gösterilir", () => {
  assert.equal(cachedDataLabel({ fromCache: true, error: "Sunucuya bağlanılamadı." }), CACHED_DATA_LABEL);
  assert.equal(cachedDataLabel({ fromCache: true, online: false }), CACHED_DATA_LABEL);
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
