"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle, Bot, CheckCircle2, Clock, History as HistoryIcon, ListChecks, Lock, Rocket, ShieldAlert,
  ShieldCheck, Siren, Sparkles, ThumbsDown, ThumbsUp,
} from "lucide-react";
import { useApp } from "../AppContext";
import { Card, Empty, ErrorNote, Loading, Skeleton, SkeletonLines } from "../ui";
import { ModelKarnesiNote } from "../ModelKarnesiNote";
import {
  api, errorMessage, type AutomationLevel, type MessageResponse, type OrderRecord, type OrderStatus,
  type OrdersResponse, type TradingSettings,
} from "@/lib/api";
import { CachedDataTag } from "@/components/CachedDataTag";
import { useFetch } from "@/lib/hooks";
import { dateTime, money, pct, qty } from "@/lib/format";
import { dailyLossUsage, isStaleData } from "@/lib/trading";
import { orderResultMessage } from "@/lib/priceTime";

const STALE_WARNING = "Güncel durum alınamadı, gösterilen bilgi eski olabilir.";

const AUTOMATION_INFO: Record<AutomationLevel, { title: string; detail: string; icon: typeof Sparkles }> = {
  oneri: {
    title: "Yalnızca Öneri",
    detail: "Model yalnızca deneysel sinyal üretir; emir verilmez. Kararı siz, Alım-Satım modülünden elle verirsiniz.",
    icon: Sparkles,
  },
  onayli: {
    title: "Onaylı Emir",
    detail: "Risk kontrolünden geçen deneysel model sinyalleri 'onay bekliyor' olarak hazırlanır; siz onaylamadan gönderilmez.",
    icon: ListChecks,
  },
  otomatik: {
    title: "Otomatik Emir",
    detail: "Risk kontrolünden geçen deneysel model sinyalleri doğrudan gönderilir. Şimdilik yalnızca sanal (PaperBroker) kasada kullanılabilir.",
    icon: Rocket,
  },
};

const SOURCE_LABELS: Record<string, string> = { kullanici: "Kullanıcı", yapay_zeka: "Yapay Zekâ", kopyalama: "Kopyalama" };

const STATUS_FILTERS: { value: OrderStatus | "ALL"; label: string }[] = [
  { value: "ALL", label: "Tümü" },
  { value: "ONERI", label: "Öneri (emir verilmedi)" },
  { value: "ONAY_BEKLIYOR", label: "Onay bekliyor" },
  { value: "ISLENIYOR", label: "İşleniyor" },
  { value: "GERCEKLESTI", label: "Gerçekleşti" },
  { value: "REDDEDILDI", label: "Risk motoru reddetti" },
  { value: "IPTAL", label: "İptal edildi" },
  { value: "HATA", label: "Gerçekleşemedi" },
];

function statusTone(status: OrderStatus): string {
  switch (status) {
    case "GERCEKLESTI":
      return "bg-emerald/15 text-emerald-400";
    case "REDDEDILDI":
    case "HATA":
      return "bg-coral/15 text-red-400";
    case "ONAY_BEKLIYOR":
    case "ISLENIYOR":
      return "bg-electric/15 text-electric";
    default:
      return "bg-white/10 text-slate-300";
  }
}

function StaleWarning({ className = "" }: { className?: string }) {
  return (
    <p className={`flex items-start gap-1.5 rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs font-semibold text-amber-300 ${className}`}>
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {STALE_WARNING}
    </p>
  );
}

