"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { createChart, LineSeries, LineStyle, type Time } from "lightweight-charts";
import { FlaskConical, History as HistoryIcon, Info, LineChart, Play, TrendingUp } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, Disclaimer, Empty, ErrorNote, Loading, Stat } from "../ui";
import { chartTheme } from "../charts/CandleChart";
import { ApiError, errorMessage, getBacktest, type BacktestPeriod, type BacktestResponse, type Catalog } from "@/lib/api";
import { backtestAssumptions, effectiveStrategyReturn, formatPct, summarizeBacktest, type BacktestTone } from "@/lib/backtest";
import { useFetch, useThemePalette } from "@/lib/hooks";
import { num, price } from "@/lib/format";

const PERIODS: { value: BacktestPeriod; label: string }[] = [
  { value: "1y", label: "1 Yıl" },
  { value: "2y", label: "2 Yıl" },
];

const RATE_LIMIT_MESSAGE = "Çok fazla test isteği gönderildi. Lütfen bir süre bekleyip tekrar deneyin.";
const SIMULATION_NOTE = "Bu bir sanal simülasyondur, gerçek işlem yapmaz.";
const SCOPE_NOTE = "Sonuç tek bir varlık ve tek bir dönem için geçerlidir; geleceğe dair kanıt değildir.";

const TONE_CLASSES: Record<BacktestTone, string> = {
  olumlu: "border-emerald/40 bg-emerald/10 text-emerald-400",
  notr: "border-line bg-white/5 text-slate-300",
  uyari: "border-amber-400/40 bg-amber-400/10 text-amber-300",
  olumsuz: "border-coral/40 bg-coral/10 text-red-400",
};

const signedTone = (n: number) => (n > 0 ? "text-emerald-400" : n < 0 ? "text-red-400" : "text-white");

function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric" });
}

/** Toplam getiri tanım gereği son değer / başlangıç sermayesi - 1 olduğundan başlangıç sermayesi buradan çıkarılır (yuvarlama payı tam sayıya atılır). */
function initialCapital(result: BacktestResponse): number | null {
  const last = result.equity_curve.at(-1);
  if (!last) return null;
  const factor = 1 + result.metrics.total_return_pct / 100;
  return factor > 0 ? Math.round(last.value / factor) : null;
}

