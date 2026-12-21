"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage } from "./api";
import { readCache, writeCache } from "./cache";
import { readPalette, type ChartPalette } from "./theme";

/**
 * Etkin temanın grafik paleti (CSS --t-* değişkenlerinden). <html data-theme> değişince yeniden okunur;
 * grafikler bu değeri bağımlılık olarak kullanıp yeniden boyanır. İlk boyamadan önce null döner.
 */
export function useThemePalette(): ChartPalette | null {
  const [palette, setPalette] = useState<ChartPalette | null>(null);
  useEffect(() => {
    const root = document.documentElement;
    let current: string | null = null;
    const read = () => {
      const theme = root.getAttribute("data-theme");
      if (theme === current) return;
      current = theme;
      const style = getComputedStyle(root);
      setPalette(readPalette((name) => style.getPropertyValue(name)));
    };
    read();
    const observer = new MutationObserver(read);
    observer.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);
  return palette;
}

/**
 * `value` değişince (ilk değer hariç) `reload` çağrılır. Yolu sorgu parametresiyle değiştirmek yerine kullanılır:
 * aynı URL tarayıcının ön kontrol (OPTIONS) önbelleğinden ve `sessionStorage` kaydından yararlanır.
 */
export function useReloadOnChange(value: unknown, reload: () => void): void {
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    reload();
  }, [value, reload]);
}

export interface FetchState<T> {
  data: T | null;
  error: string | null;
  /** Gösterilecek hiç veri yokken ilk yükleme sürüyor. */
  loading: boolean;
  /** Önbellekteki veri gösterilirken arka planda güncel veri çekiliyor. */
  refreshing: boolean;
  /** Gösterilen veri bu oturumun önbelleğinden geliyor; güncel yanıt henüz alınmadı. */
  fromCache: boolean;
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
  const [fromCache, setFromCache] = useState(() => data !== null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(Boolean(path));
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  // Yol değişince (ör. sembol değişimi) önbellekteki veri beklemeden gösterilir.
  useEffect(() => {
    if (!path) {
      setData(null);
      setFromCache(false);
      return;
    }
    if (useCache) {
      const cached = readCache<T>(path);
      setData(cached ? cached.value : null);
      setFromCache(cached !== null);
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
        setFromCache(false);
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

  return { data, error, loading: pending && data === null, refreshing: pending && data !== null, fromCache: fromCache && data !== null, reload };
}
