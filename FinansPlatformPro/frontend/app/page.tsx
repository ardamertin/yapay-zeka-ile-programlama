"use client";

import { useState } from "react";
import { Activity, BrainCircuit, CandlestickChart, LayoutGrid, PieChart, ShieldAlert, Trophy, Wallet } from "lucide-react";
import { useApp } from "@/components/AppContext";
import { AuthGate, AuthSplash } from "@/components/AuthGate";
import { MarketTicker } from "@/components/MarketTicker";
import { Sidebar } from "@/components/Sidebar";
import { MarketTerminal } from "@/components/modules/MarketTerminal";
import { HeatmapRadar } from "@/components/modules/HeatmapRadar";
import { TradingDesk } from "@/components/modules/TradingDesk";
import { Optimizer } from "@/components/modules/Optimizer";
import { League } from "@/components/modules/League";

const MODULES = [
  { id: "terminal", label: "Canlı Piyasa", hint: "TradingView Terminal", icon: CandlestickChart },
  { id: "radar", label: "Isı Haritası", hint: "AI Fırsat Radarı", icon: LayoutGrid },
  { id: "trade", label: "Alım-Satım", hint: "Çift Kasa Portföyü", icon: Wallet },
  { id: "optimizer", label: "Markowitz", hint: "Akıllı Portföy", icon: PieChart },
  { id: "league", label: "Yatırımcı Ligi", hint: "Portföy Kopyalama", icon: Trophy },
] as const;
type ModuleId = (typeof MODULES)[number]["id"];

export default function Home() {
  const { authReady, user } = useApp();
  // Tam üyelik duvarı: oturum yoksa platformun hiçbir bileşeni (ve dolayısıyla korumalı API isteği) yüklenmez.
  if (!authReady) return <AuthSplash />;
  if (!user) return <AuthGate />;
  return <Dashboard />;
}

function Dashboard() {
  const { appName, config, backendOnline } = useApp();
  const [active, setActive] = useState<ModuleId>("terminal");

  return (
    <div className="flex min-h-screen flex-col">
      <MarketTicker />

      <header className="border-b border-line bg-night/70 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1680px] flex-wrap items-center justify-between gap-3 px-4 py-3 lg:px-6">
          <div className="flex items-center gap-3">
            <div className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-electric to-emerald shadow-[0_0_24px_-4px_rgba(59,130,246,0.8)]">
              <Activity className="size-5 text-white" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-white">{appName}</h1>
              <p className="text-[11px] text-slate-400">Yapay Zekâ Destekli Finans Terminali</p>
            </div>
          </div>
          <div className="flex items-center gap-3 text-xs">
            <span className="hidden items-center gap-1.5 text-slate-400 sm:flex">
              <BrainCircuit className="size-3.5 text-electric" /> XAI · Monte Carlo · Isolation Forest
            </span>
            <span
              className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium ${
                backendOnline ? "border-emerald/40 text-emerald-400" : "border-coral/40 text-red-400"
              }`}
            >
              <span className={`size-1.5 rounded-full ${backendOnline ? "animate-pulse bg-emerald" : "bg-coral"}`} />
              {backendOnline ? "Canlı bağlantı" : "Sunucuya ulaşılamıyor"}
            </span>
          </div>
        </div>
      </header>

      <div className="mx-auto grid w-full max-w-[1680px] flex-1 gap-4 px-4 py-4 lg:grid-cols-[320px_minmax(0,1fr)] lg:px-6">
        <Sidebar />

        <main className="flex min-w-0 flex-col gap-4">
          <nav className="card flex gap-1 overflow-x-auto p-1.5" aria-label="Terminal modülleri">
            {MODULES.map((m, i) => {
              const Icon = m.icon;
              const on = active === m.id;
              return (
                <button
                  key={m.id}
                  onClick={() => setActive(m.id)}
                  className={`flex min-w-[150px] flex-1 items-center gap-2.5 rounded-xl px-3 py-2 text-left transition ${
                    on ? "bg-electric/15 ring-1 ring-electric/50" : "hover:bg-white/5"
                  }`}
                >
                  <Icon className={`size-4 shrink-0 ${on ? "text-electric" : "text-slate-500"}`} />
                  <span className="min-w-0">
                    <span className={`block truncate text-sm font-semibold ${on ? "text-white" : "text-slate-300"}`}>
                      <span className="mr-1 text-slate-500">{i + 1}.</span>
                      {m.label}
                    </span>
                    <span className="block truncate text-[11px] text-slate-500">{m.hint}</span>
                  </span>
                </button>
              );
            })}
          </nav>

          {active === "terminal" && <MarketTerminal onTrade={() => setActive("trade")} />}
          {active === "radar" && <HeatmapRadar onOpen={() => setActive("terminal")} />}
          {active === "trade" && <TradingDesk />}
          {active === "optimizer" && <Optimizer />}
          {active === "league" && <League />}
        </main>
      </div>

      <footer className="border-t border-line px-4 py-4 text-center text-[11px] leading-relaxed text-slate-500">
        <p className="flex items-center justify-center gap-1.5">
          <ShieldAlert className="size-3.5" />
          {appName} üzerindeki içerikler yapay zekâ modelleri tarafından üretilir ve yatırım tavsiyesi değildir. İşlemler sanal bakiyeyle yapılır.
        </p>
        <p className="mt-1">
          © {new Date().getFullYear()} {appName}
          {config?.app_domain ? ` · ${config.app_domain}` : ""}
          {config?.version ? ` · Sürüm ${config.version}` : ""}
        </p>
      </footer>
    </div>
  );
}
