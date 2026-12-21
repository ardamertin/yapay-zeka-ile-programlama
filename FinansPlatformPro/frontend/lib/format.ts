const LOCALE = "tr-TR";

const SYMBOLS: Record<string, string> = { TRY: "₺", USD: "$", EUR: "€" };

export function num(value: number | null | undefined, digits = 2, maxDigits = digits): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: maxDigits });
}

/** Fiyatlar için büyüklüğe göre uygun ondalık hassasiyet. */
export function price(value: number | null | undefined): string {
  if (value == null) return "—";
  const abs = Math.abs(value);
  return abs >= 1 ? num(value, 2) : num(value, 4, 6);
}

export function money(value: number | null | undefined, currency = "TRY", digits = 2): string {
  if (value == null) return "—";
  const symbol = SYMBOLS[currency] ?? currency;
  return currency === "TRY" ? `${num(value, digits)} ${symbol}` : `${symbol}${num(value, digits)}`;
}

export const MINUS_SIGN = "\u2212";

/** Uygulamanın tek yüzde biçimi: %12,34 / −%1,20 / +%0,50 (eksi işareti U+2212). Sıfıra yuvarlanan değer işaretsizdir. */
export function pct(value: number | null | undefined, digits = 2, signed = false): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const zero = Number(Math.abs(value).toFixed(digits)) === 0;
  const sign = zero ? "" : value < 0 ? MINUS_SIGN : signed ? "+" : "";
  return `${sign}%${num(Math.abs(value), digits)}`;
}

export function qty(value: number | null | undefined): string {
  return num(value, 0, 6);
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(LOCALE, { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** "5 dakika önce", "3 saat önce", "2 gün önce" biçiminde göreli zaman. */
export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (!Number.isFinite(diff)) return "—";
  if (diff < 60) return "az önce";
  if (diff < 3600) return `${Math.floor(diff / 60)} dakika önce`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} saat önce`;
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)} gün önce`;
  return new Date(iso).toLocaleDateString(LOCALE, { day: "2-digit", month: "short", year: "numeric" });
}

/** Kullanıcının girdiği "1.234,56" veya "1234.56" biçimindeki sayıyı çözer. */
export function parseInput(text: string): number | null {
  const cleaned = text.trim().replace(/\s/g, "");
  if (!cleaned) return null;
  const trThousands = /^-?\d{1,3}(\.\d{3})+$/.test(cleaned);
  const normalized = cleaned.includes(",") || trThousands ? cleaned.replace(/\./g, "").replace(",", ".") : cleaned;
  const n = Number(normalized);
  return Number.isFinite(n) ? n : null;
}

export const trendClass = (v: number | null | undefined) =>
  v == null ? "text-slate-400" : v >= 0.005 ? "text-emerald-400" : v <= -0.005 ? "text-coral" : "text-slate-300";
