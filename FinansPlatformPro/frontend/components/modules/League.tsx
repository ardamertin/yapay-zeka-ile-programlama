"use client";

import { Fragment, useState } from "react";
import { ChevronDown, Copy, Crown, Medal, RefreshCw, Trophy, Users } from "lucide-react";
import { useApp } from "../AppContext";
import { Card, Empty, ErrorNote, Loading, StaleNotice, StaleTag } from "../ui";
import { UserAvatar } from "../UserAvatar";
import { api, errorMessage, type PortfolioView, type Ranking } from "@/lib/api";
import { useFetch, useReloadOnChange } from "@/lib/hooks";
import { money, pct, trendClass } from "@/lib/format";
import { STALE_PRICE_TAG, STALE_PRICE_TAG_TITLE, isPriceStale, stalePriceWarning } from "@/lib/stalePrice";
import { CachedDataTag } from "@/components/CachedDataTag";
import { OfflineOrderNote } from "@/components/CachedDataTag";
import { offlineOrderNote } from "@/lib/dataStatus";
import { orderResultMessage } from "@/lib/priceTime";

export function League() {
  const { user, notify, refreshPortfolio, portfolioVersion, avatarId, backendOnline } = useApp();
  const offlineNote = offlineOrderNote(backendOnline);
  const board = useFetch<{ title: string; count: number; rankings: Ranking[]; stale_symbols?: string[] }>("/api/v1/leaderboard?limit=50", 60_000);
  useReloadOnChange(portfolioVersion, board.reload);
  const [open, setOpen] = useState<number | null>(null);
  const [copying, setCopying] = useState<number | null>(null);

  async function copy(leader: Ranking) {
    if (!user) return;
    if (!window.confirm(`${leader.display_name} adlı yatırımcının portföy ağırlıkları, nakit bakiyenizle orantılı olarak kasanıza kopyalanacak. Onaylıyor musunuz?`)) return;
    setCopying(leader.user_id);
    try {
      const res = await api<{ message: string; price_as_of?: string }>(`/api/v1/users/${user.id}/copy`, { body: { leader_id: leader.user_id } });
      notify(orderResultMessage(res.message, res.price_as_of), "success");
      await refreshPortfolio();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setCopying(null);
    }
  }

  const rows = board.data?.rankings ?? [];
  const podium = rows.slice(0, 3);

  return (
    <div className="flex flex-col gap-4">
      {podium.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-3">
          {podium.map((r) => (
            <div
              key={r.user_id}
              className={`card relative overflow-hidden p-4 ${r.rank === 1 && r.return_pct > 0 ? "border-amber-400/50" : r.rank === 3 ? "border-orange-700/50" : "border-slate-400/40"}`}
            >
              <div className="flex items-center gap-3">
                {r.rank === 1 && r.return_pct > 0 ? <Crown className="size-7 shrink-0 text-amber-400" /> : <Medal className={`size-7 shrink-0 ${r.rank === 3 ? "text-orange-500" : "text-slate-300"}`} />}
                <UserAvatar userId={r.user_id} hasImage={r.has_avatar_image} displayName={r.display_name}
                  avatarId={user?.id === r.user_id ? avatarId : null} className="size-10 rounded-xl" />
                <div className="min-w-0">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{r.title}</p>
                  <p className="truncate font-semibold text-white">{r.display_name}</p>
                </div>
              </div>
              <p className="mt-3 font-mono text-xl font-semibold text-white">{money(r.equity_try, "TRY")}</p>
              <p className={`font-mono text-sm font-semibold ${trendClass(r.return_pct)}`}>{pct(r.return_pct, 2, true)}</p>
            </div>
          ))}
        </div>
      )}

      <Card
        title={board.data?.title ?? "Yatırımcı Ligi"}
        badge={<CachedDataTag state={board} />}
        icon={<Trophy className="size-4 text-electric" />}
        action={
          <button className="btn-ghost px-2 py-1 text-xs" onClick={board.reload}>
            <RefreshCw className={`size-3.5 ${board.loading ? "animate-spin" : ""}`} /> Yenile
          </button>
        }
      >
        <OfflineOrderNote note={offlineNote} className="mb-2" />
        {board.loading && !board.data ? (
          <Loading text="Lig sıralaması hesaplanıyor…" />
        ) : board.error && !board.data ? (
          <ErrorNote text={board.error} onRetry={board.reload} />
        ) : rows.length === 0 ? (
          <Empty text="Ligde henüz yatırımcı yok. İlk hesabı siz oluşturun!" icon={<Users className="size-6" />} />
        ) : (
          <div className="overflow-x-auto">
            <StaleNotice text={stalePriceWarning(board.data?.stale_symbols)} />
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="py-2 pr-2">Sıra</th>
                  <th className="py-2 pr-2">Yatırımcı</th>
                  <th className="py-2 pr-2 text-right">Net Varlık</th>
                  <th className="py-2 pr-2 text-right">Getiri</th>
                  <th className="py-2 pr-2 text-right">Varlık Sayısı</th>
                  <th className="py-2 text-right">İşlem</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const self = user?.id === r.user_id;
                  return (
                    <Fragment key={r.user_id}>
                      <tr className={`border-b border-line/60 ${self ? "bg-electric/[0.07]" : ""}`}>
                        <td className="py-2.5 pr-2 font-mono text-slate-400">#{r.rank}</td>
                        <td className="py-2.5 pr-2">
                          <button className="flex items-center gap-1.5 text-left" onClick={() => setOpen(open === r.user_id ? null : r.user_id)}>
                            <ChevronDown className={`size-3.5 text-slate-500 transition ${open === r.user_id ? "rotate-180" : ""}`} />
                            <UserAvatar userId={r.user_id} hasImage={r.has_avatar_image} displayName={r.display_name}
                              avatarId={self ? avatarId : null} className="size-8 rounded-lg" textClass="text-[11px]" />
                            <span>
                              <span className="font-semibold text-white">{r.display_name}</span>
                              {self && <span className="ml-1.5 rounded bg-electric/20 px-1 text-[10px] text-electric">Siz</span>}
                              <span className="block text-xs text-slate-500">@{r.username}</span>
                            </span>
                          </button>
                        </td>
                        <td className="py-2.5 pr-2 text-right font-mono text-slate-200">{money(r.equity_try, "TRY")}</td>
                        <td className={`py-2.5 pr-2 text-right font-mono font-semibold ${trendClass(r.return_pct)}`}>
                          {pct(r.return_pct, 2, true)}
                          {isPriceStale(r) && <StaleTag label={STALE_PRICE_TAG} title={STALE_PRICE_TAG_TITLE} />}
                        </td>
                        <td className="py-2.5 pr-2 text-right font-mono text-slate-300">{r.holding_count}</td>
                        <td className="py-2.5 text-right">
                          <button
                            className="btn-primary px-2.5 py-1 text-xs"
                            disabled={!user || self || r.holding_count === 0 || copying !== null || !backendOnline}
                            title={offlineNote ?? (!user ? "Kopyalamak için giriş yapın" : self ? "Kendi portföyünüzü kopyalayamazsınız" : r.holding_count === 0 ? "Bu yatırımcının açık pozisyonu yok" : "Portföyü kopyala")}
                            onClick={() => copy(r)}
                          >
                            <Copy className="size-3.5" /> {copying === r.user_id ? "Kopyalanıyor…" : "Portföyü Kopyala"}
                          </button>
                        </td>
                      </tr>
                      {open === r.user_id && (
                        <tr className="border-b border-line/60 bg-night/40">
                          <td colSpan={6} className="px-4 py-3">
                            <LeaderWeights userId={r.user_id} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
            <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
              Sıralama, başlangıç sermayesine göre toplam getiri yüzdesiyle yapılır. Portföy kopyalama; liderin varlık ağırlıklarını TL + USD nakit gücünüzle
              orantılı biçimde tek işlemde uygular, gerekirse eksik tutarı diğer cüzdanınızdan otomatik döviz takasıyla karşılar.
            </p>
          </div>
        )}
      </Card>
    </div>
  );
}

function LeaderWeights({ userId }: { userId: number }) {
  const { data, error, loading } = useFetch<PortfolioView>(`/api/v1/users/${userId}/portfolio`);
  if (loading) return <Loading text="Portföy ağırlıkları yükleniyor…" className="py-2" />;
  if (error) return <p className="text-xs text-red-400">{error}</p>;
  if (!data?.holdings.length) return <p className="text-xs text-slate-500">Bu yatırımcının açık pozisyonu bulunmuyor; tüm varlığı nakitte.</p>;
  const cashPct = Math.max(0, 100 - data.holdings.reduce((s, h) => s + h.weight_pct, 0));
  return (
    <div>
      <div className="flex h-3 overflow-hidden rounded-full bg-line">
        {data.holdings.map((h, i) => (
          <div key={h.symbol} title={`${h.name ?? h.symbol}: ${pct(h.weight_pct)}`} style={{ width: `${h.weight_pct}%`, background: `hsl(${(i * 67) % 360} 70% 55%)` }} />
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {data.holdings.map((h, i) => (
          <span key={h.symbol} className="flex items-center gap-1.5 text-slate-300">
            <span className="size-2 rounded-full" style={{ background: `hsl(${(i * 67) % 360} 70% 55%)` }} />
            <span className="font-mono">{h.symbol}</span> {pct(h.weight_pct)}
            <span className={trendClass(h.unrealized_pnl_pct)}>({pct(h.unrealized_pnl_pct, 2, true)})</span>
            {isPriceStale(h) && <StaleTag label={STALE_PRICE_TAG} title={STALE_PRICE_TAG_TITLE} />}
          </span>
        ))}
        <span className="text-slate-500">Nakit {pct(cashPct)}</span>
      </div>
    </div>
  );
}
