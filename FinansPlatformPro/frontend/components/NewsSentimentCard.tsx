"use client";

import { ExternalLink, Newspaper, RefreshCw } from "lucide-react";
import { Card, Disclaimer, Empty, ErrorNote, Skeleton } from "./ui";
import type { NewsArticle, Sentiment, SentimentLabel } from "@/lib/api";
import { useFetch } from "@/lib/hooks";
import { num, relativeTime } from "@/lib/format";
import { CachedDataTag } from "@/components/CachedDataTag";

const TONE: Record<SentimentLabel, { text: string; bg: string; bar: string }> = {
  Olumlu: { text: "text-emerald-400", bg: "bg-emerald/15 text-emerald-400 ring-emerald/40", bar: "var(--t-up)" },
  Nötr: { text: "text-slate-300", bg: "bg-slate-500/15 text-slate-300 ring-slate-500/40", bar: "var(--t-muted)" },
  Olumsuz: { text: "text-red-400", bg: "bg-coral/15 text-red-400 ring-coral/40", bar: "var(--t-down)" },
};

function signed(score: number) {
  return `${score > 0 ? "+" : ""}${num(score, 1)}`;
}

/** -100 … +100 yarım daire gösterge. */
function Gauge({ score, label }: { score: number; label: SentimentLabel }) {
  const angle = ((score + 100) / 200) * 180 - 90;
  return (
    <div className="relative mx-auto w-[200px]">
      <svg viewBox="0 0 200 112" className="w-full" role="img" aria-label={`Duygu skoru ${signed(score)}, ${label}`}>
        <defs>
          <linearGradient id="duygu-skala" x1="0" x2="1">
            <stop offset="0%" style={{ stopColor: "var(--t-down)" }} />
            <stop offset="50%" style={{ stopColor: "var(--t-muted)" }} />
            <stop offset="100%" style={{ stopColor: "var(--t-up)" }} />
          </linearGradient>
        </defs>
        <path d="M 16 100 A 84 84 0 0 1 184 100" fill="none" stroke="url(#duygu-skala)" strokeWidth="14" strokeLinecap="round" opacity="0.9" />
        <g transform={`rotate(${angle} 100 100)`}>
          <line x1="100" y1="100" x2="100" y2="30" className="stroke-fg" strokeWidth="3" strokeLinecap="round" />
        </g>
        <circle cx="100" cy="100" r="6" className="fill-fg" />
      </svg>
      <div className="-mt-1 text-center">
        <p className={`font-mono text-3xl font-bold tabular-nums ${TONE[label].text}`}>{signed(score)}</p>
        <span className={`mt-1 inline-flex rounded-md px-2 py-0.5 text-xs font-bold ring-1 ${TONE[label].bg}`}>{label}</span>
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-slate-500">
        <span>-100</span>
        <span>+100</span>
      </div>
    </div>
  );
}

function ArticleRow({ a }: { a: NewsArticle }) {
  const body = (
    <>
      <p className="line-clamp-2 text-sm leading-snug text-slate-200 group-hover:text-white">{a.title}</p>
      <p className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-500">
        {a.publisher && <span className="max-w-[160px] truncate">{a.publisher}</span>}
        {a.published_at && <span>{relativeTime(a.published_at)}</span>}
        <span className="uppercase">{a.language === "tr" ? "TR" : "EN"}</span>
        {a.url && <ExternalLink className="size-3" />}
      </p>
    </>
  );
  return (
    <li className="flex items-start gap-3 border-b border-line/60 py-2.5 last:border-0">
      <span
        className={`mt-0.5 w-14 shrink-0 rounded-md py-0.5 text-center font-mono text-xs font-semibold ring-1 ${TONE[a.label].bg}`}
        title={`${a.label} (${signed(a.score)})`}
      >
        {signed(a.score)}
      </span>
      {a.url ? (
        <a href={a.url} target="_blank" rel="noopener noreferrer" className="group min-w-0 flex-1">
          {body}
        </a>
      ) : (
        <div className="min-w-0 flex-1">{body}</div>
      )}
    </li>
  );
}

