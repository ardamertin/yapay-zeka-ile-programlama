// Veri ve bağlantı durumu: önbellekten gösterilen veri etiketi, sunucuya ulaşılamazken emir kilidi, mobil sekme kaydırma.
export const CACHED_DATA_LABEL = "Son alınan veri gösteriliyor";
export const CACHED_DATA_TITLE = "Güncel veri alınamadı; en son alınan veri gösteriliyor.";
export const OFFLINE_ORDER_NOTE = "Sunucuya ulaşılamıyor; emir verilemez.";

/**
 * Ekrandaki veri (önbellekten ya da bu ekranda daha önce alınmış) güncellenemiyorsa etiket metni, aksi hâlde null:
 * son istek başarısız olduysa veya sunucuya artık ulaşılamıyorsa. Ekranda veri yokken etiket gösterilmez
 * (kart kendi hata/yükleme durumunu gösterir); arka planda sorunsuz yenilenirken de gösterilmez.
 */
export function cachedDataLabel(state: { data: unknown; error?: string | null; online?: boolean }): string | null {
  if (state.data == null) return null;
  return state.error || state.online === false ? CACHED_DATA_LABEL : null;
}

/** Emir/takas/kopyalama düğmelerini kilitleyen not; sunucuya ulaşılabiliyorsa null. */
export function offlineOrderNote(backendOnline: boolean): string | null {
  return backendOnline ? null : OFFLINE_ORDER_NOTE;
}

/**
 * Yatay kaydırılan sekme şeridinde seçili sekmeyi görünür kılmak için gereken `scrollLeft`.
 * Sekme zaten tamamen görünüyorsa mevcut konum döner (gereksiz kaydırma yok); değilse sekme ortalanır.
 */
export function tabScrollLeft(view: { scrollLeft: number; clientWidth: number; scrollWidth: number }, tab: { offsetLeft: number; width: number }): number {
  const maxScroll = Math.max(0, view.scrollWidth - view.clientWidth);
  const visible = tab.offsetLeft >= view.scrollLeft && tab.offsetLeft + tab.width <= view.scrollLeft + view.clientWidth;
  if (visible) return view.scrollLeft;
  const centered = tab.offsetLeft - (view.clientWidth - tab.width) / 2;
  return Math.min(maxScroll, Math.max(0, Math.round(centered)));
}

/** Ağ hatası (status 0) sunucuya ulaşılamadığını gösterir; herhangi bir HTTP yanıtı sunucunun ayakta olduğunu. */
export function isReachable(status: number): boolean {
  return status > 0;
}
