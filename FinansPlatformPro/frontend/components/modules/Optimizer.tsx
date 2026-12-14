"use client";

import { useState } from "react";
import { Calculator, CheckCircle2, FlaskConical, PieChart, ShoppingBasket } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, Disclaimer, Empty, ErrorNote, Loading, Stat } from "../ui";
import { api, errorMessage, type Catalog, type Optimization, type Quote, type RiskProfile } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { money, num, parseInput, pct, price, qty } from "@/lib/format";

const DEFAULT_POOL = ["THYAO.IS", "ASELS.IS", "BIMAS.IS", "NVDA", "AAPL", "MSFT", "GC=F", "BTC-USD"];
const PROFILE_FALLBACK: Record<RiskProfile, string> = { dusuk: "Düşük", orta: "Orta", yuksek: "Yüksek" };
const PROFILE_HINT: Record<RiskProfile, string> = {
  dusuk: "Oynaklık en aza indirilir, tek varlık ağırlığı en fazla %30.",
  orta: "Getiri ve risk dengelenir, tek varlık ağırlığı en fazla %45.",
  yuksek: "Getiri önceliklidir, tek varlık ağırlığı en fazla %65.",
};
const PALETTE = ["#3B82F6", "#10B981", "#F59E0B", "#A855F7", "#EC4899", "#06B6D4", "#EF4444", "#84CC16", "#F97316", "#6366F1", "#14B8A6", "#EAB308"];

