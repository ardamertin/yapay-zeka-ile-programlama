"use client";

import { useEffect, useRef, useState } from "react";
import type { ComponentType } from "react";
import { Banknote, Euro, DollarSign, Menu, Monitor, Rows3, Settings, X } from "lucide-react";
import { useApp } from "./AppContext";

const CURRENCIES = [
  { key: "TRY" as const, label: "Türk Lirası", symbol: "₺", icon: Banknote },
  { key: "USD" as const, label: "Amerikan Doları", symbol: "$", icon: DollarSign },
  { key: "EUR" as const, label: "Euro", symbol: "€", icon: Euro },
];

const DENSITIES = [
  { key: "normal" as const, label: "Normal", icon: Monitor },
  { key: "compact" as const, label: "Kompakt", icon: Rows3 },
];
const DENSITY_KEY = "fc.density";

export interface QuickNavItem {
  id: string;
  label: string;
  icon: ComponentType<{ className?: string }>;
}

/** Sol üstteki hamburger menüsü: ayar paneli — görünüm yoğunluğu, para birimi ve hızlı sayfa geçişleri. */
export function SettingsMenu({ items, active, onNavigate }: { items: QuickNavItem[]; active: string; onNavigate: (id: string) => void }) {
  const { displayCurrency, setDisplayCurrency } = useApp();
  const [open, setOpen] = useState(false);
  const [density, setDensity] = useState<"normal" | "compact">("normal");
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let stored: string | null = null;
    try {
      stored = localStorage.getItem(DENSITY_KEY);
    } catch {}
    const initial = stored === "compact" ? "compact" : "normal";
    setDensity(initial);
    document.documentElement.classList.toggle("compact", initial === "compact");
  }, []);

  function applyDensity(d: "normal" | "compact") {
    setDensity(d);
    document.documentElement.classList.toggle("compact", d === "compact");
    try {
      localStorage.setItem(DENSITY_KEY, d);
    } catch {}
  }

  useEffect(() => {
    if (!open) return;
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="grid size-9 place-items-center rounded-xl border border-line bg-night/40 text-slate-300 transition hover:border-electric/60 hover:text-white"
        aria-label={open ? "Ayarlar menüsünü kapat" : "Ayarlar menüsünü aç"}
        aria-expanded={open}
        title="Ayarlar"
      >
        {open ? <X className="size-4" /> : <Menu className="size-4" />}
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+8px)] z-[60] w-72 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-glass/95 p-3 shadow-[0_20px_40px_-20px_rgba(0,0,0,0.9)] backdrop-blur-xl">
          <p className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Settings className="size-3.5" /> Ayarlar
          </p>

          <p className="mb-1.5 text-xs text-slate-400">Görünüm Yoğunluğu</p>
          <div className="mb-3 grid grid-cols-2 gap-1.5">
            {DENSITIES.map((d) => {
              const Icon = d.icon;
              const on = density === d.key;
              return (
                <button
                  key={d.key}
                  onClick={() => applyDensity(d.key)}
                  className={`flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                    on ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"
                  }`}
                >
                  <Icon className="size-3.5" /> {d.label}
                </button>
              );
            })}
          </div>

          <p className="mb-1.5 text-xs text-slate-400">Görünüm Para Birimi</p>
          <div className="mb-3 grid grid-cols-3 gap-1.5">
            {CURRENCIES.map((c) => {
              const Icon = c.icon;
              const on = displayCurrency === c.key;
              return (
                <button
                  key={c.key}
                  onClick={() => setDisplayCurrency(c.key)}
                  className={`flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                    on ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"
                  }`}
                >
                  <Icon className="size-3.5" /> {c.symbol}
                </button>
              );
            })}
          </div>

          <p className="mb-1.5 text-xs text-slate-400">Hızlı Geçişler</p>
          <div className="grid grid-cols-2 gap-1.5">
            {items.map((m) => {
              const Icon = m.icon;
              const on = active === m.id;
              return (
                <button
                  key={m.id}
                  onClick={() => {
                    onNavigate(m.id);
                    setOpen(false);
                  }}
                  className={`flex items-center gap-1.5 rounded-lg border px-2 py-1.5 text-left text-[11px] font-semibold transition ${
                    on ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"
                  }`}
                >
                  <Icon className="size-3.5 shrink-0" /> <span className="truncate">{m.label}</span>
                </button>
              );
            })}
          </div>

          <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
            Para birimi ve görünüm tercihleri bu cihazda saklanır.
          </p>
        </div>
      )}
    </div>
  );
}
