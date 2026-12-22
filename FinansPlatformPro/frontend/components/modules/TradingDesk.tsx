"use client";

import { useEffect, useState } from "react";
import { Ban, Briefcase, History, Lock, Receipt, ShoppingCart } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, Empty, ErrorNote, Loading, StaleNotice, StaleTag } from "../ui";
import { api, errorMessage, type MessageResponse, type Quote, type Transaction } from "@/lib/api";
import { useFetch, useReloadOnChange } from "@/lib/hooks";
import { STALE_PRICE_TAG, STALE_PRICE_TAG_TITLE, isPriceStale, stalePriceWarning } from "@/lib/stalePrice";
import { dateTime, money, num, parseInput, pct, price, qty, trendClass } from "@/lib/format";
import { CachedDataTag, OfflineOrderNote } from "@/components/CachedDataTag";
import { offlineOrderNote } from "@/lib/dataStatus";
import { WHOLE_LOT_RULE, isWholeLotSymbol, lotProblem, lotsForAmount } from "@/lib/trading";
import { FALLBACK_PRICE_NOTE, orderResultMessage, priceTime } from "@/lib/priceTime";

const TRADABLE = new Set(["TRY", "USD"]);

export function TradingDesk() {
  const { user } = useApp();
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 xl:grid-cols-[380px_minmax(0,1fr)]">
        <OrderTicket />
        <Positions />
      </div>
      {user && <TransactionHistory />}
    </div>
  );
}

