// Bayat fiyat işareti: sunucu fiyatı alamadığı varlıkları `price_stale` / `stale_symbols` ile bildirir.
export const STALE_PRICE_WARNING =
  "Bazı varlıkların güncel fiyatı alınamadı; değerler son bilinen veya maliyet fiyatıyla gösteriliyor.";
export const STALE_PRICE_TAG = "eski fiyat";
export const STALE_PRICE_TAG_TITLE = "Bu varlığın güncel fiyatı alınamadı; değer son bilinen veya maliyet fiyatıyla hesaplandı.";

/** Bayat sembol varsa uyarı metni (etkilenen semboller sonda), yoksa null. */
export function stalePriceWarning(staleSymbols?: readonly string[] | null): string | null {
  const symbols = [...new Set((staleSymbols ?? []).filter((s) => typeof s === "string" && s.trim()))];
  if (symbols.length === 0) return null;
  return `${STALE_PRICE_WARNING} Etkilenen: ${symbols.join(", ")}.`;
}

/** Eski sunucu yanıtlarında alan yoksa fiyat güncel sayılır. */
export function isPriceStale(row: { price_stale?: boolean | null } | null | undefined): boolean {
  return row?.price_stale === true;
}
