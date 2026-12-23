"use client";

import { useEffect, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { AnomalyMarker, ChartData } from "@/lib/api";
import { num, price } from "@/lib/format";
import { useThemePalette } from "@/lib/hooks";
import { rgba, type ChartPalette } from "@/lib/theme";

export interface Overlays {
  ema9: boolean;
  ema21: boolean;
  bollinger: boolean;
  anomalies: boolean;
  volume: boolean;
}

/** Tüm grafiklerin ortak görünümü; renkler etkin temanın paletinden gelir. */
export function chartTheme(p: ChartPalette) {
  return {
    layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: p.muted, fontFamily: "var(--font-inter), sans-serif", attributionLogo: false },
    grid: { vertLines: { color: rgba(p.line, 0.55) }, horzLines: { color: rgba(p.line, 0.55) } },
    rightPriceScale: { borderColor: p.line },
    timeScale: { borderColor: p.line },
    crosshair: { vertLine: { color: p.muted, labelBackgroundColor: p.line }, horzLine: { color: p.muted, labelBackgroundColor: p.line } },
    localization: {
      locale: "tr-TR",
      priceFormatter: (p: number) => price(p),
      timeFormatter: (t: Time) => formatTime(t, true),
    },
  };
}

export function formatTime(t: Time, long = false): string {
  let d: Date;
  if (typeof t === "number") d = new Date(t * 1000);
  else if (typeof t === "string") d = new Date(`${t}T00:00:00`);
  else d = new Date(t.year, t.month - 1, t.day);
  const intraday = typeof t === "number";
  return d.toLocaleString("tr-TR", long
    ? { day: "2-digit", month: "long", year: "numeric", ...(intraday ? { hour: "2-digit", minute: "2-digit" } : {}) }
    : { day: "2-digit", month: "short" });
}

const tickFormatter = (t: Time, type: number) => {
  const d = typeof t === "number" ? new Date(t * 1000) : typeof t === "string" ? new Date(`${t}T00:00:00`) : new Date(t.year, t.month - 1, t.day);
  if (type === 0) return d.toLocaleString("tr-TR", { year: "numeric" });
  if (type === 1) return d.toLocaleString("tr-TR", { month: "short" });
  if (type === 2) return d.toLocaleString("tr-TR", { day: "numeric", month: "short" });
  return d.toLocaleString("tr-TR", { hour: "2-digit", minute: "2-digit" });
};

/** Sunucu, yükselen günlerin hacim çubuklarını bu renkle işaretler (TradingView sözleşmesi). */
const UP_VOLUME_COLOR = "#26a69a";

interface Legend {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

export function CandleChart({ data, markers, overlays }: { data: ChartData; markers: AnomalyMarker[]; overlays: Overlays }) {
  const box = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const series = useRef<Record<string, ISeriesApi<"Line" | "Candlestick" | "Histogram">>>({});
  const markersApi = useRef<ReturnType<typeof createSeriesMarkers<Time>> | null>(null);
  const [legend, setLegend] = useState<Legend | null>(null);
  const palette = useThemePalette();

  useEffect(() => {
    if (!box.current || !palette) return;
    const p = palette;
    const theme = chartTheme(p);
    const chart = createChart(box.current, {
      ...theme,
      autoSize: true,
      crosshair: { ...theme.crosshair, mode: CrosshairMode.Normal },
      timeScale: { borderColor: p.line, timeVisible: typeof data.candles[0]?.time === "number", tickMarkFormatter: tickFormatter },
      rightPriceScale: { borderColor: p.line, scaleMargins: { top: 0.08, bottom: 0.22 } },
    });
    chartRef.current = chart;

    const candles = chart.addSeries(CandlestickSeries, {
      upColor: p.up, downColor: p.down, borderUpColor: p.up, borderDownColor: p.down,
      wickUpColor: p.up, wickDownColor: p.down, title: "",
    });
    candles.setData(data.candles.map((c) => ({ ...c, time: c.time as Time })));

    const volume = chart.addSeries(HistogramSeries, { priceScaleId: "hacim", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    chart.priceScale("hacim").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volume.setData(data.volume.map((v) => ({ time: v.time as Time, value: v.value, color: rgba(v.color === UP_VOLUME_COLOR ? p.up : p.down, 0.35) })));

    const line = (key: keyof ChartData["indicators"], color: string, width: 1 | 2, style = LineStyle.Solid) => {
      const s = chart.addSeries(LineSeries, { color, lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      s.setData(data.indicators[key].map((p) => ({ time: p.time as Time, value: p.value })));
      return s;
    };
    series.current = {
      candles,
      volume,
      ema9: line("ema9", p.chart1, 2),
      ema21: line("ema21", p.chart2, 2),
      bbUpper: line("bollinger_upper", p.chart3, 1, LineStyle.Dashed),
      bbMiddle: line("bollinger_middle", rgba(p.chart3, 0.5), 1, LineStyle.Dotted),
      bbLower: line("bollinger_lower", p.chart3, 1, LineStyle.Dashed),
    };
    markersApi.current = createSeriesMarkers(candles, []);
    chart.timeScale().fitContent();

    const byTime = new Map(data.candles.map((c) => [String(c.time), c]));
    const last = data.candles.at(-1);
    const toLegend = (c: (typeof data.candles)[number]): Legend => ({ ...c, time: formatTime(c.time as Time, true) });
    if (last) setLegend(toLegend(last));
    chart.subscribeCrosshairMove((param) => {
      const c = param.time != null ? byTime.get(String(param.time)) : undefined;
      if (c) setLegend(toLegend(c));
      else if (last) setLegend(toLegend(last));
    });

    return () => {
      chart.remove();
      chartRef.current = null;
      markersApi.current = null;
      series.current = {};
    };
  }, [data, palette]);

  useEffect(() => {
    const s = series.current;
    if (!s.candles) return;
    s.ema9.applyOptions({ visible: overlays.ema9 });
    s.ema21.applyOptions({ visible: overlays.ema21 });
    for (const k of ["bbUpper", "bbMiddle", "bbLower"]) s[k].applyOptions({ visible: overlays.bollinger });
    s.volume.applyOptions({ visible: overlays.volume });
    const valid = new Set(data.candles.map((c) => String(c.time)));
    const list: SeriesMarker<Time>[] = overlays.anomalies
      ? markers
          .filter((m) => valid.has(String(m.time)))
          .map((m) => ({ ...m, time: m.time as Time }))
          .sort((a, b) => (String(a.time) < String(b.time) ? -1 : 1))
      : [];
    markersApi.current?.setMarkers(list);
  }, [overlays, markers, data, palette]);

  const up = legend ? legend.close >= legend.open : true;

  return (
    <div className="relative h-[460px] w-full">
      {legend && (
        <div className="pointer-events-none absolute left-2 top-1 z-10 flex flex-wrap gap-x-3 gap-y-0.5 rounded-md bg-night/70 px-2 py-1 font-mono text-[11px] text-slate-400 backdrop-blur">
          <span className="text-slate-300">{legend.time}</span>
          <span>Açılış <b className="text-slate-100">{price(legend.open)}</b></span>
          <span>Yüksek <b className="text-slate-100">{price(legend.high)}</b></span>
          <span>Düşük <b className="text-slate-100">{price(legend.low)}</b></span>
          <span>Kapanış <b className={up ? "text-emerald-400" : "text-red-400"}>{price(legend.close)}</b></span>
          {legend.volume ? <span>Hacim <b className="text-slate-100">{num(legend.volume, 0)}</b></span> : null}
        </div>
      )}
      <div ref={box} className="h-full w-full" />
    </div>
  );
}