function OrderTicket() {
  const { user, portfolio, selected, notify, refreshPortfolio, backendOnline } = useApp();
  const offlineNote = offlineOrderNote(backendOnline);
  const [side, setSide] = useState<"al" | "sat">("al");
  const [mode, setMode] = useState<"lot" | "tutar">("lot");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const quote = useFetch<Quote>(`/api/v1/market/quote/${encodeURIComponent(selected.symbol)}`, 30_000);

  useEffect(() => setText(""), [selected.symbol]);

  const q = quote.data;
  const currency = q?.currency ?? "";
  const tradable = TRADABLE.has(currency);
  const value = parseInput(text);
  const holding = portfolio?.holdings.find((h) => h.symbol === selected.symbol);
  const lots = value && q?.price ? (mode === "lot" ? value : lotsForAmount(selected.symbol, value, q.price)) : null;
  const wholeLots = isWholeLotSymbol(selected.symbol);
  const total = lots && q?.price ? lots * q.price : null;
  const available = portfolio && tradable ? portfolio.user.balances[currency as "TRY" | "USD"] : null;

  async function submit(sellAll = false) {
    if (!user) return;
    if (!sellAll && (!value || value <= 0)) {
      notify("Lütfen geçerli bir lot miktarı veya tutar girin.", "error");
      return;
    }
    if (!sellAll && lots != null) {
      const problem = lots === 0 ? `${WHOLE_LOT_RULE} Girilen tutar 1 lot için yeterli değil.` : lotProblem(selected.symbol, lots, side === "sat" ? holding?.quantity : undefined);
      if (problem) {
        notify(problem, "error");
        return;
      }
    }
    setBusy(true);
    try {
      const path = `/api/v1/users/${user.id}/${side === "al" ? "buy" : "sell"}`;
      const body =
        side === "al"
          ? { symbol: selected.symbol, ...(mode === "lot" ? { quantity: value } : { amount: value }) }
          : sellAll
            ? { symbol: selected.symbol, sell_all: true }
            : { symbol: selected.symbol, quantity: mode === "lot" ? value : Number(lots!.toFixed(6)) };
      const res = await api<MessageResponse>(path, { body });
      notify(orderResultMessage(res.message, res.price_as_of), "success");
      setText("");
      await refreshPortfolio();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Emir Girişi" icon={<ShoppingCart className="size-4 text-electric" />} badge={<CachedDataTag state={quote} />}>
      <div className="mb-3 rounded-xl border border-line bg-night/50 p-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate font-semibold text-white">{q?.name ?? selected.name}</p>
            <p className="font-mono text-xs text-slate-500">{selected.symbol}{currency ? ` · ${currency}` : ""}</p>
          </div>
          <div className="text-right">
            <p className="font-mono text-lg font-semibold tabular-nums text-white">{quote.loading && !q ? "…" : price(q?.price)}</p>
            <p className={`font-mono text-xs ${trendClass(q?.change_pct)}`}>{pct(q?.change_pct, 2, true)}</p>
          </div>
        </div>
        <p className="mt-2 text-[11px] text-slate-500">Varlığı değiştirmek için 1. modüldeki Canlı Piyasa terminalinden seçim yapın.</p>
      </div>

      {quote.error && !q ? (
        <ErrorNote text={quote.error} onRetry={quote.reload} />
      ) : !user ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-line bg-night/40 px-4 py-6 text-center text-sm text-slate-400">
          <Lock className="size-5 text-slate-500" />
          Emir verebilmek için sol paneldeki Yatırımcı Hesabı bölümünden giriş yapın veya yeni hesap oluşturun.
        </div>
      ) : q && !tradable ? (
        <div className="flex gap-3 rounded-xl border border-amber-400/40 bg-amber-400/10 p-4 text-sm text-amber-200">
          <Ban className="mt-0.5 size-5 shrink-0" />
          <div>
            <p className="font-semibold">Bu varlık işleme kapalıdır.</p>
            <p className="mt-1 text-xs leading-relaxed text-amber-200/80">
              {q.name} {currency} cinsinden işlem görmektedir. Sanal kasanız yalnızca TL ve USD cüzdanlarından oluştuğu için {currency} cinsinden
              varlıklarda alım-satım yapılamaz. Grafik ve yapay zekâ analizlerini incelemeye devam edebilirsiniz.
            </p>
          </div>
        </div>
      ) : (
        <>
          <div className="mb-3 grid grid-cols-2 gap-1 rounded-lg border border-line bg-night/60 p-1 text-sm font-semibold">
            <button onClick={() => setSide("al")} aria-pressed={side === "al"} className={`min-h-10 rounded-md py-1.5 transition lg:min-h-0 ${side === "al" ? "bg-emerald text-on-signal" : "text-slate-400 hover:text-white"}`}>
              Al
            </button>
            <button onClick={() => setSide("sat")} aria-pressed={side === "sat"} className={`min-h-10 rounded-md py-1.5 transition lg:min-h-0 ${side === "sat" ? "bg-coral text-on-signal" : "text-slate-400 hover:text-white"}`}>
              Sat
            </button>
          </div>
          <div className="mb-2 flex gap-3 text-xs">
            {(["lot", "tutar"] as const).map((m) => (
              <label key={m} className="flex cursor-pointer items-center gap-1.5 text-slate-300 max-lg:min-h-10">
                <input type="radio" className="accent-electric" checked={mode === m} onChange={() => setMode(m)} />
                {m === "lot" ? wholeLots ? "Lot miktarı (tam sayı)" : "Lot miktarı (kesirli)" : `Tutar (${currency})`}
              </label>
            ))}
          </div>
          <input
            className="input font-mono"
            inputMode={mode === "lot" && wholeLots ? "numeric" : "decimal"}
            aria-label={mode === "lot" ? "Lot miktarı" : `Tutar (${currency})`}
            placeholder={mode === "lot" ? (wholeLots ? "ör. 10" : "ör. 0,25") : "ör. 5.000"}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="mt-3 space-y-1.5 rounded-xl border border-line bg-night/50 p-3 text-xs">
            <Line label="Tahmini lot" value={lots != null ? qty(lots) : "—"} />
            <Line label="Tahmini tutar" value={total ? money(total, currency) : "—"} />
            <Line label="Fiyat zamanı" value={priceTime(q?.price_as_of) ?? "—"} />
            {side === "al" ? (
              <Line label={`Kullanılabilir ${currency}`} value={money(available, currency)} />
            ) : (
              <Line label="Portföydeki lot" value={holding ? qty(holding.quantity) : "0"} />
            )}
          </div>
          <div className="mt-3 flex gap-2">
            <button className={`${side === "al" ? "btn-buy" : "btn-sell"} flex-1`} disabled={busy || !backendOnline} onClick={() => submit(false)}>
              {busy ? "İşleniyor…" : side === "al" ? "Alış Emri Ver" : "Satış Emri Ver"}
            </button>
            {side === "sat" && holding && (
              <button className="btn-ghost" disabled={busy || !backendOnline} onClick={() => submit(true)}>
                Tümünü Sat
              </button>
            )}
          </div>
          <OfflineOrderNote note={offlineNote} className="mt-2" />
          {q?.price_stale && <p className="mt-2 text-[11px] text-amber-300">{FALLBACK_PRICE_NOTE}</p>}
          <p className="mt-2 text-[11px] text-slate-500">{wholeLots
              ? `Emirler anlık piyasa fiyatından gerçekleşir. ${WHOLE_LOT_RULE} Tutarla alımda lot aşağı yuvarlanır.`
              : "Emirler anlık piyasa fiyatından, en az 0,000001 lot hassasiyetle gerçekleşir."}</p>
        </>
      )}
    </Card>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-slate-400">{label}</span>
      <span className="font-mono tabular-nums text-slate-200">{value}</span>
    </div>
  );
}

