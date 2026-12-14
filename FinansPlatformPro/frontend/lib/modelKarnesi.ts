// Model Karnesi ekranının saf yardımcıları: özet metni ve güven aralığı çubuğu geometrisi JSON'daki sayılardan türetilir.
import type { ModelScorecard, ScorecardVarLevel } from "./api";

const MINUS = "−";
const NUM = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** "%49,9" biçimi (negatifte U+2212). */
export function pctText(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  const body = NUM.format(Math.abs(n));
  return n < 0 && body !== NUM.format(0) ? `${MINUS}%${body}` : `%${body}`;
}

/** "−19,2 puan" / "+3,7 puan" biçimi. */
export function pointsText(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  const body = NUM.format(Math.abs(n));
  if (body === NUM.format(0)) return "0,0 puan";
  return `${n < 0 ? MINUS : "+"}${body} puan`;
}

export type CiRelation = "ayirt_edilemez" | "ustunde" | "altinda" | "veri_yok";

/** Güven aralığının referans değere (yön için 50, strateji için 0) göre konumu. */
export function ciRelation(low: number | null, high: number | null, reference: number): CiRelation {
  if (low == null || high == null) return "veri_yok";
  if (low <= reference && reference <= high) return "ayirt_edilemez";
  return low > reference ? "ustunde" : "altinda";
}

export interface Axis {
  min: number;
  max: number;
}

/** Çubuk ekseni: tüm değerleri ve referansı kapsar, kenarlarda pay bırakır. */
export function axisFor(values: (number | null | undefined)[], reference: number, { symmetric = false, pad = 2, floor, ceil }:
  { symmetric?: boolean; pad?: number; floor?: number; ceil?: number } = {}): Axis {
  const nums = [reference, ...values.filter((v): v is number => v != null && Number.isFinite(v))];
  let min = Math.min(...nums) - pad;
  let max = Math.max(...nums) + pad;
  if (symmetric) {
    const span = Math.max(Math.abs(min - reference), Math.abs(max - reference));
    min = reference - span;
    max = reference + span;
  }
  if (floor != null) min = Math.max(floor, min);
  if (ceil != null) max = Math.min(ceil, max);
  return max > min ? { min, max } : { min: reference - 1, max: reference + 1 };
}

/** Değerin eksen üzerindeki yüzde konumu (0–100, sınırlanmış). */
export function position(value: number, axis: Axis): number {
  const p = ((value - axis.min) / (axis.max - axis.min)) * 100;
  return Math.min(100, Math.max(0, p));
}

export interface ScorecardSummary {
  tone: "uyari" | "notr";
  lines: string[];
}

/** Üstteki dürüst özet: yalnızca JSON'daki sayılardan ve güven aralıklarından türetilir. */
export function summarizeScorecard(card: Pick<ModelScorecard, "direction_models" | "strategies" | "var_levels">): ScorecardSummary {
  const lines: string[] = [];
  const models = card.direction_models.filter((m) => m.accuracy_pct != null);
  if (models.length) {
    const accs = models.map((m) => m.accuracy_pct as number);
    const lo = Math.min(...accs);
    const hi = Math.max(...accs);
    const range = lo === hi ? pctText(lo) : `${pctText(lo)}–${pctText(hi)}`;
    const relations = models.map((m) => ciRelation(m.ci_low, m.ci_high, 50));
    const above = models.filter((_, i) => relations[i] === "ustunde").map((m) => m.label);
    if (above.length === 0) {
      lines.push(
        `Bu platformdaki fiyat yönü sinyalleri geçmiş verilerde ${range} isabetle ölçüldü; bu oran yazı-turadan (%50) ayırt edilemiyor.`,
      );
    } else {
      lines.push(
        `Fiyat yönü sinyalleri geçmiş verilerde ${range} isabetle ölçüldü. %50'nin anlamlı biçimde üstünde kalan: ${above.join(", ")}.`,
      );
    }
  } else {
    lines.push("Fiyat yönü sinyallerinin isabeti için ölçüm verisi yok.");
  }

  const strategies = card.strategies.filter((s) => s.median_diff_pct_points != null);
  if (strategies.length) {
    const rel = strategies.map((s) => ciRelation(s.ci_low, s.ci_high, 0));
    const better = strategies.filter((_, i) => rel[i] === "ustunde").map((s) => s.label);
    const worse = strategies.filter((_, i) => rel[i] === "altinda").map((s) => s.label);
    if (!better.length && !worse.length) {
      lines.push(`Sınanan ${strategies.length} stratejinin hiçbiri al-tut'tan (al ve bekle) güvenilir biçimde ayrışmadı.`);
    } else {
      if (better.length) lines.push(`Al-tut'u anlamlı biçimde geçen strateji: ${better.join(", ")}.`);
      if (worse.length) lines.push(`Al-tut'un anlamlı biçimde gerisinde kalan strateji: ${worse.join(", ")}.`);
    }
  }

  lines.push(varSummaryLine(card.var_levels));
  const anyEdge = models.some((m) => ciRelation(m.ci_low, m.ci_high, 50) === "ustunde")
    || strategies.some((s) => ciRelation(s.ci_low, s.ci_high, 0) === "ustunde");
  const varMiss = card.var_levels.some((v) => v.verdict === "Riski olduğundan az gösteriyor" || v.verdict === "Riski olduğundan fazla gösteriyor");
  return { tone: anyEdge && !varMiss ? "notr" : "uyari", lines };
}

