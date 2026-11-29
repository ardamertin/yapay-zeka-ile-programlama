"use client";

import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight, LayoutGrid, Radar, RefreshCw } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, DecisionBadge, Disclaimer, ErrorNote, Loading } from "../ui";
import { api, type Explain, type Overview, type Quote } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { pct, price } from "@/lib/format";

/** Günlük değişime göre Finviz tarzı renk skalası (−3% … +3%). */
function heatColor(change?: number): string {
  if (change == null) return "#1E293B";
  const t = Math.max(-1, Math.min(1, change / 3));
  const base = [30, 41, 59];
  const target = t >= 0 ? [16, 185, 129] : [239, 68, 68];
  const k = Math.pow(Math.abs(t), 0.7);
  const c = base.map((b, i) => Math.round(b + (target[i] - b) * k));
  return `rgb(${c.join(",")})`;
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
      <span className="max-w-full truncate text-[10px] text-white/75">{q.name}</span>
      <span className="mt-0.5 font-mono text-xs font-semibold text-white">{q.error ? "Veri yok" : pct(q.change_pct, 2, true)}</span>
    </button>
  );
}

function Legend() {
  return (
    <span className="hidden items-center gap-1 text-[10px] text-slate-500 sm:flex">
      -%3
      {[-3, -1.5, 0, 1.5, 3].map((v) => (
        <span key={v} className="h-2.5 w-4 rounded-sm" style={{ background: heatColor(v) }} />
      ))}
      +%3
    </span>
  );
}

interface RadarRow extends Explain {
  ai_score: number;
}

const POOL_CONCURRENCY = 6;

function OpportunityRadar({ onOpen }: { onOpen: (a: { symbol: string; name: string }) => void }) {
  const catalog = useFetch<Record<string, { label: string; assets: { symbol: string; name: string }[] }>>("/api/v1/market/catalog");
  const [rows, setRows] = useState<RadarRow[]>([]);
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (!catalog.data) return;
    const pool = Object.values(catalog.data).flatMap((c) => c.assets.map((a) => a.symbol));
    let alive = true;
    const results: RadarRow[] = [];
    let cursor = 0;
    setRows([]);
    setProgress({ done: 0, total: pool.length });
    const worker = async () => {
      while (alive && cursor < pool.length) {
        const sym = pool[cursor++];
        try {
          const e = await api<Explain>(`/api/v1/ai/explain/${encodeURIComponent(sym)}`);
          results.push({ ...e, ai_score: Math.round((e.composite_score + 1) * 50) });
        } catch {
          /* veri alınamayan varlık radar dışında kalır */
        }
        if (!alive) return;
        setProgress((p) => ({ ...p, done: p.done + 1 }));
        setRows([...results].sort((a, b) => b.ai_score - a.ai_score));
      }
    };
    void Promise.all(Array.from({ length: POOL_CONCURRENCY }, worker));
    return () => {
      alive = false;
    };
  }, [catalog.data, run]);

  const top = rows.slice(0, 5);
  const scanning = progress.total > 0 && progress.done < progress.total;

  return (
    <Card
      title="AI Fırsat Radarı — En İyi 5"
      icon={<Radar className="size-4 text-electric" />}
      action={
        <div className="flex items-center gap-3 text-xs text-slate-400">
          {progress.total > 0 && (
            <span>
              {scanning ? "Taranıyor" : "Taranan"}: {progress.done}/{progress.total} varlık
            </span>
          )}
          <button className="btn-ghost px-2 py-1 text-xs" disabled={scanning} onClick={() => setRun((r) => r + 1)}>
            <RefreshCw className={`size-3.5 ${scanning ? "animate-spin" : ""}`} /> Yeniden tara
          </button>
        </div>
      }
    >
      {catalog.error ? (
        <ErrorNote text={catalog.error} onRetry={catalog.reload} />
      ) : top.length === 0 && progress.total > 0 && !scanning ? (
        <ErrorNote text="Hiçbir varlık için yapay zekâ skoru üretilemedi. Veri sağlayıcısı geçici olarak yanıt vermiyor olabilir." onRetry={() => setRun((r) => r + 1)} />
      ) : top.length === 0 ? (
        <Loading text="Yapay zekâ tüm varlıkları puanlıyor…" />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="table-head">
                <th className="py-2 pr-2">Sıra</th>
                <th className="py-2 pr-2">Varlık</th>
                <th className="py-2 pr-2">AI Skoru</th>
                <th className="py-2 pr-2">Karar</th>
                <th className="py-2 pr-2">Güven</th>
                <th className="py-2 pr-2">Belirleyici Etken</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {top.map((r, i) => {
                const lead = [...r.breakdown].sort((a, b) => b.weight_pct - a.weight_pct)[0];
                return (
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
                    <td className="py-2.5 pr-2 font-mono text-slate-300">{pct(r.confidence_pct, 1)}</td>
                    <td className="py-2.5 pr-2 text-xs text-slate-400">
                      {lead.label} (%{lead.weight_pct})
                    </td>
                    <td className="py-2.5 text-right">
                      <button className="btn-ghost px-2 py-1 text-xs" onClick={() => onOpen(r)}>
                        İncele <ArrowUpRight className="size-3.5" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-slate-500">AI Skoru, XAI bileşik skorunun 0–100 ölçeğine dönüştürülmüş hâlidir (50 = nötr).</p>
          <Disclaimer text={top[0]?.disclaimer} />
        </div>
      )}
    </Card>
  );
}