export function Optimizer() {
  const { config, user, portfolio, notify, refreshPortfolio } = useApp();
  const catalog = useFetch<Catalog>("/api/v1/market/catalog");
  const [pool, setPool] = useState<string[]>(DEFAULT_POOL);
  const [budgetText, setBudgetText] = useState("100.000");
  const [profile, setProfile] = useState<RiskProfile>("orta");
  const [result, setResult] = useState<Optimization | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState(false);
  const profiles = config?.risk_profiles ?? PROFILE_FALLBACK;

  const toggle = (s: string) => setPool((p) => (p.includes(s) ? p.filter((x) => x !== s) : p.length >= 20 ? p : [...p, s]));

  async function optimize() {
    const budget = parseInput(budgetText);
    if (!budget || budget <= 0) {
      setError("Lütfen sıfırdan büyük bir bütçe girin.");
      return;
    }
    if (pool.length < 2) {
      setError("Optimizasyon için en az 2 varlık seçmelisiniz.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(await api<Optimization>("/api/v1/ai/optimize", { body: { symbols: pool, budget, risk_profile: profile, period: "1y" } }));
    } catch (err) {
      setError(errorMessage(err));
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  async function applyBasket() {
    if (!user || !result) return;
    const active = result.allocations.filter((a) => a.weight_pct > 0 && a.amount > 0);
    if (!window.confirm(`${active.length} varlıktan oluşan ${money(result.budget, "TRY")} tutarındaki sepet sanal kasanızdan satın alınacak. Onaylıyor musunuz?`)) return;
    setApplying(true);
    const rate = portfolio?.fx_rate ?? (await api<Quote>("/api/v1/market/quote/USDTRY=X").then((q) => q.price ?? 0).catch(() => 0));
    let ok = 0;
    const failures: string[] = [];
    for (const a of active) {
      try {
        const q = await api<Quote>(`/api/v1/market/quote/${encodeURIComponent(a.symbol)}`);
        const amount = q.currency === "USD" ? (rate ? a.amount / rate : 0) : a.amount;
        if (amount <= 0) throw new Error("USD/TRY kuru alınamadı.");
        await api(`/api/v1/users/${user.id}/buy`, { body: { symbol: a.symbol, amount: Number(amount.toFixed(2)) } });
        ok++;
      } catch (err) {
        failures.push(`${a.symbol}: ${errorMessage(err)}`);
      }
    }
    setApplying(false);
    await refreshPortfolio();
    if (ok) notify(`Önerilen sepetten ${ok} varlık başarıyla portföyünüze eklendi.`, "success");
    failures.forEach((f) => notify(f, "error"));
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[400px_minmax(0,1fr)]">
      <Card title="Optimizasyon Laboratuvarı" icon={<FlaskConical className="size-4 text-electric" />}>
        <label className="mb-1 block text-xs text-slate-400">Yatırım bütçesi (TL)</label>
        <input className="input font-mono" inputMode="decimal" value={budgetText} onChange={(e) => setBudgetText(e.target.value)} />
        {portfolio && (
          <button className="mt-1 text-[11px] text-electric hover:underline" onClick={() => setBudgetText(num(portfolio.totals.cash_try, 2).replace(/\./g, ""))}>
            Tüm nakit gücümü kullan ({money(portfolio.totals.cash_try, "TRY")})
          </button>
        )}

        <p className="mb-1 mt-4 text-xs text-slate-400">Risk profili</p>
        <div className="grid grid-cols-3 gap-1 rounded-lg border border-line bg-night/60 p-1 text-sm font-semibold">
          {(Object.keys(PROFILE_FALLBACK) as RiskProfile[]).map((p) => (
            <button
              key={p}
              onClick={() => setProfile(p)}
              className={`rounded-md py-1.5 transition ${
                profile === p ? (p === "dusuk" ? "bg-emerald text-on-signal" : p === "orta" ? "bg-electric text-on-accent" : "bg-coral text-on-signal") : "text-slate-400 hover:text-white"
              }`}
            >
              {profiles[p]}
            </button>
          ))}
        </div>
        <p className="mt-1.5 text-[11px] text-slate-500">{PROFILE_HINT[profile]}</p>

        <div className="mb-1.5 mt-4 flex items-center justify-between text-xs">
          <span className="text-slate-400">Varlık havuzu</span>
          <span className="text-slate-500">{pool.length} seçili (en az 2, en fazla 20)</span>
        </div>
        {catalog.loading ? (
          <Loading className="py-3" />
        ) : catalog.error ? (
          <ErrorNote text={catalog.error} onRetry={catalog.reload} />
        ) : (
          <div className="max-h-[300px] space-y-2.5 overflow-y-auto pr-1">
            {Object.entries(catalog.data ?? {}).map(([key, cat]) => (
              <div key={key}>
                <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{cat.label}</p>
                <div className="flex flex-wrap gap-1">
                  {cat.assets.map((a) => (
                    <button
                      key={a.symbol}
                      title={a.name}
                      onClick={() => toggle(a.symbol)}
                      className={`chip font-mono ${pool.includes(a.symbol) ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"}`}
                    >
                      {a.symbol.replace(".IS", "")}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}

        <button className="btn-primary mt-4 w-full" onClick={optimize} disabled={busy}>
          <Calculator className="size-4" /> {busy ? "Etkin sınır hesaplanıyor…" : "İdeal Dağılımı Hesapla"}
        </button>
        {error && <p className="mt-2 text-xs text-red-400">{error}</p>}
      </Card>

      <Card title="Önerilen Portföy Dağılımı" icon={<PieChart className="size-4 text-electric" />}>
        {busy ? (
          <Loading text="Markowitz ortalama-varyans optimizasyonu çalışıyor…" />
        ) : !result ? (
          <Empty text="Bütçenizi ve risk profilinizi seçip hesaplamayı başlatın." icon={<PieChart className="size-6" />} />
        ) : (
          <>
            <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
              <Donut allocations={result.allocations} />
              <ul className="space-y-2">
                {result.allocations.map((a, i) => a.weight_pct > 0 && (
                  <li key={a.symbol}>
                    <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                      <span className="flex items-center gap-1.5 font-mono font-semibold text-slate-200">
                        <span className="size-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />
                        {a.symbol}
                      </span>
                      <span className="font-mono text-slate-400">
                        {money(a.amount, "TRY")} · <b className="text-white">{pct(a.weight_pct)}</b>
                      </span>
                    </div>
                    <div className="h-2 overflow-hidden rounded-full bg-line">
                      <div className="h-full rounded-full" style={{ width: `${a.weight_pct}%`, background: PALETTE[i % PALETTE.length] }} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-4">
              <Stat label="Beklenen Yıllık Getiri" value={pct(result.metrics.expected_annual_return_pct, 2, true)} tone="text-emerald-400" />
              <Stat label="Yıllık Oynaklık" value={pct(result.metrics.annual_volatility_pct)} tone="text-amber-300" />
              <Stat label="Sharpe Oranı" value={num(result.metrics.sharpe_ratio, 2)} />
              <Stat label="Günlük VaR %95" value={money(result.metrics.daily_var_95_amount, "TRY", 0)} tone="text-red-400" hint={pct(result.metrics.daily_var_95_pct)} />
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[520px] text-sm">
                <thead>
                  <tr className="table-head">
                    <th className="py-2 pr-2">Varlık</th>
                    <th className="py-2 pr-2 text-right">Ağırlık</th>
                    <th className="py-2 pr-2 text-right">Tutar</th>
                    <th className="py-2 pr-2 text-right">Fiyat (TL)</th>
                    <th className="py-2 pr-2 text-right">Lot</th>
                    <th className="py-2 text-right">Beklenen Getiri</th>
                  </tr>
                </thead>
                <tbody className="font-mono tabular-nums">
                  {result.allocations.map((a) => (
                    <tr key={a.symbol} className="border-b border-line/60 last:border-0">
                      <td className="py-2 pr-2 font-semibold text-white">{a.symbol}</td>
                      <td className="py-2 pr-2 text-right text-slate-200">{pct(a.weight_pct)}</td>
                      <td className="py-2 pr-2 text-right text-slate-300">{money(a.amount, "TRY")}</td>
                      <td className="py-2 pr-2 text-right text-slate-300">{price(a.price)}</td>
                      <td className="py-2 pr-2 text-right text-slate-300">{qty(a.quantity)}</td>
                      <td className={`py-2 text-right ${a.expected_annual_return_pct >= 0 ? "text-emerald-400" : "text-red-400"}`}>
                        {pct(a.expected_annual_return_pct, 2, true)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <p className="mt-3 text-xs leading-relaxed text-slate-300">{result.summary}</p>
            <p className="mt-1 text-[11px] text-slate-500">{result.note}</p>

            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button className="btn-buy" onClick={applyBasket} disabled={!user || applying}>
                <ShoppingBasket className="size-4" /> {applying ? "Sepet uygulanıyor…" : "Önerilen Sepeti Tek Tıkla Al"}
              </button>
              {!user ? (
                <span className="text-xs text-slate-500">Sepeti uygulamak için giriş yapmalısınız.</span>
              ) : (
                <span className="flex items-center gap-1 text-xs text-slate-500">
                  <CheckCircle2 className="size-3.5 text-emerald" /> USD varlıklar USD cüzdanınızdan, TL varlıklar TL cüzdanınızdan alınır.
                </span>
              )}
            </div>
            <Disclaimer text={result.disclaimer} />
          </>
        )}
      </Card>
    </div>
  );
}

function Donut({ allocations }: { allocations: Optimization["allocations"] }) {
  const r = 70;
  const c = 2 * Math.PI * r;
  let offset = 0;
  const active = allocations.filter((a) => a.weight_pct > 0);
  return (
    <div className="relative mx-auto size-[220px]">
      <svg viewBox="0 0 200 200" className="size-full -rotate-90" role="img" aria-label="Portföy ağırlık dağılımı pasta grafiği">
        <circle cx="100" cy="100" r={r} fill="none" className="stroke-line" strokeWidth="26" />
        {active.map((a) => {
          const i = allocations.indexOf(a);
          const len = (a.weight_pct / 100) * c;
          const el = (
            <circle
              key={a.symbol}
              cx="100"
              cy="100"
              r={r}
              fill="none"
              stroke={PALETTE[i % PALETTE.length]}
              strokeWidth="26"
              strokeDasharray={`${Math.max(len - 1.5, 0)} ${c}`}
              strokeDashoffset={-offset}
            >
              <title>{`${a.symbol}: ${pct(a.weight_pct)}`}</title>
            </circle>
          );
          offset += len;
          return el;
        })}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-mono text-2xl font-bold text-white">{active.length}</span>
        <span className="text-[11px] text-slate-400">varlık</span>
      </div>
    </div>
  );
}
