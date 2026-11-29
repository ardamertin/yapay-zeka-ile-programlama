"use client";

import { useEffect, useRef, useState } from "react";
import { TrendingDown, TrendingUp } from "lucide-react";
import { api, type Quote } from "@/lib/api";
import { pct, price } from "@/lib/format";

const TICKER: { symbol: string; label: string }[] = [
  { symbol: "XU100.IS", label: "BIST 100" },
  { symbol: "THYAO.IS", label: "THYAO" },
  { symbol: "NVDA", label: "NVDA" },
  { symbol: "TSLA", label: "TSLA" },
  { symbol: "GC=F", label: "Ons Altın" },
  { symbol: "GRAM-ALTIN", label: "Gram Altın" },
  { symbol: "USDTRY=X", label: "USD/TRY" },
  { symbol: "BTC-USD", label: "BTC-USD" },
];

const REFRESH_MS = 30_000;

export function MarketTicker() {
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [flash, setFlash] = useState<Record<string, "up" | "down">>({});
  const prev = useRef<Record<string, number>>({});

  useEffect(() => {
    let alive = true;
    const load = async () => {
      const results = await Promise.allSettled(TICKER.map((t) => api<Quote>(`/api/v1/market/quote/${encodeURIComponent(t.symbol)}`)));
      if (!alive) return;
      const next: Record<string, Quote> = {};
      const flashes: Record<string, "up" | "down"> = {};
      results.forEach((r, i) => {
        if (r.status !== "fulfilled") return;
        const q = r.value;
        const sym = TICKER[i].symbol;
        next[sym] = q;
        const before = prev.current[sym];
        if (before != null && q.price != null && q.price !== before) flashes[sym] = q.price > before ? "up" : "down";
        if (q.price != null) prev.current[sym] = q.price;
      });
      setQuotes((old) => ({ ...old, ...next }));
      setFlash(flashes);
    };
    void load();
    const t = setInterval(load, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  const items = TICKER.map((t) => {
    const q = quotes[t.symbol];
    const ch = q?.change_pct;
    const up = (ch ?? 0) >= 0;
    return (
      <div
        key={t.symbol}
        className={`flex shrink-0 items-center gap-2.5 rounded-md px-4 py-1.5 ${flash[t.symbol] === "up" ? "flash-up" : flash[t.symbol] === "down" ? "flash-down" : ""}`}
      >
        <span className="text-xs font-semibold text-slate-300">{t.label}</span>
        <span className="font-mono text-sm tabular-nums text-white">{q?.price != null ? price(q.price) : "…"}</span>
        {ch != null && (
          <span className={`badge ${up ? "bg-emerald/15 text-emerald-400" : "bg-coral/15 text-red-400"}`}>
            {up ? <TrendingUp className="size-3" /> : <TrendingDown className="size-3" />}
            {pct(ch, 2, true)}
          </span>
        )}
      </div>
    );
  });

  return (
    <div className="relative overflow-hidden border-b border-line bg-night/90" aria-label="Canlı piyasa şeridi">
      <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-16 bg-gradient-to-r from-night to-transparent" />
      <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-16 bg-gradient-to-l from-night to-transparent" />
      <div className="ticker-track flex w-max items-center py-1">
        <div className="flex items-center divide-x divide-line">{items}</div>
        <div className="flex items-center divide-x divide-line" aria-hidden>{items}</div>
      </div>
    </div>
  );
}
