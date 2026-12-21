"use client";

import { useEffect, useMemo, useState } from "react";
import { BrainCircuit, CandlestickChart, Gauge, Search, ShoppingCart, Sparkles, Star, TriangleAlert } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, DecisionBadge, Disclaimer, Empty, ErrorNote, Loading, Skeleton, SkeletonLines, Stat } from "../ui";
import { ModelKarnesiNote } from "../ModelKarnesiNote";
import { CandleChart, type Overlays } from "../charts/CandleChart";
import { RiskConeChart } from "../charts/RiskConeChart";
import { NewsSentimentCard } from "../NewsSentimentCard";
import { api, type Anomalies, type Catalog, type ChartData, type Explain, type Forecast, type ModelScorecard, type SearchResult } from "@/lib/api";
import { varMeasuredNote } from "@/lib/modelKarnesi";
import { useFetch } from "@/lib/hooks";
import { money, num, pct, price, trendClass } from "@/lib/format";
import { SIGNAL_STRENGTH_LABEL, SIGNAL_STRENGTH_NOTE, signalStrength, upScenarioText } from "@/lib/signalText";
import { CachedDataTag } from "@/components/CachedDataTag";

const CATEGORY_TABS = [
  { key: "bist", label: "BIST 100" },
  { key: "abd", label: "ABD Devleri" },
  { key: "endeksler", label: "Küresel Endeksler" },
  { key: "emtia_doviz", label: "Emtia & Döviz" },
  { key: "kripto", label: "Kripto" },
  { key: "ozel", label: "Özel Sembol Arama" },
];

const PERIODS = [
  { value: "1mo", label: "1 Ay" },
  { value: "3mo", label: "3 Ay" },
  { value: "6mo", label: "6 Ay" },
  { value: "1y", label: "1 Yıl" },
  { value: "2y", label: "2 Yıl" },
  { value: "5y", label: "5 Yıl" },
];

const OVERLAY_LABELS: { key: keyof Overlays; label: string; color: string }[] = [
  { key: "ema9", label: "EMA 9", color: "var(--t-chart-1)" },
  { key: "ema21", label: "EMA 21", color: "var(--t-chart-2)" },
  { key: "bollinger", label: "Bollinger Bantları", color: "var(--t-chart-3)" },
  { key: "anomalies", label: "Anomali İşaretçileri", color: "var(--t-down)" },
  { key: "volume", label: "Hacim", color: "var(--t-muted)" },
];

