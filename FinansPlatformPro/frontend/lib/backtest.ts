import type { BacktestMetrics, BacktestResponse } from "./api";

const PCT_FORMATTER = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Yüzde değerini Türkçe sayı biçiminde gösterir, ör. "%12,34". */
export function formatPct(n: number): string {
  return `%${PCT_FORMATTER.format(n)}`;
}

/** Çıkış maliyetli getiri varsa (açık pozisyon) onu, yoksa toplam getiriyi döner. */
export function effectiveStrategyReturn(metrics: BacktestMetrics): number {
  return metrics.total_return_after_exit_costs_pct ?? metrics.total_return_pct;
}

export type BacktestVerdict = "ustun" | "benzer" | "zayif";
export interface BacktestSummary {
  verdict: BacktestVerdict;
  messages: string[];
}

const MIN_RELIABLE_TRADE_COUNT = 10;
const HIGH_DRAWDOWN_THRESHOLD_PCT = -20;
const VERDICT_MARGIN_PCT = 2;

/** Stratejinin al-tut'a göre performansını Türkçe, yatırım tavsiyesi içermeyen mesajlarla özetler. */
export function summarizeBacktest(result: BacktestResponse): BacktestSummary {
  const { metrics } = result;
  const diff = effectiveStrategyReturn(metrics) - metrics.buy_hold_aligned_return_pct;

  let verdict: BacktestVerdict;
  if (diff >= VERDICT_MARGIN_PCT) verdict = "ustun";
  else if (diff <= -VERDICT_MARGIN_PCT) verdict = "zayif";
  else verdict = "benzer";

  const messages: string[] = [];
  if (metrics.trade_count < MIN_RELIABLE_TRADE_COUNT) {
    messages.push("İşlem sayısı az; sonuç istatistiksel olarak güvenilir değildir.");
  }
  if (metrics.max_drawdown_pct <= HIGH_DRAWDOWN_THRESHOLD_PCT) {
    messages.push("Maksimum düşüş yüksek; strateji dönem içinde büyük değer kaybı yaşamıştır.");
  }
  if (verdict === "zayif") {
    messages.push("Strateji bu dönemde al-tut'un gerisinde kaldı.");
  }
  messages.push("Geçmiş performans gelecekteki getiriyi garanti etmez.");

  return { verdict, messages };
}
