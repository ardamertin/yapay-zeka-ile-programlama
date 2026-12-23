import type { Portfolio } from "./api";

export type DisplayCurrency = "TRY" | "USD" | "EUR";

export interface EquityView {
  primary: number | null;
  primaryCurrency: DisplayCurrency;
  secondary: number | null;
  secondaryCurrency: DisplayCurrency;
  /** Seçilen para biriminin kuru alınamadı; TL gösterimine dönüldü. */
  fallback: boolean;
}

/**
 * Toplam varlığı seçilen para biriminde döndürür. Tutar her zaman sunucunun kendi kuruyla çevrilmiş değerdir;
 * kur yoksa sembol değiştirilmez, TL'ye dönülür.
 */
export function equityView(totals: Portfolio["totals"] | undefined, currency: DisplayCurrency): EquityView {
  const t = totals;
  if (currency === "USD") {
    return { primary: t?.equity_usd ?? null, primaryCurrency: "USD", secondary: t?.equity_try ?? null, secondaryCurrency: "TRY", fallback: false };
  }
  if (currency === "EUR") {
    const eur = t?.equity_eur;
    if (typeof eur === "number" && Number.isFinite(eur)) {
      return { primary: eur, primaryCurrency: "EUR", secondary: t?.equity_try ?? null, secondaryCurrency: "TRY", fallback: false };
    }
    return { primary: t?.equity_try ?? null, primaryCurrency: "TRY", secondary: t?.equity_usd ?? null, secondaryCurrency: "USD", fallback: !!t };
  }
  return { primary: t?.equity_try ?? null, primaryCurrency: "TRY", secondary: t?.equity_usd ?? null, secondaryCurrency: "USD", fallback: false };
}
