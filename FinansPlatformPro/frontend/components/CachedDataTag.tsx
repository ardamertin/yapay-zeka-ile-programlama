"use client";

import { History } from "lucide-react";
import { useApp } from "@/components/AppContext";
import { CACHED_DATA_TITLE, cachedDataLabel } from "@/lib/dataStatus";

/** Kart başlığında "Son alınan veri gösteriliyor" etiketi: ekrandaki veri güncellenemiyor (istek başarısız ya da sunucu yok). */
export function CachedDataTag({ state }: { state: { data: unknown; error?: string | null } }) {
  const { backendOnline } = useApp();
  const label = cachedDataLabel({ ...state, online: backendOnline });
  if (!label) return null;
  return (
    <span
      role="status"
      title={CACHED_DATA_TITLE}
      className="inline-flex items-center gap-1 rounded-full border border-amber-400/50 px-2 py-0.5 text-[11px] font-medium text-amber-300"
    >
      <History className="size-3" aria-hidden="true" />
      {label}
    </span>
  );
}

/** Sunucuya ulaşılamazken emir/takas/kopyalama düğmelerinin altında gösterilen not. */
export function OfflineOrderNote({ note, className = "" }: { note: string | null; className?: string }) {
  if (!note) return null;
  return (
    <p role="status" className={`text-[11px] font-medium text-red-300 ${className}`}>
      {note}
    </p>
  );
}
