"use client";

import { useCallback, useEffect, useState } from "react";
import { BookOpenCheck, ClipboardCheck, Compass, FlaskConical, ShieldQuestionMark, TriangleExclamationPoint } from "lucide-react";
import { Card, Disclaimer, ErrorNote, Loading } from "../ui";
import { errorMessage, getModelKarnesi, type ModelScorecard, type ScorecardVarLevel } from "@/lib/api";
import {
  axisFor, ciRelation, pctText, pointsText, position, pValueText, summarizeScorecard, VAR_NOT_MEASURED, type Axis, type CiRelation,
} from "@/lib/modelKarnesi";

const RELATION_BADGE: Record<CiRelation, { text: (ref: string) => string; cls: string }> = {
  ayirt_edilemez: { text: (ref) => `${ref} ile ayırt edilemez`, cls: "border-amber-400/40 bg-amber-400/10 text-amber-300" },
  ustunde: { text: (ref) => `${ref} üstünde`, cls: "border-emerald/40 bg-emerald/10 text-emerald-400" },
  altinda: { text: (ref) => `${ref} altında`, cls: "border-coral/40 bg-coral/10 text-red-400" },
  veri_yok: { text: () => "Veri yetersiz", cls: "border-line bg-white/5 text-slate-400" },
};

function shortDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("tr-TR", { day: "2-digit", month: "long", year: "numeric" });
}