function EquityChart({ curve, baseline }: { curve: BacktestResponse["equity_curve"]; baseline: number | null }) {
  const box = useRef<HTMLDivElement>(null);
  const palette = useThemePalette();

  useEffect(() => {
    if (!box.current || curve.length === 0 || !palette) return;
    const p = palette;
    const chart = createChart(box.current, {
      ...chartTheme(p),
      autoSize: true,
      timeScale: { borderColor: p.line, fixLeftEdge: true, fixRightEdge: true },
    });
    const series = chart.addSeries(LineSeries, { color: p.accent, lineWidth: 2, priceLineVisible: false, title: "Özkaynak" });
    series.setData(curve.map((p) => ({ time: p.time as Time, value: p.value })));
    if (baseline != null) {
      series.createPriceLine({
        price: baseline, color: p.muted, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "Başlangıç sermayesi",
      });
    }
    chart.timeScale().fitContent();
    // Ekran genişliği değişince (ör. mobil döndürme) eğrinin tamamı yeniden sığdırılır.
    const observer = new ResizeObserver(() => chart.timeScale().fitContent());
    observer.observe(box.current);
    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [curve, baseline, palette]);

  return <div ref={box} className="h-[260px] w-full sm:h-[320px]" />;
}

/** Canlı Piyasa ile aynı katalog verisinden kategori + varlık seçimi; seçim uygulama genelindeki seçili varlığı günceller. */
function AssetPicker({ disabled }: { disabled: boolean }) {
  const { selected, selectAsset } = useApp();
  const catalog = useFetch<Catalog>("/api/v1/market/catalog");
  const [category, setCategory] = useState<string | null>(null);

  const categories = useMemo(() => Object.entries(catalog.data ?? {}), [catalog.data]);
  const containing = categories.find(([, c]) => c.assets.some((a) => a.symbol === selected.symbol))?.[0];
  const active = category ?? containing ?? categories[0]?.[0] ?? null;
  const assets = active ? catalog.data?.[active]?.assets ?? [] : [];

  if (catalog.loading && !catalog.data) return <Loading text="Varlık listesi yükleniyor…" className="py-3" />;
  if (catalog.error && !catalog.data) return <ErrorNote text={catalog.error} onRetry={catalog.reload} />;

  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-slate-400">Kategori</p>
      <div className="mt-1 flex flex-wrap gap-1.5" role="group" aria-label="Varlık kategorisi">
        {categories.map(([key, c]) => (
          <button
            key={key}
            onClick={() => setCategory(key)}
            disabled={disabled}
            aria-pressed={active === key}
            className={`chip ${active === key ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"}`}
          >
            {c.label}
          </button>
        ))}
      </div>
      <p className="mt-3 text-xs font-medium text-slate-400">Varlık</p>
      <div className="mt-1 flex max-h-[168px] flex-wrap gap-1.5 overflow-y-auto" role="group" aria-label="Varlık">
        {assets.map((a) => (
          <button
            key={a.symbol}
            onClick={() => selectAsset(a)}
            disabled={disabled}
            title={a.name}
            aria-pressed={selected.symbol === a.symbol}
            className={`rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
              selected.symbol === a.symbol ? "border-electric bg-electric/10 text-white" : "border-line bg-night/40 text-slate-300 hover:border-slate-600"
            }`}
          >
            <span className="block font-mono font-semibold">{a.symbol.replace(".IS", "")}</span>
            <span className={`block max-w-[140px] truncate text-[10px] ${selected.symbol === a.symbol ? "text-slate-300" : "text-slate-500"}`}>{a.name}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function BacktestPanel() {
  const { selected } = useApp();
  const [period, setPeriod] = useState<BacktestPeriod>("1y");
  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const controller = useRef<AbortController | null>(null);

  // Sembol ya da dönem değişince eski sonuç ve süren istek temizlenir; yanlış sembolün sonucu görünmez.
  useEffect(() => {
    controller.current?.abort();
    setResult(null);
    setError(null);
    setLoading(false);
  }, [selected.symbol, period]);

  useEffect(() => () => controller.current?.abort(), []);

  async function run() {
    controller.current?.abort();
    const ctrl = new AbortController();
    controller.current = ctrl;
    const symbol = selected.symbol;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const data = await getBacktest(symbol, period);
      if (ctrl.signal.aborted) return;
      setResult(data);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setError(err instanceof ApiError && err.status === 429 ? RATE_LIMIT_MESSAGE : errorMessage(err));
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  }

  const summary = useMemo(() => (result ? summarizeBacktest(result) : null), [result]);
  const baseline = useMemo(() => (result ? initialCapital(result) : null), [result]);
  const trades = useMemo(() => (result ? [...result.trades].reverse() : []), [result]);


  return (
    <div className="flex flex-col gap-4">
      <Card title="Strateji Testi" icon={<FlaskConical className="size-4 text-electric" />}>
        <p className="mb-3 text-xs leading-relaxed text-slate-400">
          EMA ve Bollinger bantlarına dayalı kural tabanlı stratejiyi seçili varlığın geçmiş fiyatları üzerinde sınar ve
          al-tut ile karşılaştırır. Test edilecek varlığı aşağıdan seçin; seçiminiz diğer modüllerde de geçerli olur.
        </p>
        <AssetPicker disabled={loading} />
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <div className="min-w-0">
            <p className="text-xs font-medium text-slate-400">Seçili varlık</p>
            <p className="mt-1 truncate font-mono text-base font-semibold text-white" title={selected.name}>
              {selected.symbol}
            </p>
          </div>
          <div>
            <p className="text-xs font-medium text-slate-400">Dönem</p>
            <div className="mt-1 flex gap-1 rounded-xl border border-line bg-night/50 p-1" role="group" aria-label="Test dönemi">
              {PERIODS.map((p) => (
                <button
                  key={p.value}
                  onClick={() => setPeriod(p.value)}
                  disabled={loading}
                  aria-pressed={period === p.value}
                  className={`rounded-lg px-3 py-1 text-sm font-semibold transition ${
                    period === p.value ? "bg-electric/15 text-electric ring-1 ring-electric/50" : "text-slate-400 hover:bg-white/5"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <button onClick={run} disabled={loading} className="btn-primary ml-auto flex items-center gap-2 disabled:opacity-60">
            <Play className="size-4" /> {loading ? "Test çalışıyor…" : "Testi Çalıştır"}
          </button>
        </div>
        <p className="mt-3 flex items-start gap-1.5 text-[11px] text-slate-500">
          <Info className="mt-0.5 size-3.5 shrink-0" /> {SIMULATION_NOTE}
        </p>
      </Card>

      {loading && (
        <Card>
          <Loading text="Geriye dönük test hesaplanıyor…" />
        </Card>
      )}

      {!loading && error && (
        <Card>
          <ErrorNote text={error} onRetry={run} />
        </Card>
      )}

      {!loading && !error && !result && (
        <Card>
          <Empty
            icon={<LineChart className="size-6 text-slate-600" />}
            text={`${selected.symbol} için henüz test çalıştırılmadı. Dönemi seçip "Testi Çalıştır" düğmesine basın.`}
          />
        </Card>
      )}

      {!loading && result && summary && (
        <>
          <Card title={`Özet · ${result.symbol}`} icon={<TrendingUp className="size-4 text-electric" />}>
            <div className={`rounded-xl border px-3 py-2 text-sm font-semibold ${TONE_CLASSES[summary.tone]}`}>
              {summary.headline}
            </div>
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs leading-relaxed text-slate-300">
              {summary.messages.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
            <div className="mt-3 rounded-xl border border-line bg-night/50 px-3 py-2 text-xs leading-relaxed text-slate-300">
              {backtestAssumptions()}
            </div>
            <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-300/90">
              <Info className="mt-0.5 size-3.5 shrink-0" /> {SCOPE_NOTE}
            </p>
          </Card>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Strateji getirisi" value={formatPct(effectiveStrategyReturn(result.metrics))}
              tone={signedTone(effectiveStrategyReturn(result.metrics))}
              hint={result.metrics.total_return_after_exit_costs_pct != null ? "Açık pozisyon çıkış maliyetleriyle kapatılmış kabul edilmiştir." : undefined} />
            <Stat label="Al-tut getirisi (hizalı)" value={formatPct(result.metrics.buy_hold_aligned_return_pct)}
              tone={signedTone(result.metrics.buy_hold_aligned_return_pct)} />
            <Stat label="Yıllık getiri" value={formatPct(result.metrics.annualized_return_pct)} tone={signedTone(result.metrics.annualized_return_pct)} />
            <Stat label="Maks. düşüş" value={formatPct(result.metrics.max_drawdown_pct)} tone="text-red-400" />
            <Stat label="Sharpe oranı" value={num(result.metrics.sharpe_ratio)} />
            <Stat label="İşlem sayısı" value={num(result.metrics.trade_count, 0)} />
            <Stat label="Kazanma oranı" value={formatPct(result.metrics.win_rate_pct)} />
            <Stat label="Piyasada kalma süresi" value={formatPct(result.metrics.time_in_market_pct)} />
          </div>

          <Card title="Özkaynak Eğrisi" icon={<LineChart className="size-4 text-electric" />}>
            {result.equity_curve.length ? (
              <EquityChart curve={result.equity_curve} baseline={baseline} />
            ) : (
              <Empty text="Özkaynak verisi bulunamadı." />
            )}
          </Card>

          {result.open_position && (
            <Card title="Açık Pozisyon" icon={<Info className="size-4 text-electric" />}>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Stat label="Giriş tarihi" value={shortDate(result.open_position.entry_date)} />
                <Stat label="Giriş fiyatı" value={price(result.open_position.entry_price)} />
                <Stat label="Son fiyat" value={price(result.open_position.exit_price)} />
                <Stat label="Anlık getiri" value={formatPct(result.open_position.return_pct)} tone={signedTone(result.open_position.return_pct)} />
              </div>
              <p className="mt-2 text-[11px] text-slate-500">
                Dönem sonunda pozisyon kapanmamıştı; getiri {shortDate(result.open_position.exit_date)} fiyatına göre hesaplanmıştır.
              </p>
            </Card>
          )}

          <Card title="İşlem Geçmişi" icon={<HistoryIcon className="size-4 text-electric" />}>
            {trades.length ? (
              <div className="max-h-[360px] overflow-auto rounded-xl border border-line">
                <table className="w-full min-w-[520px] text-left text-xs">
                  <thead className="sticky top-0 bg-night text-slate-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Giriş tarihi</th>
                      <th className="px-3 py-2 text-right font-medium">Giriş fiyatı</th>
                      <th className="px-3 py-2 font-medium">Çıkış tarihi</th>
                      <th className="px-3 py-2 text-right font-medium">Çıkış fiyatı</th>
                      <th className="px-3 py-2 text-right font-medium">Getiri</th>
                    </tr>
                  </thead>
                  <tbody className="font-mono tabular-nums">
                    {trades.map((t) => (
                      <tr key={`${t.entry_date}-${t.exit_date}`} className="border-t border-line text-slate-200">
                        <td className="px-3 py-2">{shortDate(t.entry_date)}</td>
                        <td className="px-3 py-2 text-right">{price(t.entry_price)}</td>
                        <td className="px-3 py-2">{shortDate(t.exit_date)}</td>
                        <td className="px-3 py-2 text-right">{price(t.exit_price)}</td>
                        <td className={`px-3 py-2 text-right font-semibold ${signedTone(t.return_pct)}`}>{formatPct(t.return_pct)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty text="Bu dönemde tamamlanmış işlem yok." />
            )}
          </Card>

          <Card>
            <p className="flex items-start gap-1.5 text-xs text-slate-400">
              <Info className="mt-0.5 size-3.5 shrink-0" /> {SIMULATION_NOTE}
            </p>
            <Disclaimer text={result.disclaimer} />
          </Card>
        </>
      )}
    </div>
  );
}
