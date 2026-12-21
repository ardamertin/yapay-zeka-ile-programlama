"use client";

import { useEffect, useMemo } from "react";
import { ArrowUpRight, LayoutGrid, Radar as RadarIcon, RefreshCw } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, DecisionBadge, Disclaimer, ErrorNote, Loading, Skeleton } from "../ui";
import { ModelKarnesiNote } from "../ModelKarnesiNote";
import { type Overview, type Quote, type Radar } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { pct, price } from "@/lib/format";
import { SIGNAL_STRENGTH_LABEL, SIGNAL_STRENGTH_NOTE, signalStrength } from "@/lib/signalText";
import { CachedDataTag } from "@/components/CachedDataTag";

/**
 * Günlük değişime göre Finviz tarzı renk skalası (−3% … +3%); tema zemininden yükseliş/düşüş rengine karışır.
 * Karışım üst sınırı, kutucuktaki beyaz metnin iki temada da WCAG AA (≥ 4.5:1) kalmasını sağlar.
 */
function heatColor(change?: number | null): string {
  if (change == null) return "var(--t-line)";
  const t = Math.max(-1, Math.min(1, change / 3));
  const k = Math.round(12 + Math.pow(Math.abs(t), 0.7) * 46);
  return `color-mix(in srgb, var(${t >= 0 ? "--t-up" : "--t-down"}) ${k}%, var(--t-bg))`;
}