function Badge({ relation, reference }: { relation: CiRelation; reference: string }) {
  const b = RELATION_BADGE[relation];
  return <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${b.cls}`}>{b.text(reference)}</span>;
}

/** Güven aralığı çubuğu: gri şerit %95 GA, beyaz nokta ölçülen değer, kesikli çizgi referans; isteğe bağlı saf tahmin işareti. */
function CiBar({ value, low, high, reference, axis, naive, label }: {
  value: number | null; low: number | null; high: number | null; reference: number; axis: Axis; naive?: number | null; label: string;
}) {
  const ref = position(reference, axis);
  return (
    <div className="relative h-7" role="img" aria-label={label}>
      <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-line" />
      {low != null && high != null && (
        <div
          className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-full bg-electric/30 ring-1 ring-electric/50"
          style={{ left: `${position(low, axis)}%`, width: `${Math.max(0.8, position(high, axis) - position(low, axis))}%` }}
        />
      )}
      <div className="absolute inset-y-0 border-l border-dashed border-slate-400" style={{ left: `${ref}%` }} />
      {naive != null && (
        <div
          className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rotate-45 border border-sky-300 bg-sky-400/40"
          style={{ left: `${position(naive, axis)}%` }}
          title={`Saf tahmin: ${pctText(naive)}`}
        />
      )}
      {value != null && (
        <div
          className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-night bg-white"
          style={{ left: `${position(value, axis)}%` }}
        />
      )}
    </div>
  );
}

function AxisLabels({ axis, reference, format }: { axis: Axis; reference: number; format: (n: number) => string }) {
  return (
    <div className="relative h-4 text-[10px] text-slate-500">
      <span className="absolute left-0">{format(axis.min)}</span>
      <span className="absolute -translate-x-1/2 font-semibold text-slate-400" style={{ left: `${position(reference, axis)}%` }}>
        {format(reference)}
      </span>
      <span className="absolute right-0">{format(axis.max)}</span>
    </div>
  );
}

function DirectionCard({ card }: { card: ModelScorecard }) {
  const models = card.direction_models;
  const axis = axisFor(models.flatMap((m) => [m.ci_low, m.ci_high, m.naive_accuracy_pct, m.accuracy_pct]), 50, { floor: 0, ceil: 100 });
  return (
    <Card title="Fiyat yönü sinyallerinin isabeti" icon={<Compass className="size-4 text-electric" />}>
      {models.length === 0 ? (
        <p className="text-sm text-slate-400">Bu ölçüm için veri yok.</p>
      ) : (
        <div className="space-y-4">
          {models.map((m) => (
            <div key={m.name} className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-semibold text-white">{m.label}</p>
                <Badge relation={ciRelation(m.ci_low, m.ci_high, 50)} reference="%50" />
              </div>
              <p className="text-xs text-slate-400">
                Isabet <span className="font-mono font-semibold text-white">{pctText(m.accuracy_pct)}</span>
                {" "}· %95 güven aralığı <span className="font-mono">{pctText(m.ci_low)} – {pctText(m.ci_high)}</span>
                {" "}· saf tahmin <span className="font-mono text-sky-300">{pctText(m.naive_accuracy_pct)}</span>
                {" "}· {m.observations.toLocaleString("tr-TR")} gözlem
              </p>
              <CiBar value={m.accuracy_pct} low={m.ci_low} high={m.ci_high} reference={50} axis={axis} naive={m.naive_accuracy_pct}
                label={`${m.label}: isabet ${pctText(m.accuracy_pct)}, güven aralığı ${pctText(m.ci_low)} ile ${pctText(m.ci_high)} arası`} />
              <p className="text-[11px] text-slate-500">{m.verdict}</p>
            </div>
          ))}
          <AxisLabels axis={axis} reference={50} format={(n) => pctText(n)} />
          <p className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
            <span><span className="mr-1 inline-block size-2 rounded-full bg-white align-middle" />Ölçülen isabet</span>
            <span><span className="mr-1 inline-block h-2 w-4 rounded-full bg-electric/40 align-middle" />%95 güven aralığı</span>
            <span><span className="mr-1 inline-block size-2 rotate-45 bg-sky-400/60 align-middle" />Saf tahmin (fiyat hep yükselir)</span>
            <span><span className="mr-1 inline-block h-3 border-l border-dashed border-slate-400 align-middle" />Yazı-tura (%50)</span>
          </p>
        </div>
      )}
    </Card>
  );
}

function StrategyCard({ card }: { card: ModelScorecard }) {
  const rows = card.strategies;
  const axis = axisFor(rows.flatMap((s) => [s.ci_low, s.ci_high, s.median_diff_pct_points]), 0, { symmetric: true, pad: 5 });
  return (
    <Card title="Stratejiler al-tut'a göre" icon={<FlaskConical className="size-4 text-electric" />}>
      {rows.length === 0 ? (
        <p className="text-sm text-slate-400">Bu ölçüm için veri yok.</p>
      ) : (
        <div className="space-y-4">
          {rows.map((s) => (
            <div key={s.name} className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-semibold text-white">{s.label}</p>
                <Badge relation={ciRelation(s.ci_low, s.ci_high, 0)} reference="Al-tut" />
              </div>
              <p className="text-xs text-slate-400">
                Medyan fark <span className="font-mono font-semibold text-white">{pointsText(s.median_diff_pct_points)}</span>
                {" "}· %95 güven aralığı <span className="font-mono">{pointsText(s.ci_low)} – {pointsText(s.ci_high)}</span>
              </p>
              <CiBar value={s.median_diff_pct_points} low={s.ci_low} high={s.ci_high} reference={0} axis={axis}
                label={`${s.label}: medyan fark ${pointsText(s.median_diff_pct_points)}`} />
              <p className="text-[11px] text-slate-500">{s.verdict}</p>
            </div>
          ))}
          <AxisLabels axis={axis} reference={0} format={(n) => pointsText(n).replace(" puan", "")} />
          <p className="text-[11px] text-slate-500">
            Fark = strateji getirisi − aynı dönemde al ve bekle (al-tut) getirisi, yüzde puan; varlıklar arası medyan.
          </p>
        </div>
      )}
    </Card>
  );
}

const VAR_VERDICT_CLS: Record<string, string> = {
  "Hedefe uygun": "border-emerald/40 bg-emerald/10 text-emerald-400",
  "Riski olduğundan az gösteriyor": "border-coral/40 bg-coral/10 text-red-400",
  "Riski olduğundan fazla gösteriyor": "border-amber-400/40 bg-amber-400/10 text-amber-300",
};

function VarRow({ v }: { v: ScorecardVarLevel }) {
  return (
    <tr className="border-b border-line/60 align-top">
      <td className="py-2 pr-2 font-semibold text-white">%{v.confidence_pct} VaR</td>
      <td className="py-2 pr-2 text-right font-mono">{pctText(v.expected_violation_pct)}</td>
      <td className="py-2 pr-2 text-right font-mono font-semibold text-white">{pctText(v.observed_violation_pct)}</td>
      <td className="py-2 pr-2 text-right font-mono text-slate-400">{pctText(v.baseline_historical_violation_pct)}</td>
      <td className="py-2 pr-2 text-right font-mono text-slate-400">{pctText(v.baseline_ewma_violation_pct)}</td>
      <td className="py-2 pr-2 text-right font-mono text-slate-400">{pValueText(v.kupiec_p)}</td>
      <td className="py-2">
        <span className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold ${VAR_VERDICT_CLS[v.verdict] ?? "border-line bg-white/5 text-slate-400"}`}>
          {v.verdict}
        </span>
        <span className="mt-0.5 block text-[10px] text-slate-500">{v.observations.toLocaleString("tr-TR")} gözlem</span>
      </td>
    </tr>
  );
}

