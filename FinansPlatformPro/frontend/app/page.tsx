"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Activity, BrainCircuit, CandlestickChart, ClipboardCheck, FlaskConical, LayoutGrid, PieChart, ShieldAlert, Siren, Trophy, Wallet } from "lucide-react";
import { useApp } from "@/components/AppContext";
import { AuthGate, AuthSplash } from "@/components/AuthGate";
import { MarketTicker } from "@/components/MarketTicker";
import { Sidebar } from "@/components/Sidebar";
import { SettingsMenu } from "@/components/SettingsMenu";
import { ProfileMenu } from "@/components/ProfileMenu";
import { PROTECTED_MEDIA } from "@/components/UserAvatar";
import { MarketTerminal } from "@/components/modules/MarketTerminal";
import { HeatmapRadar } from "@/components/modules/HeatmapRadar";
import { TradingDesk } from "@/components/modules/TradingDesk";
import { Optimizer } from "@/components/modules/Optimizer";
import { League } from "@/components/modules/League";
import { TradingCenter } from "@/components/modules/TradingCenter";
import { BacktestPanel } from "@/components/modules/BacktestPanel";
import { ModelKarnesi } from "@/components/modules/ModelKarnesi";
import { OPEN_MODULE_EVENT } from "@/lib/navigation";

const MODULES = [
  { id: "terminal", label: "Canlı Piyasa", hint: "TradingView Terminal", icon: CandlestickChart },
  { id: "radar", label: "Isı Haritası", hint: "Deneysel Sinyal Radarı", icon: LayoutGrid },
  { id: "trade", label: "Alım-Satım", hint: "Çift Kasa Portföyü", icon: Wallet },
  { id: "trading-center", label: "İşlem Merkezi", hint: "Otomasyon · Acil Durdur · Onaylar", icon: Siren },
  { id: "backtest", label: "Strateji Testi", hint: "Geriye Dönük Test", icon: FlaskConical },
  { id: "model-karnesi", label: "Model Karnesi", hint: "Ölçülmüş İsabet", icon: ClipboardCheck },
  { id: "optimizer", label: "Markowitz", hint: "Akıllı Portföy", icon: PieChart },
  { id: "league", label: "Yatırımcı Ligi", hint: "Portföy Kopyalama", icon: Trophy },
] as const;
type ModuleId = (typeof MODULES)[number]["id"];
const MODULE_IDS: readonly string[] = MODULES.map((m) => m.id);

export default function Home() {
  const { authReady, user } = useApp();
  // Tam üyelik duvarı: oturum yoksa platformun hiçbir bileşeni (ve dolayısıyla korumalı API isteği) yüklenmez.
  if (!authReady) return <AuthSplash />;
  if (!user) return <AuthGate />;
  return (
    <Suspense fallback={<AuthSplash />}>
      <Dashboard />
    </Suspense>
  );
}

function Dashboard() {
  const { appName, config, backendOnline, selected, selectAsset } = useApp();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const symbolApplied = useRef(false);

  const pageParam = searchParams.get("page");
  const [active, setActive] = useState<ModuleId>(
    (MODULE_IDS.includes(pageParam ?? "") ? (pageParam as ModuleId) : "terminal"),
  );

  // URL'deki sembol (varsa) bir kez uygulanır; F5 yenilemede seçili varlık böyle korunur.
  useEffect(() => {
    if (symbolApplied.current) return;
    symbolApplied.current = true;
    const sym = searchParams.get("symbol");
    if (sym && sym !== selected.symbol) selectAsset({ symbol: sym, name: sym });
  }, [searchParams, selectAsset, selected.symbol]);

  // Başka bir modül (ör. "Model Karnesi" bağlantısı) bir terminal modülünü açmak isteyebilir.
  useEffect(() => {
    const onOpen = (e: Event) => {
      const id = (e as CustomEvent<string>).detail;
      if (MODULE_IDS.includes(id)) {
        setActive(id as ModuleId);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    };
    window.addEventListener(OPEN_MODULE_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_MODULE_EVENT, onOpen);
  }, []);

  // Aktif modül ya da seçili varlık değiştiğinde adres çubuğu güncellenir (geçmişe yeni girdi eklemeden).
  useEffect(() => {
    const params = new URLSearchParams();
    params.set("page", active);
    params.set("symbol", selected.symbol);
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  }, [active, selected.symbol, pathname, router]);

  return (
    <div className="flex min-h-screen flex-col">
      <MarketTicker />

      {/* Başlık backdrop-blur ile kendi istifleme bağlamını açar; z-50 olmadan sonraki .card'lar açılır panellerin üstüne çizilir. */}
      <header className="sticky top-0 z-50 border-b border-line bg-night/70 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1680px] items-center justify-between gap-3 px-4 py-3 lg:px-6">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <SettingsMenu items={[...MODULES]} active={active} onNavigate={(id) => setActive(id as ModuleId)} />
            <button
              onClick={() => setActive("terminal")}
              className="no-drag flex min-w-0 items-center gap-3 rounded-xl text-left transition hover:opacity-80"
              aria-label="Ana sayfaya dön"
              {...PROTECTED_MEDIA}
            >
              <div className="grid size-9 shrink-0 place-items-center rounded-xl bg-accent-grad shadow-glow-lg">
                <Activity className="size-5 text-on-accent" />
              </div>
              <div className="min-w-0">
                <h1 className="truncate text-lg font-bold tracking-tight text-white">{appName}</h1>
                <p className="hidden truncate text-[11px] text-slate-400 sm:block">Yapay Zekâ Destekli Finans Terminali</p>
              </div>
            </button>
            <div className="flex shrink-0 items-center gap-3 text-xs sm:ml-2">
              <span className="no-drag hidden items-center gap-1.5 text-slate-400 lg:flex">
                <BrainCircuit className="size-3.5 text-electric" /> XAI · Monte Carlo · Isolation Forest
              </span>
              <span
                className={`no-drag flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 font-medium ${
                  backendOnline ? "border-emerald/40 text-emerald-400" : "border-coral/40 text-red-400"
                }`}
                aria-label={backendOnline ? "Canlı bağlantı" : "Sunucuya ulaşılamıyor"}
              >
                <span className={`size-1.5 rounded-full ${backendOnline ? "animate-pulse bg-emerald" : "bg-coral"}`} />
                <span className="lg:hidden" aria-hidden>{backendOnline ? "Canlı" : "Bağlantı yok"}</span>
                <span className="hidden lg:inline" aria-hidden>{backendOnline ? "Canlı bağlantı" : "Sunucuya ulaşılamıyor"}</span>
              </span>
            </div>
          </div>
          <ProfileMenu />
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
                      <span className={`mr-1 ${on ? "text-slate-300" : "text-slate-500"}`}>{i + 1}.</span>
                      {m.label}
                    </span>
                    <span className={`block truncate text-[11px] ${on ? "text-slate-300" : "text-slate-500"}`}>{m.hint}</span>
                  </span>
                </button>
              );
            })}
          </nav>

          {active === "terminal" && <MarketTerminal onTrade={() => setActive("trade")} />}
          {active === "radar" && <HeatmapRadar onOpen={() => setActive("terminal")} />}
          {active === "trade" && <TradingDesk />}
          {active === "trading-center" && <TradingCenter />}
          {active === "backtest" && <BacktestPanel />}
          {active === "model-karnesi" && <ModelKarnesi />}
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
