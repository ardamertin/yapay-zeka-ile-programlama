"use client";

import { useEffect, useState } from "react";
import { ArrowDownUp, Banknote, DollarSign, RefreshCw, Star, Wallet, X } from "lucide-react";
import { useApp } from "./AppContext";
import { PasswordUpgradeCard } from "./AccountCard";
import { api, errorMessage, type MessageResponse, type Quote } from "@/lib/api";
import { equityView } from "@/lib/currency";
import { readCache } from "@/lib/cache";
import { money, num, parseInput, pct, trendClass } from "@/lib/format";
import { OfflineOrderNote } from "@/components/CachedDataTag";
import { offlineOrderNote } from "@/lib/dataStatus";

export function Sidebar() {
  return (
    <aside className="flex flex-col gap-4">
      <PasswordUpgradeCard />
      <WalletCards />
      <WatchlistCard />
      <FxDesk />
    </aside>
  );
}

function WatchlistCard() {
  const { watchlist, toggleWatchlist, selectAsset, selected } = useApp();
  return (
    <section className="card p-4">
      <h2 className="card-title mb-2">
        <Star className="size-4 text-electric" /> İzleme Listesi
      </h2>
      {watchlist.length === 0 ? (
        <p className="text-xs text-slate-500">
          Terminaldeki yıldız ikonuna tıklayarak enstrümanları favori izleme listenize ekleyin.
        </p>
      ) : (
        <ul className="space-y-1.5">
          {watchlist.map((symbol) => (
            <li key={symbol} className="flex items-center gap-1.5">
              <button
                onClick={() => selectAsset({ symbol, name: symbol })}
                className={`flex-1 truncate rounded-lg border px-2.5 py-1.5 text-left font-mono text-xs transition ${
                  selected.symbol === symbol ? "border-electric bg-electric/10 text-white" : "border-line bg-night/40 text-slate-300 hover:border-slate-600"
                }`}
              >
                {symbol.replace(".IS", "")}
              </button>
              <button
                onClick={() => toggleWatchlist(symbol)}
                title="İzleme listesinden çıkar"
                aria-label="İzleme listesinden çıkar"
                className="tap shrink-0 rounded-lg text-slate-500 transition hover:text-red-400"
              >
                <X className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function WalletCards() {
  const { user, portfolio, refreshPortfolio, displayCurrency } = useApp();
  const [spinning, setSpinning] = useState(false);
  if (!user) return null;
  const t = portfolio?.totals;
  const balances = portfolio?.user.balances ?? user.balances;
  const view = equityView(t, displayCurrency);

  return (
    <section className="card p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="card-title">
          <Wallet className="size-4 text-electric" /> Çift Cüzdan
        </h2>
        <button
          className="tap rounded-lg text-slate-400 transition hover:text-white"
          aria-label="Cüzdanı yenile"
          title="Cüzdanı yenile"
          onClick={async () => {
            setSpinning(true);
            await refreshPortfolio();
            setSpinning(false);
          }}
        >
          <RefreshCw className={`size-4 ${spinning ? "animate-spin" : ""}`} />
        </button>
      </div>
      <div className="grid grid-cols-2 gap-2.5">
        <WalletTile icon={<Banknote className="size-4" />} label="TL Bakiye" value={money(balances.TRY, "TRY")} />
        <WalletTile icon={<DollarSign className="size-4" />} label="USD Bakiye" value={money(balances.USD, "USD")} />
      </div>
      <div className="mt-2.5 rounded-xl border border-electric/30 bg-gradient-to-br from-electric/15 to-transparent p-3.5">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Toplam Net Varlık</p>
        <p className="mt-1 font-mono text-2xl font-semibold tabular-nums text-white">
          {t ? money(view.primary, view.primaryCurrency) : "…"}
        </p>
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs">
          <span className="text-slate-400">≈ {t ? money(view.secondary, view.secondaryCurrency) : "…"}</span>
          {t && <span className={`font-semibold ${trendClass(t.return_pct)}`}>Getiri: {pct(t.return_pct, 2, true)}</span>}
        </div>
        {view.fallback && (
          <p role="status" className="mt-2 text-[11px] text-amber-300">Euro kuru şu an alınamadı; tutar TL olarak gösteriliyor.</p>
        )}
        {portfolio && (
          <p className="mt-2 border-t border-line pt-2 text-[11px] text-slate-500">
            Canlı kur: 1 USD = {num(portfolio.fx_rate, 4)} TL
            {displayCurrency === "EUR" && portfolio.eur_rate ? ` · 1 EUR = ${num(portfolio.eur_rate, 4)} TL` : ""} · Yatırımdaki tutar: {money(t?.holdings_try, "TRY")}
          </p>
        )}
      </div>
    </section>
  );
}

function WalletTile({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="rounded-xl border border-line bg-night/50 p-3">
      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
        <span className="text-emerald">{icon}</span>
        {label}
      </p>
      <p className="mt-1 truncate font-mono text-[15px] font-semibold tabular-nums text-white" title={value}>
        {value}
      </p>
    </div>
  );
}

function FxDesk() {
  const { user, portfolio, config, notify, refreshPortfolio, backendOnline } = useApp();
  const [from, setFrom] = useState<"TRY" | "USD">("TRY");
  const [amountText, setAmountText] = useState("");
  const [rate, setRate] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (portfolio?.fx_rate) {
      setRate(portfolio.fx_rate);
      return;
    }
    // Oturum açıkken portföy yanıtı kuru zaten getirir: ayrı USD/TRY isteği atılmaz (şeridin önbelleği ara değer).
    if (user && !portfolio) {
      const cached = readCache<Record<string, Quote>>("ticker")?.value?.["USDTRY=X"]?.price;
      if (cached) setRate(cached);
      return;
    }
    api<Quote>("/api/v1/market/quote/USDTRY=X")
      .then((q) => setRate(q.price ?? null))
      .catch(() => setRate(null));
  }, [portfolio?.fx_rate, user, portfolio]);

  const spread = config?.fx_spread ?? 0.002;
  const amount = parseInput(amountText);
  const to = from === "TRY" ? "USD" : "TRY";
  const received = amount && rate ? (from === "TRY" ? amount / (rate * (1 + spread)) : amount * rate * (1 - spread)) : null;
  const effectiveRate = rate ? (from === "TRY" ? rate * (1 + spread) : rate * (1 - spread)) : null;
  const available = portfolio?.user.balances[from] ?? user?.balances[from];

  async function swap() {
    if (!user) {
      notify("Döviz takası yapmak için önce giriş yapmalısınız.", "error");
      return;
    }
    if (!amount || amount <= 0) {
      notify("Lütfen geçerli bir tutar girin.", "error");
      return;
    }
    setBusy(true);
    try {
      const res = await api<MessageResponse>(`/api/v1/users/${user.id}/fx-swap`, { body: { from_currency: from, amount } });
      notify(res.message, "success");
      setAmountText("");
      await refreshPortfolio();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card p-4">
      <h2 className="card-title mb-1">
        <ArrowDownUp className="size-4 text-electric" /> Anlık Döviz Bürosu
      </h2>
      <p className="mb-3 text-xs text-slate-500">TL ↔ USD anlık kurla takas (FX Swap)</p>

      <label htmlFor="fx-amount" className="mb-1 block text-xs text-slate-400">Gönderilecek tutar ({from})</label>
      <div className="flex gap-2">
        <input
          id="fx-amount"
          className="input font-mono"
          inputMode="decimal"
          aria-label={`Döviz takasında gönderilecek tutar (${from})`}
          placeholder="0,00"
          value={amountText}
          onChange={(e) => setAmountText(e.target.value)}
        />
        <button
          className="btn-ghost shrink-0 px-3"
          onClick={() => setFrom(to)}
          title="Yönü değiştir"
          aria-label={`Takas yönünü değiştir (şu an ${from} → ${to})`}
        >
          {from} → {to}
        </button>
      </div>
      {user && available != null && (
        <button className="mt-1 text-[11px] text-electric hover:underline max-lg:min-h-10" onClick={() => setAmountText(num(available, 2).replace(/\./g, ""))}>
          Kullanılabilir: {money(available, from)} (tamamını kullan)
        </button>
      )}

      <div className="mt-3 space-y-1.5 rounded-xl border border-line bg-night/50 p-3 text-xs">
        <Row label="Piyasa kuru" value={rate ? `1 USD = ${num(rate, 4)} TL` : "Kur alınamadı"} />
        <Row label={`Makas (%${num(spread * 100, 1)})`} value={effectiveRate ? `İşlem kuru: ${num(effectiveRate, 4)} TL` : "—"} />
        <div className="my-1 border-t border-line" />
        <Row label="Alacağınız tutar" value={received != null ? money(received, to) : "—"} strong />
      </div>

      <button className="btn-primary mt-3 w-full" onClick={swap} disabled={busy || !rate || !backendOnline}>
        <ArrowDownUp className="size-4" />
        {busy ? "Takas yapılıyor…" : `${from} → ${to} Takası Yap`}
      </button>
      <OfflineOrderNote note={offlineOrderNote(backendOnline)} className="mt-2 text-center" />
      {!user && <p className="mt-2 text-center text-[11px] text-slate-500">Hesaplama herkese açıktır; takas için giriş yapmalısınız.</p>}
    </section>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-slate-400">{label}</span>
      <span className={`text-right font-mono tabular-nums ${strong ? "text-sm font-semibold text-emerald-400" : "text-slate-200"}`}>{value}</span>
    </div>
  );
}