export function MarketTerminal({ onTrade }: { onTrade: () => void }) {
  const { selected, selectAsset, toggleWatchlist, isWatchlisted } = useApp();
  const [category, setCategory] = useState("bist");
  const [period, setPeriod] = useState("1y");
  const [overlays, setOverlays] = useState<Overlays>({ ema9: true, ema21: true, bollinger: true, anomalies: true, volume: true });
  const catalog = useFetch<Catalog>("/api/v1/market/catalog");

  const sym = encodeURIComponent(selected.symbol);
  const chart = useFetch<ChartData>(`/api/v1/market/chart/${sym}?period=${period}&interval=1d`, 60_000);
  const anomalies = useFetch<Anomalies>(`/api/v1/ai/anomalies/${sym}?period=${period}`);

  useEffect(() => {
    if (chart.data?.name && chart.data.name !== selected.name && chart.data.symbol === selected.symbol) {
      selectAsset({ symbol: selected.symbol, name: chart.data.name });
    }
  }, [chart.data, selected, selectAsset]);

  const q = chart.data?.quote;

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap gap-1.5">
          {CATEGORY_TABS.map((c) => (
            <button
              key={c.key}
              onClick={() => setCategory(c.key)}
              className={`chip ${category === c.key ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"}`}
            >
              {c.key === "ozel" && <Search className="mr-1 inline size-3" />}
              {c.label}
            </button>
          ))}
        </div>
        <div className="mt-3">
          {category === "ozel" ? (
            <TickerSearch onPick={(s) => selectAsset(s)} />
          ) : catalog.loading ? (
            <Loading text="Varlık listesi yükleniyor…" className="py-3" />
          ) : catalog.error ? (
            <ErrorNote text={catalog.error} onRetry={catalog.reload} />
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {catalog.data?.[category]?.assets.map((a) => (
                <button
                  key={a.symbol}
                  onClick={() => selectAsset(a)}
                  title={a.name}
                  className={`rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
                    selected.symbol === a.symbol ? "border-electric bg-electric/10 text-white" : "border-line bg-night/40 text-slate-300 hover:border-slate-600"
                  }`}
                >
                  <span className="block font-mono font-semibold">{a.symbol.replace(".IS", "")}</span>
                  <span className={`block max-w-[140px] truncate text-[10px] ${selected.symbol === a.symbol ? "text-slate-300" : "text-slate-500"}`}>{a.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </Card>

      <Card>
        <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <CandlestickChart className="size-5 text-electric" />
              <h2 className="truncate text-lg font-bold text-white">{chart.data?.name ?? selected.name}</h2>
              <span className="rounded-md border border-line px-1.5 py-0.5 font-mono text-xs text-slate-400">{selected.symbol}</span>
              <CachedDataTag state={chart} />
              {chart.data && <span className="text-xs text-slate-500">{chart.data.category} · {chart.data.currency}</span>}
              <button
                onClick={() => toggleWatchlist(selected.symbol)}
                title={isWatchlisted(selected.symbol) ? "İzleme listesinden çıkar" : "İzleme listesine ekle"}
                aria-label={isWatchlisted(selected.symbol) ? "İzleme listesinden çıkar" : "İzleme listesine ekle"}
                className="text-slate-500 transition hover:text-electric"
              >
                <Star className={`size-4 ${isWatchlisted(selected.symbol) ? "fill-electric text-electric" : ""}`} />
              </button>
            </div>
            {q && (
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                <span className="font-mono text-2xl font-semibold tabular-nums text-white">{price(q.price)}</span>
                <span className={`font-mono text-sm font-semibold ${trendClass(q.change)}`}>
                  {q.change != null && q.change > 0 ? "+" : ""}{price(q.change)} ({pct(q.change_pct, 2, true)})
                </span>
                <span className="text-xs text-slate-500">Günlük değişim</span>
              </div>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-lg border border-line bg-night/60 p-0.5">
              {PERIODS.map((p) => (
                <button
                  key={p.value}
                  onClick={() => setPeriod(p.value)}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${period === p.value ? "bg-electric text-on-accent" : "text-slate-400 hover:text-white"}`}
                >
                  {p.label}
                </button>
              ))}
            </div>
            <button className="btn-buy py-1.5 text-xs" onClick={onTrade}>
              <ShoppingCart className="size-3.5" /> Al / Sat
            </button>
          </div>
        </div>

        <div className="mb-2 flex flex-wrap gap-1.5">
          {OVERLAY_LABELS.map((o) => (
            <button
              key={o.key}
              onClick={() => setOverlays((v) => ({ ...v, [o.key]: !v[o.key] }))}
              className={`chip flex items-center gap-1.5 ${overlays[o.key] ? "border-slate-600 text-slate-200" : "border-line text-slate-500 line-through"}`}
            >
              <span className="size-2 rounded-full" style={{ background: o.color }} />
              {o.label}
            </button>
          ))}
        </div>

        {chart.loading && !chart.data ? (
          <Skeleton className="h-[460px] w-full" />
        ) : chart.error && !chart.data ? (
          <ErrorNote text={chart.error} onRetry={chart.reload} />
        ) : chart.data ? (
          <CandleChart data={chart.data} markers={anomalies.data?.markers ?? []} overlays={overlays} />
        ) : null}

        <p className="mt-2 flex items-start gap-1.5 text-xs text-slate-400">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-amber-400" />
          {anomalies.loading
            ? "Isolation Forest anomali taraması yapılıyor…"
            : anomalies.error
              ? `Anomali analizi yapılamadı: ${anomalies.error}`
              : anomalies.data
                ? `Isolation Forest: ${anomalies.data.summary}`
                : null}
        </p>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <XaiPanel symbol={selected.symbol} />
        <RiskPanel symbol={selected.symbol} chart={chart.data} />
      </div>

      <NewsSentimentCard symbol={selected.symbol} />
    </div>
  );
}

function TickerSearch({ onPick }: { onPick: (a: { symbol: string; name: string }) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [state, setState] = useState<"bos" | "yukleniyor" | "hazir" | "hata">("bos");
  const [error, setError] = useState("");

  useEffect(() => {
    const term = query.trim();
    if (!term) {
      setResults([]);
      setState("bos");
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      setState("yukleniyor");
      api<{ results: SearchResult[] }>(`/api/v1/market/search?q=${encodeURIComponent(term)}&limit=12`, { signal: ctrl.signal })
        .then((r) => {
          setResults(r.results);
          setState("hazir");
        })
        .catch((err) => {
          if (err.name === "AbortError") return;
          setError(err.message);
          setState("hata");
        });
    }, 350);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [query]);

  return (
    <div>
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-500" />
        <input
          className="input pl-9"
          placeholder="Sembol veya şirket adı arayın (ör. AAPL, Aselsan, ETH)"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && query.trim()) onPick({ symbol: query.trim().toUpperCase(), name: query.trim().toUpperCase() });
          }}
        />
      </div>
      {state === "yukleniyor" && <Loading text="Aranıyor…" className="py-3" />}
      {state === "hata" && <p className="mt-2 text-xs text-red-400">{error}</p>}
      {state === "hazir" && results.length === 0 && <p className="mt-2 text-xs text-slate-500">Sonuç bulunamadı. Sembolü doğrudan yazıp Enter tuşuna basabilirsiniz.</p>}
      {results.length > 0 && (
        <ul className="mt-2 grid gap-1 sm:grid-cols-2">
          {results.map((r) => (
            <li key={r.symbol}>
              <button
                onClick={() => onPick({ symbol: r.symbol, name: r.name })}
                className="flex w-full items-center justify-between gap-2 rounded-lg border border-line bg-night/40 px-3 py-2 text-left text-xs hover:border-electric/60"
              >
                <span className="min-w-0">
                  <span className="block font-mono font-semibold text-white">{r.symbol}</span>
                  <span className="block truncate text-slate-400">{r.name}</span>
                </span>
                <span className="shrink-0 text-[10px] text-slate-500">{r.source === "katalog" ? r.exchange : [r.exchange, r.type].filter(Boolean).join(" · ")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function XaiPanel({ symbol }: { symbol: string }) {
  const { data, error, loading, refreshing, fromCache, reload } = useFetch<Explain>(`/api/v1/ai/explain/${encodeURIComponent(symbol)}`);
  const pending = Boolean(data?.sentiment_pending);
  // Haber duygusu sunucuda arka planda hesaplanıyor: birkaç saniye sonra kararı sessizce güncelle.
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(reload, 6000);
    return () => clearTimeout(t);
  }, [pending, reload, data]);
  return (
    <Card title="Deneysel Model Sinyali — Etken Kırılımı" icon={<BrainCircuit className="size-4 text-electric" />} badge={<CachedDataTag state={{ fromCache, error }} />}>
      {loading ? (
        <SkeletonLines lines={5} label="Model sinyali hesaplanıyor…" />
      ) : error ? (
        <ErrorNote text={error} onRetry={reload} />
      ) : data ? (
        <>
          <div className="mb-4 flex items-center gap-4 rounded-xl border border-line bg-night/50 p-3">
            <DecisionBadge decision={data.decision} className="px-3 py-1.5 text-lg" />
            <div className="flex-1">
              <div className="flex justify-between text-xs text-slate-400">
                <span title={SIGNAL_STRENGTH_NOTE}>{SIGNAL_STRENGTH_LABEL} <span className="text-slate-500">({SIGNAL_STRENGTH_NOTE.replace(/\.$/, "")})</span></span>
                <span className="font-mono text-slate-200">{signalStrength(data.confidence_pct)}</span>
              </div>
              <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-line">
                <div
                  className={`h-full rounded-full ${data.decision === "AL" ? "bg-emerald" : data.decision === "SAT" ? "bg-coral" : "bg-amber-400"}`}
                  style={{ width: `${data.confidence_pct}%` }}
                />
              </div>
              <p className="mt-1.5 text-[11px] text-slate-500">Bileşik skor: {num(data.composite_score, 2)} (−1 ile +1 arası)</p>
            </div>
          </div>
          {pending && (
            <p className="mb-3 flex items-center gap-2 rounded-lg border border-electric/30 bg-electric/10 px-3 py-2 text-[11px] text-amber-200">
              <span className="size-1.5 animate-pulse rounded-full bg-electric" />
              Haber duygusu analizi arka planda hazırlanıyor; birkaç saniye içinde karara eklenecek{refreshing ? "…" : "."}
            </p>
          )}
          <ul className="space-y-3">
            {data.breakdown.map((b) => (
              <li key={b.key}>
                <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-slate-200">{b.label}</span>
                  <span className="flex items-center gap-2">
                    <span className={b.impact === "Olumlu" ? "text-emerald-400" : b.impact === "Olumsuz" ? "text-red-400" : "text-slate-400"}>{b.impact}</span>
                    <span className="font-mono text-slate-300">%{b.weight_pct}</span>
                  </span>
                </div>
                <div className="relative h-2 rounded-full bg-line" title={`Skor: ${num(b.score, 2)}`}>
                  <div className="absolute left-1/2 top-[-2px] h-3 w-px bg-slate-500" />
                  <div
                    className={`absolute top-0 h-full rounded-full ${b.score >= 0 ? "bg-emerald" : "bg-coral"}`}
                    style={b.score >= 0 ? { left: "50%", width: `${Math.min(1, b.score) * 50}%` } : { right: "50%", width: `${Math.min(1, -b.score) * 50}%` }}
                  />
                </div>
                <p className="mt-1 text-[11px] leading-snug text-slate-500">{b.explanation}</p>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs leading-relaxed text-slate-300">{data.summary}</p>
          <ModelKarnesiNote className="mt-2" />
          <Disclaimer text={data.disclaimer} />
        </>
      ) : null}
    </Card>
  );
}

function RiskPanel({ symbol, chart }: { symbol: string; chart: ChartData | null }) {
  const [horizon, setHorizon] = useState(30);
  const { data, error, loading, fromCache, reload } = useFetch<Forecast>(`/api/v1/ai/forecast/${encodeURIComponent(symbol)}?horizon=${horizon}&investment=10000`);
  const { data: scorecard } = useFetch<ModelScorecard>("/api/v1/model-karnesi");
  const varNote = varMeasuredNote(scorecard?.var_levels);
  const history = useMemo(
    () => (chart && chart.symbol === symbol ? chart.candles.slice(-60).map((c) => ({ time: c.time, value: c.close })) : []),
    [chart, symbol],
  );

  return (
    <Card
      title="Monte Carlo Risk Konisi"
      badge={<CachedDataTag state={{ fromCache, error }} />}
      icon={<Gauge className="size-4 text-electric" />}
      action={
        <select className="input w-auto py-1 text-xs" value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} aria-label="Tahmin ufku">
          {[10, 30, 60, 90].map((h) => (
            <option key={h} value={h}>
              {h} gün
            </option>
          ))}
        </select>
      }
    >
      {loading ? (
        <div className="space-y-3">
          <Skeleton className="h-[220px] w-full" />
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}
          </div>
          <span className="sr-only">{num(1000, 0)} senaryo simüle ediliyor…</span>
        </div>
      ) : error ? (
        <ErrorNote text={error} onRetry={reload} />
      ) : data ? (
        <>
          <p className="mb-2 flex items-center gap-1.5 text-xs text-slate-400">
            <Sparkles className="size-3.5 text-electric" />
            {num(data.simulations, 0)} senaryo · {data.horizon_days} günlük ufuk ·{" "}
            <b className={data.probability_up_pct >= 50 ? "text-emerald-400" : "text-red-400"}>{upScenarioText(data.probability_up_pct)}</b>
          </p>
          {history.length > 0 ? <RiskConeChart history={history} forecast={data} /> : <Empty text="Geçmiş fiyat verisi bekleniyor…" />}
          <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-slate-500">
            <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm" style={{ background: "color-mix(in srgb, var(--t-accent) 16%, var(--t-card))" }} /> %5–%95 aralığı</span>
            <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm" style={{ background: "color-mix(in srgb, var(--t-accent) 32%, var(--t-card))" }} /> %25–%75 aralığı</span>
            <span className="flex items-center gap-1"><span className="h-0.5 w-3 bg-emerald" /> Medyan senaryo</span>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="VaR %95" value={pct(data.risk.var_95_pct)} tone="text-red-400" hint="%95 güven düzeyinde ufuk sonunda beklenen en kötü kayıp" />
            <Stat label="CVaR %95" value={pct(data.risk.cvar_95_pct)} tone="text-red-400" hint="En kötü %5'lik senaryoların ortalama kaybı" />
            <Stat label="Yükselişli Senaryolar" value={pct(data.probability_up_pct, 1)} tone="text-emerald-400" hint={`${upScenarioText(data.probability_up_pct)}; olasılık tahmini değildir`} />
            <Stat label="Beklenen Fiyat" value={price(data.expected_price)} hint={`Medyan getiri ${pct(data.expected_return_pct, 2, true)}`} />
          </div>
          {data.risk.var_95_amount != null && (
            <p className="mt-2 rounded-lg border border-coral/25 bg-coral/10 px-3 py-2 text-xs text-red-300">
              {money(data.risk.investment, data.currency)} tutarındaki bir yatırım için modele göre %95 Riske Maruz Değer (VaR):{" "}
              <b>{money(data.risk.var_95_amount, data.currency)}</b>
              <span className="mt-1 block text-red-200/80">
                {varNote
                  ? `Not: 30 günlük ufukta ${varNote}. Ayrıntı Model Karnesi'nde.`
                  : "Not: bu VaR tahmininin doğruluğu henüz ölçülmedi."}
              </span>
            </p>
          )}
          <p className="mt-3 text-xs leading-relaxed text-slate-300">{data.summary}</p>
          <ModelKarnesiNote className="mt-2" />
          <Disclaimer text={data.disclaimer} />
        </>
      ) : null}
    </Card>
  );
}
