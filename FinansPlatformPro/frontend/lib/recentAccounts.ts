// "Kim giriş yapıyor?" ekranı için bu cihazda giriş yapılmış hesaplar. Yalnızca {id, kullanıcı adı, görünen ad,
// avatar kimliği} saklanır; şifre, oturum belirteci veya bakiye gibi alanlar hiçbir koşulda yazılmaz.

export const RECENT_ACCOUNTS_KEY = "fc.recentAccounts";
export const MAX_RECENT_ACCOUNTS = 6;

export interface RecentAccount {
  id: number;
  username: string;
  display_name: string;
  avatar_id: string | null;
}

const USERNAME_RE = /^[a-zA-Z0-9_-]{3,24}$/;
const UNSAFE_TEXT = /[<>"'`\\\u0000-\u001f\u007f]/;
const AVATAR_ID_RE = /^(img|db):[^\u0000-\u001f\u007f]{1,120}$/;

/** Girdiden yalnızca izin verilen dört alanı alır; geçersizse null. Fazladan gelen alanlar (ör. token) düşer. */
export function sanitizeRecentAccount(value: unknown): RecentAccount | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  const id = v.id;
  const username = typeof v.username === "string" ? v.username : "";
  if (typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0 || !USERNAME_RE.test(username)) return null;
  const rawName = typeof v.display_name === "string" ? v.display_name.trim().slice(0, 100) : "";
  const display_name = rawName && !UNSAFE_TEXT.test(rawName) ? rawName : username;
  const avatar_id = typeof v.avatar_id === "string" && AVATAR_ID_RE.test(v.avatar_id) ? v.avatar_id : null;
  return { id, username, display_name, avatar_id };
}

export function parseRecentAccounts(raw: string | null | undefined): RecentAccount[] {
  let parsed: unknown = [];
  try {
    parsed = raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
  if (!Array.isArray(parsed)) return [];
  const seen = new Set<number>();
  const out: RecentAccount[] = [];
  for (const item of parsed) {
    const acc = sanitizeRecentAccount(item);
    if (!acc || seen.has(acc.id)) continue;
    seen.add(acc.id);
    out.push(acc);
    if (out.length >= MAX_RECENT_ACCOUNTS) break;
  }
  return out;
}

/** Hesabı listenin başına alır (aynı kimlik tekrar edilmez), en fazla 6 hesap tutulur. */
export function upsertRecentAccount(list: RecentAccount[], account: unknown): RecentAccount[] {
  const acc = sanitizeRecentAccount(account);
  if (!acc) return list;
  return [acc, ...list.filter((a) => a.id !== acc.id)].slice(0, MAX_RECENT_ACCOUNTS);
}

export function removeRecentAccount(list: RecentAccount[], id: number): RecentAccount[] {
  return list.filter((a) => a.id !== id);
}

type KeyValueStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function readRecentAccounts(storage: KeyValueStorage | null | undefined): RecentAccount[] {
  try {
    return parseRecentAccounts(storage?.getItem(RECENT_ACCOUNTS_KEY));
  } catch {
    return [];
  }
}

/** Yalnızca temizlenmiş alanlar yazılır; liste boşsa anahtar silinir. */
export function writeRecentAccounts(storage: KeyValueStorage | null | undefined, list: RecentAccount[]): void {
  try {
    const clean = parseRecentAccounts(JSON.stringify(list));
    if (clean.length) storage?.setItem(RECENT_ACCOUNTS_KEY, JSON.stringify(clean));
    else storage?.removeItem(RECENT_ACCOUNTS_KEY);
  } catch {}
}
