"use client";

import { useEffect, useRef, useState } from "react";
import { TrendingDown, TrendingUp } from "lucide-react";
import { api, type Quote } from "@/lib/api";
import { pct, price } from "@/lib/format";
import { readCache, writeCache } from "@/lib/cache";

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
  const [quotes, setQuotes] = useState<Record<string, Quote>>(() => readCache<Record<string, Quote>>("ticker")?.value ?? {});
  const [flash, setFlash] = useState<Record<string, "up" | "down">>({});
  const prev = useRef<Record<string, number>>({});

  useEffect(() => {
    let alive = true;
    // Her sembol bağımsız istenir: yavaş bir kaynak diğerlerinin şeride düşmesini bekletmez.
    const load = () => {
      TICKER.forEach(({ symbol }) => {
        api<Quote>(`/api/v1/market/quote/${encodeURIComponent(symbol)}`)
          .then((q) => {
            if (!alive) return;
            const before = prev.current[symbol];
            if (before != null && q.price != null && q.price !== before) {
              const dir = q.price > before ? "up" : "down";
              setFlash((f) => ({ ...f, [symbol]: dir }));
            }
            if (q.price != null) prev.current[symbol] = q.price;
            setQuotes((old) => {
              const merged = { ...old, [symbol]: q };
              writeCache("ticker", merged);
              return merged;
            });
          })
          .catch(() => {
            /* tek sembol hatası şeridi etkilemez */
          });
      });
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
