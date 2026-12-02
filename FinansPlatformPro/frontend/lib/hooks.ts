"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "./api";
import { readCache, writeCache } from "./cache";

export interface FetchState<T> {
  data: T | null;
  error: string | null;
  /** Gösterilecek hiç veri yokken ilk yükleme sürüyor. */
  loading: boolean;
  /** Önbellekteki veri gösterilirken arka planda güncel veri çekiliyor. */
  refreshing: boolean;
  reload: () => void;
}

/**
 * Stale-while-revalidate veri kancası: yolun son başarılı yanıtı `sessionStorage`'da varsa anında gösterilir,
 * güncel veri arka planda sessizce çekilip yerine konur. Hata olursa eldeki veri korunur.
 * `null` yol isteği devre dışı bırakır.
 */
export function useFetch<T>(path: string | null, refreshMs?: number, options: { cache?: boolean } = {}): FetchState<T> {
  const useCache = options.cache !== false;
  const [data, setData] = useState<T | null>(() => (path && useCache ? (readCache<T>(path)?.value ?? null) : null));
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(Boolean(path));
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  // Yol değişince (ör. sembol değişimi) önbellekteki veri beklemeden gösterilir.
  useEffect(() => {
    if (!path) {
      setData(null);
      return;
    }
    if (useCache) {
      const cached = readCache<T>(path);
      setData(cached ? cached.value : null);
    }
  }, [path, useCache]);

  useEffect(() => {
    if (!path) {
      setPending(false);
      return;
    }
    const ctrl = new AbortController();
    setPending(true);
    setError(null);
    api<T>(path, { signal: ctrl.signal })
      .then((d) => {
        setData(d);
        if (useCache) writeCache(path, d);
      })
      .catch((err) => {
        if ((err as Error).name === "AbortError") return;
        setError(errorMessage(err)); // eldeki (önbellek) veri korunur
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setPending(false);
      });
    return () => ctrl.abort();
  }, [path, tick, useCache]);

  useEffect(() => {
    if (!path || !refreshMs) return;
    const t = setInterval(reload, refreshMs);
    return () => clearInterval(t);
  }, [path, refreshMs, reload]);

  return { data, error, loading: pending && data === null, refreshing: pending && data !== null, reload };
}
