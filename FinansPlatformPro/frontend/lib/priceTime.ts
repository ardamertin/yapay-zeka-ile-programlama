// Fiyatın sağlayıcıdan alındığı an (`price_as_of`): emir girişinde ve sonuçta kısaca gösterilir.
const LOCALE = "tr-TR";

export const FALLBACK_PRICE_NOTE =
  "Son kayıtlı fiyat gösteriliyor; emir verilirken güncel fiyat alınır, alınamazsa emir verilmez.";

/** Bugünse "14:32:05", değilse "20.12.2026 14:32"; geçersiz/boş zamanda null. */
export function priceTime(iso: string | null | undefined, now: Date = new Date(), timeZone?: string): string | null {
  if (!iso) return null;
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return null;
  const day = (d: Date) => d.toLocaleDateString(LOCALE, { timeZone });
  if (day(at) === day(now)) {
    return at.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone });
  }
  return at.toLocaleString(LOCALE, { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone });
}

/** Emir sonucu bildirimi: sunucu mesajı + "Fiyat zamanı: …". */
export function orderResultMessage(message: string, priceAsOf: string | null | undefined, now?: Date, timeZone?: string): string {
  const at = priceTime(priceAsOf, now, timeZone);
  return at ? `${message} Fiyat zamanı: ${at}.` : message;
}