export function HeatmapRadar({ onOpen }: { onOpen: () => void }) {
  const overview = useFetch<Overview>("/api/v1/market/overview", 60_000);
  const { selectAsset } = useApp();
  const open = (q: { symbol: string; name: string }) => {
    selectAsset({ symbol: q.symbol, name: q.name });
    onOpen();
  };

  const stats = useMemo(() => {
    const all = Object.values(overview.data ?? {}).flatMap((c) => c.quotes).filter((q) => q.change_pct != null);
    return { up: all.filter((q) => q.change_pct! > 0).length, down: all.filter((q) => q.change_pct! < 0).length, total: all.length };
  }, [overview.data]);

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Küresel Isı Haritası"
        badge={<CachedDataTag state={overview} />}
        icon={<LayoutGrid className="size-4 text-electric" />}
        action={
          stats.total > 0 && (
            <div className="flex items-center gap-3 text-xs">
              <span className="text-emerald-400">▲ {stats.up} yükselen</span>
              <span className="text-red-400">▼ {stats.down} düşen</span>
              <Legend />
            </div>
          )
        }
      >
        {overview.loading && !overview.data ? (
          <Loading text="Küresel piyasalar taranıyor…" />
        ) : overview.error && !overview.data ? (
          <ErrorNote text={overview.error} onRetry={overview.reload} />
        ) : (
          <div className="space-y-3">
            {Object.entries(overview.data ?? {}).map(([key, cat]) => (
              <div key={key}>
                <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{cat.label}</p>
                <div className="flex flex-wrap gap-1">
                  {cat.quotes.map((q) => (
                    <Tile key={q.symbol} q={q} onClick={() => open(q)} />
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <OpportunityRadar onOpen={open} />
    </div>
  );
}

function Tile({ q, onClick }: { q: Quote; onClick: () => void }) {
  const big = Math.abs(q.change_pct ?? 0) >= 2;
  return (
    <button
      onClick={onClick}
      title={q.error ? q.error : `${q.name} · ${price(q.price)} ${q.currency ?? ""}`}
      className={`flex min-h-[74px] grow basis-[118px] flex-col items-center justify-center rounded-md px-2 py-2 text-center ring-white/40 transition hover:ring-2 ${big ? "basis-[150px]" : ""}`}
      style={{ background: heatColor(q.change_pct) }}
    >
      <span className="font-mono text-sm font-bold text-white drop-shadow">{q.symbol.replace(".IS", "").replace("=X", "").replace("=F", "")}</span>
      <span className="max-w-full truncate text-[10px] text-white">{q.name}</span>
      <span className="mt-0.5 font-mono text-xs font-semibold text-white">{q.error ? "Veri yok" : pct(q.change_pct, 2, true)}</span>
    </button>
  );
}

function Legend() {
  return (
    <span className="hidden items-center gap-1 text-[10px] text-slate-500 sm:flex">
      −%3
      {[-3, -1.5, 0, 1.5, 3].map((v) => (
        <span key={v} className="h-2.5 w-4 rounded-sm" style={{ background: heatColor(v) }} />
      ))}
      +%3
    </span>
  );
}

function OpportunityRadar({ onOpen }: { onOpen: (a: { symbol: string; name: string }) => void }) {
  // Tüm katalog tek istekte sunucuda taranır (IP başına AI hız sınırına takılmamak için).
  const { data, error, loading, refreshing, fromCache, reload } = useFetch<Radar>("/api/v1/ai/radar?limit=5");
  // Haber duyguları sunucuda hazırlanırken geçici sonuç gösterilir; hazır olunca radar sessizce güncellenir.
  const pending = Boolean(data?.sentiment_pending);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(reload, 10_000);
    return () => clearTimeout(t);
  }, [pending, reload, data]);
  const top = data?.rankings ?? [];

  return (
    <Card
      title="Deneysel Sinyal Radarı — Skoru En Yüksek 5"
      badge={<CachedDataTag state={{ fromCache, error }} />}
      icon={<RadarIcon className="size-4 text-electric" />}
      action={
        <div className="flex items-center gap-3 text-xs text-slate-400">
          {data && (
            <span>
              Taranan: {data.scored}/{data.scanned} varlık
            </span>
          )}
          <button className="btn-ghost px-2 py-1 text-xs" disabled={loading || refreshing} onClick={reload}>
            <RefreshCw className={`size-3.5 ${loading || refreshing ? "animate-spin" : ""}`} /> Yeniden tara
          </button>
        </div>
      }
    >
      {loading && !data ? (
        <div className="space-y-2" role="status" aria-label="Yapay zekâ tüm varlıkları puanlıyor…">
          {[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
        </div>
      ) : error && !data ? (
        <ErrorNote text={error} onRetry={reload} />
      ) : top.length === 0 ? (
        <ErrorNote text="Hiçbir varlık için yapay zekâ skoru üretilemedi. Veri sağlayıcısı geçici olarak yanıt vermiyor olabilir." onRetry={reload} />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="table-head">
                <th className="py-2 pr-2">Sıra</th>
                <th className="py-2 pr-2">Varlık</th>
                <th className="py-2 pr-2">AI Skoru</th>
                <th className="py-2 pr-2">Karar</th>
                <th className="py-2 pr-2" title={SIGNAL_STRENGTH_NOTE}>{SIGNAL_STRENGTH_LABEL}</th>
                <th className="py-2 pr-2">Belirleyici Etken</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {top.map((r, i) => (
                <tr key={r.symbol} className="border-b border-line/60 last:border-0">
                  <td className="py-2.5 pr-2 font-mono text-slate-400">#{i + 1}</td>
                  <td className="py-2.5 pr-2">
                    <p className="font-mono font-semibold text-white">{r.symbol}</p>
                    <p className="max-w-[180px] truncate text-xs text-slate-500">{r.name}</p>
                  </td>
                  <td className="py-2.5 pr-2">
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-20 overflow-hidden rounded-full bg-line">
                        <div className="h-full rounded-full bg-gradient-to-r from-electric to-emerald" style={{ width: `${r.ai_score}%` }} />
                      </div>
                      <span className="font-mono font-semibold text-white">{r.ai_score}</span>
                    </div>
                  </td>
                  <td className="py-2.5 pr-2"><DecisionBadge decision={r.decision} /></td>
                  <td className="py-2.5 pr-2 font-mono text-slate-300">{signalStrength(r.confidence_pct)}</td>
                  <td className="py-2.5 pr-2 text-xs text-slate-400">
                    {r.top_factor.label} (%{r.top_factor.weight_pct})
                  </td>
                  <td className="py-2.5 text-right">
                    <button className="btn-ghost px-2 py-1 text-xs" onClick={() => onOpen(r)}>
                      İncele <ArrowUpRight className="size-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-slate-500">
            {data?.note}
            {pending && " Haber duygusu etkenleri arka planda ekleniyor; sıralama birkaç saniye içinde güncellenecek."}
          </p>
          <ModelKarnesiNote className="mt-2" />
          <Disclaimer text={data?.disclaimer} />
        </div>
      )}
    </Card>
  );
}
