/**
 * Oturum boyunca (sekme kapanana kadar) son başarılı API yanıtlarını `sessionStorage`'da tutar.
 * Sayfa yenilendiğinde veya sembol değiştirildiğinde önce bu veri anında gösterilir, güncel veri arkadan gelir.
 */
const PREFIX = "fc.c:";
const MAX_ENTRY_CHARS = 1_500_000; // tek kayıt için üst sınır (~1,5 MB)

interface Entry<T> {
  t: number;
  v: T;
}

export function readCache<T>(key: string, maxAgeMs = 24 * 3600_000): { value: T; ageMs: number } | null {
  try {
    const raw = sessionStorage.getItem(PREFIX + key);
    if (!raw) return null;
    const entry = JSON.parse(raw) as Entry<T>;
    const ageMs = Date.now() - entry.t;
    return ageMs <= maxAgeMs ? { value: entry.v, ageMs } : null;
  } catch {
    return null;
  }
}

export function writeCache<T>(key: string, value: T): void {
  try {
    const raw = JSON.stringify({ t: Date.now(), v: value } satisfies Entry<T>);
    if (raw.length > MAX_ENTRY_CHARS) return;
    try {
      sessionStorage.setItem(PREFIX + key, raw);
    } catch {
      evictOldest(Math.ceil(cachedKeys().length / 2)); // kota dolduysa en eski yarıyı sil, bir kez daha dene
      sessionStorage.setItem(PREFIX + key, raw);
    }
  } catch {
    /* önbellek isteğe bağlıdır */
  }
}

function cachedKeys(): string[] {
  const keys: string[] = [];
  for (let i = 0; i < sessionStorage.length; i++) {
    const k = sessionStorage.key(i);
    if (k?.startsWith(PREFIX)) keys.push(k);
  }
  return keys;
}

function evictOldest(count: number): void {
  const aged = cachedKeys()
    .map((k) => {
      try {
        return { k, t: (JSON.parse(sessionStorage.getItem(k) ?? "{}") as Entry<unknown>).t ?? 0 };
      } catch {
        return { k, t: 0 };
      }
    })
    .sort((a, b) => a.t - b.t);
  aged.slice(0, count).forEach(({ k }) => sessionStorage.removeItem(k));
}

/** Oturum kapatıldığında kullanıcıya ait önbellek temizlenir (paylaşılan bilgisayarlar için). */
export function clearCache(): void {
  try {
    cachedKeys().forEach((k) => sessionStorage.removeItem(k));
  } catch {
    /* yok say */
  }
}