export function NewsSentimentCard({ symbol }: { symbol: string }) {
  const { data, error, loading, refreshing, fromCache, reload } = useFetch<Sentiment>(`/api/v1/ai/sentiment/${encodeURIComponent(symbol)}`, 5 * 60_000);

  return (
    <Card
      title="Canlı Haber & Duygu Analizi"
      badge={<CachedDataTag state={{ fromCache, error }} />}
      icon={<Newspaper className="size-4 text-electric" />}
      action={
        <div className="flex items-center gap-3 text-xs text-slate-500">
          {data?.updated_at && <span>Güncelleme: {relativeTime(data.updated_at)}</span>}
          <button className="btn-ghost px-2 py-1 text-xs" onClick={reload} disabled={loading || refreshing}>
            <RefreshCw className={`size-3.5 ${loading || refreshing ? "animate-spin" : ""}`} /> Yenile
          </button>
        </div>
      }
    >
      {loading && !data ? (
        <div className="grid gap-5 lg:grid-cols-[240px_minmax(0,1fr)]" role="status" aria-label="Haberler taranıyor ve duygu skoru hesaplanıyor…">
          <div className="space-y-3">
            <Skeleton className="mx-auto h-[120px] w-[200px] rounded-t-full" />
            <Skeleton className="h-2 w-full" />
            <Skeleton className="h-3 w-5/6" />
            <Skeleton className="h-3 w-2/3" />
          </div>
          <div className="space-y-3">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="flex gap-3">
                <Skeleton className="h-5 w-14 shrink-0" />
                <div className="flex-1 space-y-1.5">
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-2 w-1/3" />
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : error && !data ? (
        <ErrorNote text={error} onRetry={reload} />
      ) : data ? (
        <div className="grid gap-5 lg:grid-cols-[240px_minmax(0,1fr)]">
          <div>
            <Gauge score={data.score} label={data.label} />
            {data.article_count > 0 && (
              <div className="mt-4">
                <div className="flex h-2 overflow-hidden rounded-full bg-line">
                  {(["Olumlu", "Nötr", "Olumsuz"] as const).map((l) => {
                    const count = l === "Olumlu" ? data.positive_count : l === "Nötr" ? data.neutral_count : data.negative_count;
                    return <div key={l} style={{ width: `${(count / data.article_count) * 100}%`, background: TONE[l].bar }} title={`${l}: ${count}`} />;
                  })}
                </div>
                <div className="mt-1.5 flex justify-between text-[11px]">
                  <span className="text-emerald-400">{data.positive_count} olumlu</span>
                  <span className="text-slate-400">{data.neutral_count} nötr</span>
                  <span className="text-red-400">{data.negative_count} olumsuz</span>
                </div>
              </div>
            )}
            <ul className="mt-4 space-y-1.5 text-xs leading-relaxed text-slate-300">
              {data.summary_points.map((p) => (
                <li key={p} className="flex gap-2">
                  <span className="mt-1.5 size-1 shrink-0 rounded-full bg-electric" />
                  <span className="min-w-0 break-words">{p}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="min-w-0">
            {data.articles.length === 0 ? (
              <Empty text="Bu varlık için güncel haber bulunamadı." icon={<Newspaper className="size-5" />} />
            ) : (
              <ul className="max-h-[420px] overflow-y-auto pr-1">
                {data.articles.map((a) => (
                  <ArticleRow key={`${a.title}-${a.published_at}`} a={a} />
                ))}
              </ul>
            )}
            <p className="mt-2 text-[11px] text-slate-500">
              {data.summary} Skor, haberlerin yayın tarihine göre ağırlıklandırılmış ortalamasıdır ve XAI karar kırılımında “Haber Duygusu” etkeni olarak kullanılır.
            </p>
          </div>
        </div>
      ) : null}
      {data && <Disclaimer text={data.disclaimer} />}
    </Card>
  );
}
