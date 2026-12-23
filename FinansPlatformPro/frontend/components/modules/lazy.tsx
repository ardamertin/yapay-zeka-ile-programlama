"use client";

import dynamic from "next/dynamic";
import { Card, ErrorNote, Loading } from "../ui";

/** Modül parçası indirilemezse (ağ kesintisi, yeni sürüm yayını) uygulama çökmez; sayfa yenilenince aynı modül açılır. */
function ModuleLoadError() {
  return (
    <Card>
      <ErrorNote text="Modül yüklenemedi. Bağlantınızı kontrol edip sayfayı yenileyin." onRetry={() => window.location.reload()} />
    </Card>
  );
}

const ModuleLoading = () => (
  <Card>
    <Loading text="Modül yükleniyor…" />
  </Card>
);

const orError = <C,>(load: Promise<C>): Promise<C | typeof ModuleLoadError> => load.catch(() => ModuleLoadError);

const loaders = {
  terminal: () => orError(import("./MarketTerminal").then((m) => m.MarketTerminal)),
  radar: () => orError(import("./HeatmapRadar").then((m) => m.HeatmapRadar)),
  trade: () => orError(import("./TradingDesk").then((m) => m.TradingDesk)),
  "trading-center": () => orError(import("./TradingCenter").then((m) => m.TradingCenter)),
  backtest: () => orError(import("./BacktestPanel").then((m) => m.BacktestPanel)),
  "model-karnesi": () => orError(import("./ModelKarnesi").then((m) => m.ModelKarnesi)),
  optimizer: () => orError(import("./Optimizer").then((m) => m.Optimizer)),
  league: () => orError(import("./League").then((m) => m.League)),
};

/** Sekmenin üzerine gelince/odaklanınca parça önden indirilir; tıklayınca bekleme görünmez. */
export const preloadModule = (id: keyof typeof loaders): void => void loaders[id]();

export const MarketTerminal = dynamic<{ onTrade: () => void }>(loaders.terminal, { ssr: false, loading: ModuleLoading });
export const HeatmapRadar = dynamic<{ onOpen: () => void }>(loaders.radar, { ssr: false, loading: ModuleLoading });
export const TradingDesk = dynamic(loaders.trade, { ssr: false, loading: ModuleLoading });
export const TradingCenter = dynamic(loaders["trading-center"], { ssr: false, loading: ModuleLoading });
export const BacktestPanel = dynamic(loaders.backtest, { ssr: false, loading: ModuleLoading });
export const ModelKarnesi = dynamic(loaders["model-karnesi"], { ssr: false, loading: ModuleLoading });
export const Optimizer = dynamic(loaders.optimizer, { ssr: false, loading: ModuleLoading });
export const League = dynamic(loaders.league, { ssr: false, loading: ModuleLoading });
