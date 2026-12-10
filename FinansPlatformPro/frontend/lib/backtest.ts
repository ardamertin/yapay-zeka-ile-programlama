import type { BacktestMetrics, BacktestResponse } from "./api";

const PCT_FORMATTER = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const MINUS_SIGN = "−";

/** Yüzde değerini Türkçe sayı biçiminde gösterir, ör. "%12,34" / "−%5,21" (U+2212 eksi işareti). */
export function formatPct(n: number): string {
  const body = PCT_FORMATTER.format(Math.abs(n));
  const roundsToZero = body === PCT_FORMATTER.format(0);
  return n < 0 && !roundsToZero ? `${MINUS_SIGN}%${body}` : `%${body}`;
}

/** Çıkış maliyetli getiri varsa (açık pozisyon) onu, yoksa toplam getiriyi döner. */
export function effectiveStrategyReturn(metrics: BacktestMetrics): number {
  return metrics.total_return_after_exit_costs_pct ?? metrics.total_return_pct;
}

// TODO: Bu değerler backend `BacktestParams` varsayılanlarının aynasıdır; API yanıtı kullanılan
// komisyon/kaymayı döndürmeye başladığında oradan okunmalıdır.
export const BACKTEST_COMMISSION_PCT = 0.1;
export const BACKTEST_SLIPPAGE_PCT = 0.05;

export function backtestAssumptions(commissionPct = BACKTEST_COMMISSION_PCT, slippagePct = BACKTEST_SLIPPAGE_PCT): string {
  return (
    `Varsayımlar: işlem maliyeti ${formatPct(commissionPct)} komisyon + ${formatPct(slippagePct)} kayma; ` +
    "sinyal gün kapanışında üretilir, işlem ertesi günün açılışında yapılır; tek pozisyon, kaldıraçsız, yalnızca alım."
  );
}

export type BacktestVerdict = "ustun" | "benzer" | "zayif";
/** Özet etiketinin görsel tonu: olumlu (yeşil), notr, uyari (sarı), olumsuz (kırmızı). */
export type BacktestTone = "olumlu" | "notr" | "uyari" | "olumsuz";
export interface BacktestSummary {
  verdict: BacktestVerdict;
  headline: string;
  tone: BacktestTone;
  messages: string[];
}

export const MIN_RELIABLE_TRADE_COUNT = 10;
const HIGH_DRAWDOWN_THRESHOLD_PCT = -20;
const VERDICT_MARGIN_PCT = 2;

const HEADLINES: Record<BacktestVerdict, string> = {
  ustun: "Strateji al-tut'tan daha iyi sonuç verdi",
  benzer: "Strateji al-tut ile benzer sonuç verdi",
  zayif: "Strateji al-tut'un gerisinde kaldı",
};
const LESS_LOSS_HEADLINE = "Strateji al-tut'tan az kaybettirdi (yine de zararda)";
const LOW_TRADE_SUFFIX = " (işlem sayısı az olduğu için temkinli değerlendirin)";

/** Stratejinin al-tut'a göre performansını Türkçe, yatırım tavsiyesi içermeyen mesajlarla özetler. */
export function summarizeBacktest(result: BacktestResponse): BacktestSummary {
  const { metrics } = result;
  const strategyReturn = effectiveStrategyReturn(metrics);
  const diff = strategyReturn - metrics.buy_hold_aligned_return_pct;
  const lowTradeCount = metrics.trade_count < MIN_RELIABLE_TRADE_COUNT;

  let verdict: BacktestVerdict;
  if (diff >= VERDICT_MARGIN_PCT) verdict = "ustun";
  else if (diff <= -VERDICT_MARGIN_PCT) verdict = "zayif";
  else verdict = "benzer";

  let headline = HEADLINES[verdict];
  let tone: BacktestTone = verdict === "zayif" ? "olumsuz" : "notr";
  if (verdict === "ustun") {
    if (strategyReturn < 0) {
      headline = LESS_LOSS_HEADLINE;
      tone = "uyari";
    } else if (lowTradeCount) {
      headline += LOW_TRADE_SUFFIX;
    } else {
      tone = "olumlu";
    }
  }

  const messages: string[] = [];
  if (lowTradeCount) {
    messages.push("İşlem sayısı az; sonuç istatistiksel olarak güvenilir değildir.");
  }
  if (metrics.max_drawdown_pct <= HIGH_DRAWDOWN_THRESHOLD_PCT) {
    messages.push("Maksimum düşüş yüksek; strateji dönem içinde büyük değer kaybı yaşamıştır.");
  }
  if (verdict === "ustun" && strategyReturn < 0) {
    messages.push("Strateji dönemi zararla kapattı; al-tut'tan daha az kaybettirmesi kazanç anlamına gelmez.");
  }
  if (verdict === "zayif") {
    messages.push("Strateji bu dönemde al-tut'un gerisinde kaldı.");
  }
  messages.push("Geçmiş performans gelecekteki getiriyi garanti etmez.");

  return { verdict, headline, tone, messages };
}