function Positions() {
  const { user, portfolio, selectAsset } = useApp();
  return (
    <Card title="Açık Pozisyonlar" icon={<Briefcase className="size-4 text-electric" />} badge={<CachedDataTag state={{ data: user ? portfolio : null }} />}>
      {!user ? (
        <Empty text="Pozisyonlarınızı görmek için giriş yapın." icon={<Lock className="size-5" />} />
      ) : !portfolio ? (
        <Loading text="Portföy yükleniyor…" />
      ) : portfolio.holdings.length === 0 ? (
        <Empty text="Henüz açık pozisyonunuz yok. İlk alım emrinizi vererek başlayabilirsiniz." icon={<Briefcase className="size-5" />} />
      ) : (
        <div className="overflow-x-auto">
          <StaleNotice text={stalePriceWarning(portfolio.stale_symbols)} />
          <table className="w-full min-w-[560px] text-sm">
            <thead>
              <tr className="table-head">
                <th className="py-2 pr-2">Varlık</th>
                <th className="py-2 pr-2 text-right">Lot</th>
                <th className="py-2 pr-2 text-right">Ort. Maliyet</th>
                <th className="py-2 pr-2 text-right">Güncel Fiyat</th>
                <th className="py-2 pr-2 text-right">Piyasa Değeri</th>
                <th className="py-2 pr-2 text-right">Kâr / Zarar</th>
                <th className="py-2 text-right">Ağırlık</th>
              </tr>
            </thead>
            <tbody className="font-mono tabular-nums">
              {portfolio.holdings.map((h) => (
                <tr key={h.symbol} className="cursor-pointer border-b border-line/60 last:border-0 hover:bg-white/[0.03]" onClick={() => selectAsset({ symbol: h.symbol, name: h.symbol })}>
                  <td className="py-2.5 pr-2 font-sans">
                    <span className="font-semibold text-white">{h.symbol}</span>
                    <span className="ml-1.5 text-[10px] text-slate-500">{h.currency}</span>
                  </td>
                  <td className="py-2.5 pr-2 text-right text-slate-300">{qty(h.quantity)}</td>
                  <td className="py-2.5 pr-2 text-right text-slate-300">{price(h.avg_cost)}</td>
                  <td className="py-2.5 pr-2 text-right text-slate-200">
                    {price(h.price)}
                    {isPriceStale(h) && <StaleTag label={STALE_PRICE_TAG} title={STALE_PRICE_TAG_TITLE} />}
                  </td>
                  <td className="py-2.5 pr-2 text-right text-slate-200">{money(h.market_value, h.currency)}</td>
                  <td className={`py-2.5 pr-2 text-right ${trendClass(h.unrealized_pnl)}`}>
                    {money(h.unrealized_pnl, h.currency)}
                    <span className="block text-[10px]">{pct(h.unrealized_pnl_pct, 2, true)}</span>
                  </td>
                  <td className="py-2.5 text-right text-slate-300">{pct(h.weight_pct, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
            <Summary label="Nakit (TL karşılığı)" value={money(portfolio.totals.cash_try, "TRY")} />
            <Summary label="Yatırımdaki tutar" value={money(portfolio.totals.holdings_try, "TRY")} />
            <Summary label="Toplam getiri" value={pct(portfolio.totals.return_pct, 2, true)} tone={trendClass(portfolio.totals.return_pct)} />
          </div>
        </div>
      )}
    </Card>
  );
}

function Summary({ label, value, tone = "text-white" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="rounded-lg border border-line bg-night/50 px-3 py-2">
      <p className="text-slate-400">{label}</p>
      <p className={`font-mono font-semibold ${tone}`}>{value}</p>
    </div>
  );
}

function TransactionHistory() {
  const { user, portfolioVersion } = useApp();
  const tx = useFetch<Transaction[]>(user ? `/api/v1/users/${user.id}/transactions?limit=50` : null);
  useReloadOnChange(portfolioVersion, tx.reload);
  return (
    <Card title="İşlem Geçmişi" icon={<History className="size-4 text-electric" />} badge={<CachedDataTag state={tx} />}>
      {tx.loading && !tx.data ? (
        <Loading />
      ) : tx.error && !tx.data ? (
        <ErrorNote text={tx.error} onRetry={tx.reload} />
      ) : !tx.data?.length ? (
        <Empty text="Henüz bir işleminiz bulunmuyor." icon={<Receipt className="size-5" />} />
      ) : (
        <div className="max-h-[360px] overflow-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="sticky top-0 bg-glass">
              <tr className="table-head">
                <th className="py-2 pr-2">Tarih</th>
                <th className="py-2 pr-2">İşlem</th>
                <th className="py-2 pr-2">Varlık</th>
                <th className="py-2 pr-2 text-right">Lot</th>
                <th className="py-2 pr-2 text-right">Fiyat / Kur</th>
                <th className="py-2 pr-2 text-right">Tutar</th>
                <th className="py-2 text-right">Gerçekleşen K/Z</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {tx.data.map((t) => (
                <tr key={t.id} className="border-b border-line/60 last:border-0">
                  <td className="py-2 pr-2 text-xs text-slate-400">{dateTime(t.created_at)}</td>
                  <td className="py-2 pr-2">
                    <span
                      className={`badge ${t.kind === "ALIS" ? "bg-emerald/15 text-emerald-400" : t.kind === "SATIS" ? "bg-coral/15 text-red-400" : "bg-electric/15 text-electric"}`}
                    >
                      {t.kind_label}
                    </span>
                  </td>
                  <td className="py-2 pr-2 font-mono text-slate-200">
                    {t.symbol ?? `${t.currency} → ${t.currency === "TRY" ? "USD" : "TRY"}`}
                    {t.note && <span className="block font-sans text-[10px] text-slate-500">{t.note}</span>}
                  </td>
                  <td className="py-2 pr-2 text-right font-mono text-slate-300">{t.quantity != null ? qty(t.quantity) : "—"}</td>
                  <td className="py-2 pr-2 text-right font-mono text-slate-300">
                    {t.price != null ? price(t.price) : t.fx_rate != null ? num(t.fx_rate, 4) : "—"}
                  </td>
                  <td className="py-2 pr-2 text-right font-mono text-slate-200">{money(t.amount, t.currency)}</td>
                  <td className={`py-2 text-right font-mono ${trendClass(t.realized_pnl)}`}>{t.realized_pnl != null ? money(t.realized_pnl, t.currency) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