// --------------------------------------------------------------------------- özel onay penceresi (window.confirm yerine)
function ConfirmDialog({
  open, title, description, confirmLabel = "Onayla", cancelLabel = "Vazgeç", danger, onConfirm, onCancel,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const onCancelRef = useRef(onCancel);
  onCancelRef.current = onCancel;

  useEffect(() => {
    if (!open) return;
    cancelRef.current?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCancelRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
        "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])",
      );
      if (!focusable || focusable.length === 0) return;
      const list = Array.from(focusable);
      const first = list[0];
      const last = list[list.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onCancel(); }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="islem-merkezi-onay-baslik"
        aria-describedby="islem-merkezi-onay-aciklama"
        className="w-full max-w-sm rounded-2xl border border-line bg-night p-4 shadow-2xl"
      >
        <h2 id="islem-merkezi-onay-baslik" className="text-sm font-semibold text-white">{title}</h2>
        <p id="islem-merkezi-onay-aciklama" className="mt-2 text-xs leading-relaxed text-slate-400">{description}</p>
        <div className="mt-4 flex gap-2">
          <button ref={cancelRef} className="btn flex-1 bg-white/10 text-slate-200 hover:bg-white/15" onClick={onCancel}>
            {cancelLabel}
          </button>
          <button
            className={`btn flex-1 ${danger ? "bg-coral text-on-signal hover:brightness-110" : "btn-buy"}`}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

export function TradingCenter() {
  const { user } = useApp();
  const settings = useFetch<TradingSettings>(user ? `/api/v1/users/${user.id}/trading-settings` : null, 15_000, { cache: false });

  if (!user) {
    return (
      <Card title="İşlem Merkezi" icon={<ShieldAlert className="size-4 text-electric" />}>
        <Empty text="Otomasyon ayarlarını, acil durdurmayı ve emir onaylarını görmek için giriş yapın." icon={<Lock className="size-5" />} />
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <StatusStrip settings={settings.data} loading={settings.loading} error={settings.error} onRetry={settings.reload} />
      <div className="grid gap-4 lg:grid-cols-2">
        <EmergencyStop userId={user.id} settings={settings.data} error={settings.error} onChanged={settings.reload} />
        <AutomationSelector userId={user.id} settings={settings.data} onChanged={settings.reload} />
      </div>
      <PendingOrders userId={user.id} onChanged={settings.reload} />
      <OrderHistory userId={user.id} />
    </div>
  );
}

// --------------------------------------------------------------------------- 1. durum şeridi
function StatusStrip({
  settings, loading, error, onRetry,
}: { settings: TradingSettings | null; loading: boolean; error: string | null; onRetry: () => void }) {
  if (error && !settings) return <ErrorNote text={error} onRetry={onRetry} />;
  if (loading && !settings) {
    return (
      <Card title="Durum Şeridi" icon={<ShieldAlert className="size-4 text-electric" />}>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-16 rounded-xl" />)}
        </div>
      </Card>
    );
  }
  if (!settings) return null;

  const usage = dailyLossUsage(settings.daily_realized_pnl_try, settings.limits.max_daily_loss_try);
  const stopped = settings.kill_switch || settings.global_kill_switch;
  const stale = isStaleData(error, settings);

  return (
    <Card title="Durum Şeridi" icon={<ShieldAlert className="size-4 text-electric" />}>
      {stale && <StaleWarning className="mb-2.5" />}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="rounded-xl border border-electric/40 bg-electric/10 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-electric">İşlem Kipi</p>
          <p className="mt-1 text-lg font-bold tracking-wide text-white">{settings.trading_mode.toUpperCase()}</p>
          <p className="mt-0.5 text-[11px] text-slate-300">Broker: {settings.broker}{settings.is_live ? "" : " (sanal)"}</p>
        </div>
        <div className="rounded-xl border border-line bg-night/50 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Otomasyon Seviyesi</p>
          <p className="mt-1 truncate text-sm font-semibold text-white">{settings.automation_label}</p>
        </div>
        <div className="rounded-xl border border-line bg-night/50 p-3 sm:col-span-2">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Günlük Gerçekleşen Kâr/Zarar</p>
          <p className={`mt-1 font-mono text-sm font-semibold ${settings.daily_realized_pnl_try < 0 ? "text-coral" : "text-emerald-400"}`}>
            {money(settings.daily_realized_pnl_try, "TRY")}
          </p>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-night">
            <div
              className={`h-full rounded-full transition-all ${usage.usedPct >= 100 ? "bg-coral" : usage.usedPct >= 70 ? "bg-amber-400" : "bg-emerald"}`}
              style={{ width: `${usage.usedPct}%` }}
            />
          </div>
          <p className="mt-1 text-[11px] text-slate-500">
            Günlük zarar limitinin {pct(usage.usedPct, 0)} kullanıldı ({money(usage.usedTry, "TRY")} / {money(settings.limits.max_daily_loss_try, "TRY")})
          </p>
        </div>
      </div>
      <div className={`mt-2.5 flex items-center gap-2 rounded-xl border px-3 py-2 text-sm font-semibold ${
        stopped ? "border-coral/40 bg-coral/10 text-red-300" : "border-emerald/30 bg-emerald/10 text-emerald-400"
      }`}
      >
        {stopped ? <Siren className="size-4 shrink-0" /> : <ShieldCheck className="size-4 shrink-0" />}
        {settings.global_kill_switch
          ? "Platform genelinde acil durdurma etkin; hiçbir kullanıcıdan emir kabul edilmiyor."
          : settings.kill_switch
            ? "Hesabınızda acil durdurma etkin; yeni emir verilemiyor."
            : "Acil durdurma kapalı; emirler normal şekilde risk kontrolünden geçiyor."}
      </div>
    </Card>
  );
}

// --------------------------------------------------------------------------- 2. acil durdur
function EmergencyStop({
  userId, settings, error, onChanged,
}: { userId: number; settings: TradingSettings | null; error: string | null; onChanged: () => void }) {
  const { notify } = useApp();
  const [busy, setBusy] = useState(false);
  const [pendingAction, setPendingAction] = useState<"activate" | "deactivate" | null>(null);
  const active = settings?.kill_switch ?? false;
  const globallyStopped = settings?.global_kill_switch ?? false;
  const stale = isStaleData(error, settings);

  async function run(nextActive: boolean) {
    setBusy(true);
    try {
      const res = await api<MessageResponse & { kill_switch: boolean }>(`/api/v1/users/${userId}/kill-switch`, { body: { active: nextActive } });
      notify(res.message, nextActive ? "info" : "success");
      onChanged();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  }

  function toggle(nextActive: boolean) {
    setPendingAction(nextActive ? "activate" : "deactivate");
  }

  function confirmToggle() {
    const nextActive = pendingAction === "activate";
    setPendingAction(null);
    void run(nextActive);
  }

  return (
    <Card title="Acil Durdurma" icon={<Siren className="size-4 text-electric" />}>
      <p className="mb-3 text-xs leading-relaxed text-slate-400">
        Acil durdurma açıldığında hesabınızdan yeni emir verilemez; otomasyon seviyeniz ne olursa olsun model sinyalleri de gönderime dönüşmez.
        Yanlışlıkla tetiklenmemesi için etkinleştirme bir onay penceresi ister.
      </p>
      {stale && <StaleWarning className="mb-3" />}
      {globallyStopped && (
        <p className="mb-3 rounded-lg border border-coral/40 bg-coral/10 px-3 py-2 text-xs text-red-300">
          Platform genelinde acil durdurma yönetici tarafından etkinleştirildi; hesap ayarınızdan bağımsız olarak şu anda hiçbir emir kabul edilmiyor.
        </p>
      )}
      {active ? (
        <div className="flex flex-col gap-2.5">
          <div className="flex items-center gap-2 rounded-xl border border-coral/40 bg-coral/10 px-3 py-2.5 text-sm font-semibold text-red-300">
            <Siren className="size-4 shrink-0 animate-pulse" /> Hesabınızda acil durdurma etkin.
          </div>
          <button className="btn-buy w-full" disabled={busy} onClick={() => toggle(false)}>
            <ShieldCheck className="size-4" /> {busy ? "İşleniyor…" : "Acil Durdurmayı Kaldır"}
          </button>
        </div>
      ) : (
        <button
          className="btn w-full bg-coral text-on-signal shadow-glow-down hover:brightness-110 disabled:opacity-50"
          disabled={busy || !settings}
          onClick={() => toggle(true)}
        >
          <Siren className="size-5" /> {busy ? "İşleniyor…" : "ACİL DURDUR"}
        </button>
      )}
      <ConfirmDialog
        open={pendingAction !== null}
        title={pendingAction === "activate" ? "Acil durdurmayı etkinleştir" : "Acil durdurmayı kaldır"}
        description={
          pendingAction === "activate"
            ? "Acil durdurmayı etkinleştirmek üzeresiniz. Etkinleştirildiğinde hesabınızdan yeni hiçbir emir kabul edilmeyecek (mevcut pozisyonlarınız etkilenmez). Devam etmek istediğinize emin misiniz?"
            : "Acil durdurmayı kaldırmak üzeresiniz. Kaldırıldığında hesabınızdan yeni emirler, otomasyon seviyeniz ne olursa olsun, yeniden normal şekilde risk kontrolünden geçerek kabul edilmeye başlayacak. Devam etmek istediğinize emin misiniz?"
        }
        confirmLabel={pendingAction === "activate" ? "Acil Durdur" : "Kaldır"}
        cancelLabel="Vazgeç"
        danger={pendingAction === "activate"}
        onConfirm={confirmToggle}
        onCancel={() => setPendingAction(null)}
      />
    </Card>
  );
}

// --------------------------------------------------------------------------- 3. otomasyon seviyesi
function AutomationSelector({
  userId, settings, onChanged,
}: { userId: number; settings: TradingSettings | null; onChanged: () => void }) {
  const { notify } = useApp();
  const [busy, setBusy] = useState<AutomationLevel | null>(null);

  async function select(level: AutomationLevel) {
    if (level === settings?.automation_level || busy) return;
    setBusy(level);
    try {
      const res = await api<{ message: string; automation_level: AutomationLevel }>(`/api/v1/users/${userId}/automation`, { body: { level } });
      notify(res.message, "success");
      onChanged();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card title="Otomasyon Seviyesi" icon={<Bot className="size-4 text-electric" />}>
      <div className="flex flex-col gap-2">
        {(Object.keys(AUTOMATION_INFO) as AutomationLevel[]).map((level) => {
          const info = AUTOMATION_INFO[level];
          const Icon = info.icon;
          const on = settings?.automation_level === level;
          return (
            <button
              key={level}
              disabled={!settings || busy !== null}
              onClick={() => select(level)}
              className={`flex items-start gap-3 rounded-xl border px-3 py-2.5 text-left transition disabled:cursor-not-allowed ${
                on ? "border-electric bg-electric/10" : "border-line bg-night/40 hover:border-slate-600"
              }`}
            >
              <Icon className={`mt-0.5 size-4 shrink-0 ${on ? "text-electric" : "text-slate-500"}`} />
              <span className="min-w-0 flex-1">
                <span className={`block text-sm font-semibold ${on ? "text-white" : "text-slate-300"}`}>
                  {info.title} {busy === level && "(kaydediliyor…)"}
                </span>
                <span className="mt-0.5 block text-[11px] leading-relaxed text-slate-500">{info.detail}</span>
              </span>
              {on && <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-electric" />}
            </button>
          );
        })}
      </div>
      <ModelKarnesiNote className="mt-3" />
    </Card>
  );
}

// --------------------------------------------------------------------------- 4. onay bekleyen emirler
function PendingOrders({ userId, onChanged }: { userId: number; onChanged: () => void }) {
  const { notify, refreshPortfolio } = useApp();
  const pending = useFetch<OrdersResponse>(`/api/v1/users/${userId}/orders?status=ONAY_BEKLIYOR&limit=50`, 15_000, { cache: false });
  const [busyId, setBusyId] = useState<number | null>(null);

  async function act(orderId: number, action: "approve" | "cancel") {
    setBusyId(orderId);
    try {
      const res = await api<MessageResponse>(`/api/v1/users/${userId}/orders/${orderId}/${action}`, { method: "POST" });
      notify(orderResultMessage(res.message ?? (action === "approve" ? "Emir onaylandı." : "Emir reddedildi."), res.price_as_of), action === "approve" ? "success" : "info");
      pending.reload();
      onChanged();
      await refreshPortfolio();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusyId(null);
    }
  }

  const stale = isStaleData(pending.error, pending.data);

  return (
    <Card title="Onay Bekleyen Emirler" icon={<ListChecks className="size-4 text-electric" />}>
      {stale && <StaleWarning className="mb-3" />}
      {pending.loading && !pending.data ? (
        <SkeletonLines lines={2} label="Onay bekleyen emirler yükleniyor…" />
      ) : pending.error && !pending.data ? (
        <ErrorNote text={pending.error} onRetry={pending.reload} />
      ) : !pending.data?.orders.length ? (
        <Empty text="Şu anda onayınızı bekleyen bir emir yok." icon={<ListChecks className="size-5" />} />
      ) : (
        <div className="flex flex-col gap-3">
          {pending.data.orders.map((o) => (
            <PendingOrderCard key={o.id} order={o} busy={busyId === o.id} onApprove={() => act(o.id, "approve")} onReject={() => act(o.id, "cancel")} />
          ))}
        </div>
      )}
    </Card>
  );
}

function PendingOrderCard({ order, busy, onApprove, onReject }: { order: OrderRecord; busy: boolean; onApprove: () => void; onReject: () => void }) {
  return (
    <div className="rounded-xl border border-electric/30 bg-night/50 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono font-semibold text-white">{order.symbol}</span>
            <span className={`badge ${order.side === "AL" ? "bg-emerald/15 text-emerald-400" : "bg-coral/15 text-red-400"}`}>{order.side}</span>
            <span className="badge bg-white/10 text-slate-300">{SOURCE_LABELS[order.source] ?? order.source}</span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">{dateTime(order.created_at)}</p>
        </div>
        <p className="font-mono text-sm font-semibold text-white">
          {order.value_try != null ? money(order.value_try, "TRY") : order.quantity != null ? `${qty(order.quantity)} lot` : "—"}
        </p>
      </div>

      {order.reason && (
        <p className="mt-2.5 flex items-start gap-1.5 text-xs leading-relaxed text-slate-300">
          <Sparkles className="mt-0.5 size-3.5 shrink-0 text-electric" />
          <span><span className="font-semibold text-slate-200">Model sinyalinin gerekçesi: </span>{order.reason}</span>
        </p>
      )}
      {order.risk_summary && (
        <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-slate-400">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-emerald-400" />
          <span><span className="font-semibold text-slate-300">Risk kontrolü: </span>{order.risk_summary}</span>
        </p>
      )}

      <p className="mt-2.5 flex items-center gap-1.5 text-[11px] text-slate-500">
        <Clock className="size-3.5 shrink-0" /> Onayladığınızda emir güncel piyasa fiyatı ve güncel risk durumuyla yeniden değerlendirilir.
      </p>

      <div className="mt-3 flex gap-2">
        <button className="btn-buy flex-1" disabled={busy} onClick={onApprove}>
          <ThumbsUp className="size-4" /> {busy ? "İşleniyor…" : "Onayla"}
        </button>
        <button className="btn-sell flex-1" disabled={busy} onClick={onReject}>
          <ThumbsDown className="size-4" /> Reddet
        </button>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- 5. emir geçmişi
function OrderHistory({ userId }: { userId: number }) {
  const [status, setStatus] = useState<OrderStatus | "ALL">("ALL");
  const path = `/api/v1/users/${userId}/orders?limit=100${status === "ALL" ? "" : `&status=${status}`}`;
  const history = useFetch<OrdersResponse>(path, undefined, { cache: false });

  return (
    <Card
      title="Emir Geçmişi (Denetim Kaydı)"
      icon={<HistoryIcon className="size-4 text-electric" />}
      badge={<CachedDataTag state={history} />}
      action={
        <select
          className="input w-auto py-1.5 text-xs"
          value={status}
          onChange={(e) => setStatus(e.target.value as OrderStatus | "ALL")}
          aria-label="Emir durumuna göre filtrele"
        >
          {STATUS_FILTERS.map((f) => (
            <option key={f.value} value={f.value}>{f.label}</option>
          ))}
        </select>
      }
    >
      {history.loading && !history.data ? (
        <Loading text="Emir geçmişi yükleniyor…" />
      ) : history.error && !history.data ? (
        <ErrorNote text={history.error} onRetry={history.reload} />
      ) : !history.data?.orders.length ? (
        <Empty text="Bu filtreye uyan emir bulunamadı." icon={<HistoryIcon className="size-5" />} />
      ) : (
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead className="sticky top-0 bg-glass">
              <tr className="table-head">
                <th className="py-2 pr-2">Tarih</th>
                <th className="py-2 pr-2">Kaynak</th>
                <th className="py-2 pr-2">Varlık</th>
                <th className="py-2 pr-2">Yön</th>
                <th className="py-2 pr-2 text-right">Tutar</th>
                <th className="py-2 pr-2">Durum</th>
                <th className="py-2">Gerekçe / Sonuç</th>
              </tr>
            </thead>
            <tbody>
              {history.data.orders.map((o) => (
                <tr key={o.id} className="border-b border-line/60 last:border-0 align-top">
                  <td className="py-2.5 pr-2 whitespace-nowrap text-xs text-slate-400">{dateTime(o.created_at)}</td>
                  <td className="py-2.5 pr-2 text-xs text-slate-300">{SOURCE_LABELS[o.source] ?? o.source}</td>
                  <td className="py-2.5 pr-2 font-mono text-slate-200">{o.symbol}</td>
                  <td className="py-2.5 pr-2">
                    <span className={`badge ${o.side === "AL" ? "bg-emerald/15 text-emerald-400" : o.side === "SAT" ? "bg-coral/15 text-red-400" : "bg-white/10 text-slate-300"}`}>
                      {o.side}
                    </span>
                  </td>
                  <td className="py-2.5 pr-2 text-right font-mono text-slate-200">
                    {o.value_try != null ? money(o.value_try, "TRY") : o.quantity != null ? `${qty(o.quantity)} lot` : "—"}
                  </td>
                  <td className="py-2.5 pr-2">
                    <span className={`badge ${statusTone(o.status)}`}>{o.status_label}</span>
                  </td>
                  <td className="py-2.5 max-w-[280px] text-xs leading-relaxed text-slate-400">
                    {o.status === "REDDEDILDI" ? (o.risk_summary ?? o.result_message ?? "—") : (o.result_message ?? o.reason ?? "—")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
