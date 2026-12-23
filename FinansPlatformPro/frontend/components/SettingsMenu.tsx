"use client";

import { useEffect, useRef, useState } from "react";
import type { ComponentType } from "react";
import { Banknote, Euro, DollarSign, Menu, Monitor, Rows3, Settings, X } from "lucide-react";
import { THEMES } from "@/lib/theme";
import { useApp } from "./AppContext";

export const CURRENCY_OPTIONS = [
  { key: "TRY" as const, label: "Türk Lirası", symbol: "₺", icon: Banknote },
  { key: "USD" as const, label: "Amerikan Doları", symbol: "$", icon: DollarSign },
  { key: "EUR" as const, label: "Euro", symbol: "€", icon: Euro },
];

export const DENSITY_OPTIONS = [
  { key: "normal" as const, label: "Normal", icon: Monitor },
  { key: "compact" as const, label: "Kompakt", icon: Rows3 },
];

export interface QuickNavItem {
  id: string;
  label: string;
  icon: ComponentType<{ className?: string }>;
}

/** Sol üstteki hamburger menüsü: ayar paneli — görünüm yoğunluğu, para birimi ve hızlı sayfa geçişleri. */
export function SettingsMenu({ items, active, onNavigate }: { items: QuickNavItem[]; active: string; onNavigate: (id: string) => void }) {
  const { displayCurrency, setDisplayCurrency, theme, setTheme, density, setDensity } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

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
        className="grid size-10 place-items-center rounded-xl lg:size-9 border border-line bg-night/40 text-slate-300 transition hover:border-electric/60 hover:text-white"
        aria-label={open ? "Ayarlar menüsünü kapat" : "Ayarlar menüsünü aç"}
        aria-expanded={open}
        title="Ayarlar"
      >
        {open ? <X className="size-4" /> : <Menu className="size-4" />}
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+8px)] z-[60] w-72 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-glass/95 p-3 shadow-pop backdrop-blur-xl">
          <p className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Settings className="size-3.5" /> Ayarlar
          </p>

          <p className="mb-1.5 text-xs text-slate-400" id="tema-secimi">Tema</p>
          <div className="mb-3 grid grid-cols-2 gap-1.5" role="radiogroup" aria-labelledby="tema-secimi">
            {THEMES.map((t) => {
              const on = theme === t.id;
              return (
                <button
                  key={t.id}
                  role="radio"
                  aria-checked={on}
                  onClick={() => setTheme(t.id)}
                  className={`flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                    on ? "border-electric bg-electric/15 text-fg" : "border-line text-slate-400 hover:text-fg"
                  }`}
                >
                  <span data-theme={t.id} className="bg-accent-grad size-3.5 rounded-full ring-1 ring-line" aria-hidden /> {t.label}
                </button>
              );
            })}
          </div>

          <p className="mb-1.5 text-xs text-slate-400">Görünüm Yoğunluğu</p>
          <div className="mb-3 grid grid-cols-2 gap-1.5">
            {DENSITY_OPTIONS.map((d) => {
              const Icon = d.icon;
              const on = density === d.key;
              return (
                <button
                  key={d.key}
                  onClick={() => setDensity(d.key)}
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
            {CURRENCY_OPTIONS.map((c) => {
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
            Tema, yoğunluk ve para birimi profilinize özel olarak bu cihazda saklanır.
          </p>
        </div>
      )}
    </div>
  );
}
