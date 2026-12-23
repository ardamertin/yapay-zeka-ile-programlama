/** Günlük gerçekleşen zararın günlük zarar limitine göre kullanım oranı (backend risk_engine._daily_loss_check ile birebir). */
export function dailyLossUsage(
  pnlTry: number | null | undefined,
  limitTry: number | null | undefined,
): { usedTry: number; usedPct: number } {
  const usedTry = pnlTry != null && pnlTry < 0 ? -pnlTry : 0;
  const limit = limitTry ?? 0;
  const usedPct = limit > 0 ? Math.min(100, (usedTry / limit) * 100) : 0;
  return { usedTry, usedPct };
}

/** Son çekmede hata oluşmuş ama ekranda hâlâ (önceki) veri gösteriliyorsa doğru döner. */
export function isStaleData(error: unknown, data: unknown): boolean {
  return Boolean(error) && data != null;
}

export const WHOLE_LOT_RULE = "BIST hisseleri yalnızca tam lot olarak alınıp satılabilir.";

/** Borsa İstanbul sembollerinde kesirli lot yoktur (backend portfolio_db.is_whole_lot_symbol ile aynı kural). */
export const isWholeLotSymbol = (symbol: string): boolean => symbol.toUpperCase().endsWith(".IS");

/** Tutardan lot: BIST'te tam lota, diğer varlıklarda 6 ondalığa aşağı yuvarlanır. */
export function lotsForAmount(symbol: string, amount: number, price: number): number {
  const raw = amount / price;
  return isWholeLotSymbol(symbol) ? Math.floor(raw + 1e-9) : raw;
}

/** Kesirli BIST lotu için uyarı metni; eldeki (eski, kesirli) pozisyonun tamamının satışı serbesttir. */
export function lotProblem(symbol: string, lots: number, sellableAll?: number): string | null {
  return isWholeLotSymbol(symbol) && !Number.isInteger(lots) && lots !== sellableAll ? WHOLE_LOT_RULE : null;
}
