import { AlertTriangle, Loader2 } from "lucide-react";
import type { ReactNode } from "react";

export function Card({ title, icon, badge, action, children, className = "" }: {
  title?: ReactNode;
  icon?: ReactNode;
  /** Başlığın yanında gösterilen durum etiketi (ör. "Son alınan veri gösteriliyor"). */
  badge?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card p-4 ${className}`}>
      {(title || action) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && (
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <h2 className="card-title">
                {icon}
                {title}
              </h2>
              {badge}
            </div>
          )}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Loading({ text = "Veriler yükleniyor…", className = "" }: { text?: string; className?: string }) {
  return (
    <div className={`flex items-center justify-center gap-2 py-8 text-sm text-slate-400 ${className}`}>
      <Loader2 className="size-4 animate-spin text-electric" /> {text}
    </div>
  );
}

/** Bayat fiyat uyarısı: metinle anlatılır, yalnızca renge dayanmaz. */
export function StaleNotice({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <p role="status" className="mb-3 flex items-start gap-2 rounded-xl border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <span>{text}</span>
    </p>
  );
}

/** Satır içi "eski fiyat" etiketi. */
export function StaleTag({ label, title }: { label: string; title: string }) {
  return (
    <span title={title} className="ml-1.5 inline-block rounded border border-amber-400/50 px-1 font-sans text-[10px] font-medium text-amber-300">
      {label}
    </span>
  );
}

export function ErrorNote({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-coral/30 bg-coral/10 px-4 py-5 text-center text-sm text-red-300">
      <AlertTriangle className="size-5" />
      <p>{text}</p>
      {onRetry && (
        <button className="btn-ghost mt-1 py-1 text-xs" onClick={onRetry}>
          Tekrar dene
        </button>
      )}
    </div>
  );
}

export function Empty({ text, icon }: { text: string; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 py-8 text-center text-sm text-slate-500">
      {icon}
      <p>{text}</p>
    </div>
  );
}

export function Disclaimer({ text }: { text?: string }) {
  if (!text) return null;
  return <p className="mt-3 border-t border-line pt-2 text-[11px] leading-relaxed text-slate-500">{text}</p>;
}

export function DecisionBadge({ decision, className = "" }: { decision: string; className?: string }) {
  const tone =
    decision === "AL"
      ? "bg-emerald/15 text-emerald-400 ring-emerald/40"
      : decision === "SAT"
        ? "bg-coral/15 text-red-400 ring-coral/40"
        : "bg-amber-500/15 text-amber-300 ring-amber-400/40";
  return <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-bold ring-1 ${tone} ${className}`}>{decision}</span>;
}

export function Stat({ label, value, tone = "text-white", hint }: { label: string; value: ReactNode; tone?: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-line bg-night/50 p-3" title={hint}>
      <p className="text-xs font-medium text-slate-400">{label}</p>
      <p className={`mt-1 font-mono text-lg font-semibold tabular-nums ${tone}`}>{value}</p>
    </div>
  );
}

/** Veri gelene kadar içerik düzenini koruyan iskelet yükleyici. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-md bg-line/70 ${className}`} aria-hidden="true" />;
}

export function SkeletonLines({ lines = 4, label = "Yükleniyor…" }: { lines?: number; label?: string }) {
  return (
    <div className="space-y-3" role="status" aria-label={label}>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="space-y-1.5">
          <Skeleton className="h-3 w-1/3" />
          <Skeleton className="h-2 w-full" />
        </div>
      ))}
      <span className="sr-only">{label}</span>
    </div>
  );
}