/** Kupiec p-değeri: 4 ondalıkta 0'a yuvarlananlar "<0,0001". */
export function pValueText(p: number | null | undefined): string {
  if (p == null || !Number.isFinite(p)) return "—";
  if (p < 0.0001) return "<0,0001";
  return p.toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

const VERDICT_PHRASE: Record<string, string> = {
  "Hedefe uygun": "hedefe uygun",
  "Riski olduğundan az gösteriyor": "model riski olduğundan az gösteriyor",
  "Riski olduğundan fazla gösteriyor": "model riski olduğundan fazla gösteriyor",
  "Veri yetersiz": "veri yetersiz",
};

/** Özet kutusundaki risk satırı; sayılar ve kararlar yalnızca karneden gelir. */
export function varSummaryLine(levels: ScorecardVarLevel[]): string {
  if (!levels.length) return "Risk (VaR) doğruluğu henüz ölçülmedi.";
  const parts = levels.map((v) => `%${v.confidence_pct} düzeyinde ${pctText(v.observed_violation_pct)} (beklenen ${pctText(v.expected_violation_pct)})`);
  const verdicts = [...new Set(levels.map((v) => v.verdict))];
  const tail = verdicts.length === 1
    ? VERDICT_PHRASE[verdicts[0]] ?? verdicts[0]
    : levels.map((v) => `%${v.confidence_pct}: ${VERDICT_PHRASE[v.verdict] ?? v.verdict}`).join("; ");
  return `Risk (VaR) ölçümünde gerçekleşen kayıp modelin sınırını ${parts.join(" ve ")} oranında aştı: ${tail}.`;
}

/** Ürün ekranındaki %95 VaR'ın yanındaki kısa ölçüm notu; ölçüm yoksa null (ekran "henüz ölçülmedi" der). */
export function varMeasuredNote(levels: ScorecardVarLevel[] | null | undefined): string | null {
  const v = levels?.find((x) => x.confidence_pct === 95);
  if (!v || v.observed_violation_pct == null || v.verdict === "Veri yetersiz") return null;
  const rate = `kayıp bu sınırı ${pctText(v.observed_violation_pct)} oranında aştı, beklenen ${pctText(v.expected_violation_pct)}`;
  if (v.verdict === "Riski olduğundan az gösteriyor") return `geçmiş ölçümde bu model riski olduğundan düşük gösterdi: ${rate}`;
  if (v.verdict === "Riski olduğundan fazla gösteriyor") return `geçmiş ölçümde bu model riski olduğundan yüksek gösterdi: ${rate}`;
  return `geçmiş ölçümde aşım oranı hedefle uyumluydu: ${rate}`;
}

export const VAR_NOT_MEASURED = "Risk doğruluğu henüz ölçülmedi";