function RiskCard({ card }: { card: ModelScorecard }) {
  return (
    <Card title="Risk (VaR) tahmininin doğruluğu" icon={<ShieldQuestionMark className="size-4 text-electric" />}>
      {card.var_levels.length === 0 ? (
        <div className="rounded-lg border border-dashed border-line px-3 py-4 text-center">
          <p className="text-sm font-semibold text-slate-300">{VAR_NOT_MEASURED}.</p>
          <p className="mt-1 text-xs text-slate-500">
            Riske Maruz Değer (VaR) tahminlerinin geçmişte ne sıklıkla aşıldığı ayrı bir çalışmada ölçülüp buraya eklenecek.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-xs leading-relaxed text-slate-400">
            İhlal: gerçekleşen kaybın modelin VaR sınırını aşması. {"İyi bir %95 VaR'da ihlal oranı yaklaşık %5, %99 VaR'da yaklaşık %1 olmalıdır; "}
            daha yüksek oran riskin olduğundan az gösterildiği anlamına gelir. Tabanlar aynı günlerde basit yöntemlerle hesaplandı.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="table-head">
                  <th className="py-2 pr-2">Seviye</th>
                  <th className="py-2 pr-2 text-right">Beklenen ihlal</th>
                  <th className="py-2 pr-2 text-right">Model</th>
                  <th className="py-2 pr-2 text-right">Tarihsel sim.</th>
                  <th className="py-2 pr-2 text-right">EWMA</th>
                  <th className="py-2 pr-2 text-right">Kupiec p</th>
                  <th className="py-2">Karar (model)</th>
                </tr>
              </thead>
              <tbody>
                {card.var_levels.map((v) => <VarRow key={v.confidence_pct} v={v} />)}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-slate-500">
            Tarihsel sim. = son 250 günün getirileri; EWMA = RiskMetrics (λ=0,94, normal dağılım). Kupiec p &lt; 0,05 ise ihlal oranı
            beklenenden anlamlı biçimde farklıdır. Yöntem ve sınırlılıklar aşağıda.
          </p>
        </div>
      )}
    </Card>
  );
}

export function ModelKarnesi() {
  const [card, setCard] = useState<ModelScorecard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback((signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    getModelKarnesi(signal)
      .then((c) => setCard(c))
      .catch((err) => {
        if ((err as Error).name !== "AbortError") setError(errorMessage(err));
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  if (loading && !card) return <Card title="Model Karnesi" icon={<ClipboardCheck className="size-4 text-electric" />}><Loading text="Model Karnesi yükleniyor…" /></Card>;
  if (error || !card) {
    return (
      <Card title="Model Karnesi" icon={<ClipboardCheck className="size-4 text-electric" />}>
        <ErrorNote text={error ?? "Model Karnesi alınamadı."} onRetry={() => load()} />
      </Card>
    );
  }

  const summary = summarizeScorecard(card);
  return (
    <div className="flex flex-col gap-4">
      <section
        className={`card flex gap-3 p-4 ${summary.tone === "uyari" ? "border-amber-400/40 bg-amber-400/[0.06]" : ""}`}
        aria-label="Özet"
      >
        <TriangleExclamationPoint className={`mt-0.5 size-5 shrink-0 ${summary.tone === "uyari" ? "text-amber-300" : "text-slate-400"}`} />
        <div className="space-y-1.5">
          <h2 className="text-sm font-semibold text-white">Model Karnesi: modeller geçmiş verilerde ne kadar isabetli?</h2>
          {summary.lines.map((line) => (
            <p key={line} className="text-sm leading-relaxed text-slate-300">{line}</p>
          ))}
          <p className="text-[11px] text-slate-500">
            Ölçüm dönemi: {shortDate(card.data_period.start)} – {shortDate(card.data_period.end)} · Karne tarihi: {shortDate(card.generated_at)}
          </p>
        </div>
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <DirectionCard card={card} />
        <StrategyCard card={card} />
      </div>
      <RiskCard card={card} />

      <Card title="Nasıl ölçüldü ve sınırlılıklar" icon={<BookOpenCheck className="size-4 text-electric" />}>
        <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-slate-300 marker:text-slate-500">
          {card.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
        <p className="mt-3 text-[11px] text-slate-500">
          Veri tarihi: {shortDate(card.data_period.start)} – {shortDate(card.data_period.end)} · Karne {shortDate(card.generated_at)} tarihinde üretildi.
        </p>
        <Disclaimer text={card.disclaimer} />
      </Card>
    </div>
  );
}
