"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Activity, BrainCircuit, CandlestickChart, ClipboardCheck, FlaskConical, LayoutGrid, PieChart, Siren, Trophy, Wallet } from "lucide-react";
import { useApp } from "@/components/AppContext";
import { AuthGate, AuthSplash } from "@/components/AuthGate";
import { MarketTicker } from "@/components/MarketTicker";
import { Sidebar } from "@/components/Sidebar";
import { SettingsMenu } from "@/components/SettingsMenu";
import { ProfileMenu } from "@/components/ProfileMenu";
import { SiteFooter } from "@/components/SiteFooter";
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
import { DATA_DELAY_NOTE, SERVER_CONNECTED, SERVER_CONNECTED_SHORT } from "@/lib/signalText";
import { tabScrollLeft } from "@/lib/dataStatus";

const MODULES = [
  { id: "terminal", label: "Canlı Piyasa", hint: "Grafik Terminali", icon: CandlestickChart },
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
  const { appName, backendOnline, selected, selectAsset } = useApp();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const symbolApplied = useRef(false);
  const tabStrip = useRef<HTMLDivElement>(null);
  const tabRefs = useRef<Partial<Record<ModuleId, HTMLButtonElement | null>>>({});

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

  // Mobil/tabletteki yatay sekme şeridinde seçili sekme görünür alana kaydırılır (masaüstünde şerit taşmaz, kaydırma olmaz).
  useEffect(() => {
    const view = tabStrip.current;
    const tab = tabRefs.current[active];
    if (!view || !tab) return;
    const offsetLeft = tab.getBoundingClientRect().left - view.getBoundingClientRect().left + view.scrollLeft;
    const left = tabScrollLeft(view, { offsetLeft, width: tab.offsetWidth });
    if (left !== view.scrollLeft) view.scrollTo({ left, behavior: "smooth" });
  }, [active]);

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
                aria-label={backendOnline ? `${SERVER_CONNECTED}. ${DATA_DELAY_NOTE}` : "Sunucuya ulaşılamıyor"}
                title={backendOnline ? DATA_DELAY_NOTE : undefined}
              >
                <span className={`size-1.5 rounded-full ${backendOnline ? "animate-pulse bg-emerald" : "bg-coral"}`} />
                <span className="lg:hidden" aria-hidden>{backendOnline ? SERVER_CONNECTED_SHORT : "Bağlantı yok"}</span>
                <span className="hidden lg:inline" aria-hidden>{backendOnline ? SERVER_CONNECTED : "Sunucuya ulaşılamıyor"}</span>
              </span>
            </div>
          </div>
          <ProfileMenu />
        </div>
      </header>

      {/* Mobil/tablette sıra: modül sekmeleri → modül → yan panel. lg'de yan panel solda iki satırı kaplar (masaüstü düzeni aynı). */}
      <div className="mx-auto grid w-full max-w-[1680px] flex-1 gap-4 px-4 py-4 lg:grid-cols-[320px_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:px-6">
        <nav className="card min-w-0 p-1.5 lg:col-start-2 lg:row-start-1" aria-label="Terminal modülleri">
          <div ref={tabStrip} className="flex gap-1 overflow-x-auto overscroll-x-contain">
            {MODULES.map((m, i) => {
              const Icon = m.icon;
              const on = active === m.id;
              return (
                <button
                  key={m.id}
                  ref={(el) => {
                    tabRefs.current[m.id] = el;
                  }}
                  onClick={() => setActive(m.id)}
                  aria-current={on ? "page" : undefined}
                  className={`flex min-h-11 shrink-0 items-center gap-2.5 rounded-xl px-3 py-2 text-left transition lg:min-w-[150px] lg:flex-1 lg:shrink ${
                    on ? "bg-electric/15 ring-1 ring-electric/50" : "hover:bg-white/5"
                  }`}
                >
                  <Icon className={`size-4 shrink-0 ${on ? "text-electric" : "text-slate-500"}`} aria-hidden="true" />
                  <span className="min-w-0">
                    <span className={`block whitespace-nowrap text-sm font-semibold lg:truncate ${on ? "text-white" : "text-slate-300"}`}>
                      <span className={`mr-1 ${on ? "text-slate-300" : "text-slate-500"}`}>{i + 1}.</span>
                      {m.label}
                    </span>
                    <span className={`block whitespace-nowrap text-[11px] lg:truncate ${on ? "text-slate-300" : "text-slate-500"}`}>{m.hint}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </nav>

        <main className="flex min-w-0 flex-col gap-4 lg:col-start-2 lg:row-start-2">

          {active === "terminal" && <MarketTerminal onTrade={() => setActive("trade")} />}
          {active === "radar" && <HeatmapRadar onOpen={() => setActive("terminal")} />}
          {active === "trade" && <TradingDesk />}
          {active === "trading-center" && <TradingCenter />}
          {active === "backtest" && <BacktestPanel />}
          {active === "model-karnesi" && <ModelKarnesi />}
          {active === "optimizer" && <Optimizer />}
          {active === "league" && <League />}
        </main>

        <div className="min-w-0 lg:col-start-1 lg:row-[1/span_2]">
          <Sidebar />
        </div>
      </div>

      <SiteFooter />
    </div>
  );
}
