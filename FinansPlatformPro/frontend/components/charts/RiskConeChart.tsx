"use client";

import { useEffect, useRef } from "react";
import { AreaSeries, createChart, LineSeries, LineStyle, type Time } from "lightweight-charts";
import type { Forecast, LinePoint } from "@/lib/api";
import { useThemePalette } from "@/lib/hooks";
import { mixHex, rgba, type ChartPalette } from "@/lib/theme";
import { chartTheme } from "./CandleChart";

/** Koni katmanları opak çizilir: vurgu rengi kart zeminiyle karıştırılır (MarketTerminal göstergesi de bunu kullanır). */
export function coneColors(p: ChartPalette) {
  return { mask: p.card, outer: mixHex(p.accent, p.card, 0.16), inner: mixHex(p.accent, p.card, 0.32) };
}

/** Son kapanışlar + Monte Carlo yüzdelik konisi (p5–p95 dış bant, p25–p75 iç bant, p50 medyan). */
export function RiskConeChart({ history, forecast }: { history: LinePoint[]; forecast: Forecast }) {
  const box = useRef<HTMLDivElement>(null);
  const palette = useThemePalette();

  useEffect(() => {
    if (!box.current || !palette) return;
    const p = palette;
    const { mask: MASK, outer: OUTER, inner: INNER } = coneColors(p);
    const chart = createChart(box.current, {
      ...chartTheme(p),
      autoSize: true,
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      handleScroll: false,
      handleScale: false,
      timeScale: { borderColor: p.line, fixLeftEdge: true, fixRightEdge: true },
    });
    const cone = forecast.risk_cone;
    const anchor = history.at(-1);
    const withAnchor = (key: "p5" | "p25" | "p50" | "p75" | "p95") => [
      ...(anchor ? [{ time: anchor.time as Time, value: anchor.value }] : []),
      ...cone.map((c) => ({ time: c.time as Time, value: c[key] })),
    ];
    const area = (key: "p5" | "p25" | "p75" | "p95", top: string, bottom: string) => {
      const s = chart.addSeries(AreaSeries, {
        topColor: top, bottomColor: bottom, lineColor: rgba(p.accent, 0.55), lineWidth: 1,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      });
      s.setData(withAnchor(key));
    };
    // Opak katmanlar sırayla üst üste çizilir: dış bant → iç bant → dış bant → maske
    area("p95", OUTER, OUTER);
    area("p75", INNER, INNER);
    area("p25", OUTER, OUTER);
    area("p5", MASK, MASK);

    const hist = chart.addSeries(LineSeries, { color: p.fg, lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    hist.setData(history.map((p) => ({ time: p.time as Time, value: p.value })));
    const median = chart.addSeries(LineSeries, { color: p.up, lineWidth: 2, lineStyle: LineStyle.Dashed, priceLineVisible: false, title: "Medyan" });
    median.setData(withAnchor("p50"));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [history, forecast, palette]);

  return <div ref={box} className="h-[220px] w-full" />;
}
