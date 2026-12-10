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
