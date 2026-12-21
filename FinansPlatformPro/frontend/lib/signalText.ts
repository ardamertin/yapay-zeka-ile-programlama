// Kullanıcıya görünen dürüst model metinleri: "güven/olasılık" yerine sinyal gücü ve simülasyon payı dili.
import { pct } from "./format.ts";

export const SIGNAL_STRENGTH_LABEL = "Sinyal gücü";
export const SIGNAL_STRENGTH_NOTE = "0–100 arası; olasılık değildir.";
export const DATA_DELAY_NOTE = "Piyasa verileri gecikmeli olabilir.";
export const SERVER_CONNECTED = "Sunucuya bağlı";
export const SERVER_CONNECTED_SHORT = "Bağlı";
export const TRADINGVIEW_ATTRIBUTION = { text: "TradingView Lightweight Charts™", site: "tradingview.com", url: "https://www.tradingview.com/" };

/** 72,6 → "73/100". */
export function signalStrength(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${Math.floor(Math.min(100, Math.max(0, value)) + 0.5)}/100`;
}

const ONES = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"];
const TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"];
// İyelik + bulunma eki okunuşun son kelimesine göre: %73'ünde, %40'ında, %55'inde
const LOCATIVE: Record<string, string> = {
  sıfır: "ında", bir: "inde", iki: "sinde", üç: "ünde", dört: "ünde", beş: "inde", altı: "sında", yedi: "sinde",
  sekiz: "inde", dokuz: "unda", on: "unda", yirmi: "sinde", otuz: "unda", kırk: "ında", elli: "sinde", altmış: "ında",
  yetmiş: "inde", seksen: "inde", doksan: "ında", yüz: "ünde", bin: "inde",
};

function lastSpokenWord(digits: string): string {
  const n = Number(digits || "0");
  if (n === 0) return "sıfır";
  if (n % 10) return ONES[n % 10];
  if (n % 100) return TENS[Math.floor(n / 10) % 10];
  return n % 1000 ? "yüz" : "bin";
}

/** "%73,4'ünde" — arka uçtaki `ai_engine.tr_pct_locative` ile aynı kural. */
export function pctLocative(value: number, digits = 1): string {
  const text = pct(value, digits);
  const [integer, fraction] = text.replace(/^[−+]?%/, "").replace(/\./g, "").split(",");
  return `${text}'${LOCATIVE[lastSpokenWord(fraction ?? integer)]}`;
}

/** "Simüle edilen senaryoların %73,4'ünde yükseliş" */
export function upScenarioText(probabilityUpPct: number | null | undefined): string {
  if (probabilityUpPct == null || !Number.isFinite(probabilityUpPct)) return "—";
  return `Simüle edilen senaryoların ${pctLocative(probabilityUpPct, 1)} yükseliş`;
}
