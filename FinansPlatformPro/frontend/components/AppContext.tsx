"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, Info, XCircle, X } from "lucide-react";
import {
  api, ApiError, errorMessage, FALLBACK_APP_NAME, setAuthToken, setConnectivityHandler, setUnauthorizedHandler, type AppConfig, type Portfolio, type User,
} from "@/lib/api";
import { clearCache, readCache, writeCache } from "@/lib/cache";
import { primeMemberAvatar } from "@/lib/memberAvatars";
import type { DisplayCurrency } from "@/lib/currency";
import { readRecentAccounts, upsertRecentAccount, writeRecentAccounts } from "@/lib/recentAccounts";
import {
  applyPrefsToRoot, applyThemeColor, DEFAULT_PREFS, parsePrefs, prefsKey, TOKEN_KEY, USER_KEY, type Density, type Prefs, type ThemeId,
} from "@/lib/theme";

type ToastKind = "success" | "error" | "info";
interface Toast {
  id: number;
  kind: ToastKind;
  text: string;
}

interface SelectedAsset {
  symbol: string;
  name: string;
}


interface AppState {
  appName: string;
  config: AppConfig | null;
  backendOnline: boolean;
  /** Kayıtlı oturum kontrolü tamamlandı mı? (Üyelik duvarının yanlışlıkla bir an görünmesini önler.) */
  authReady: boolean;
  /** Oturum doğrulanamadıysa (ör. sunucu uyanıyor) bekleme ekranında gösterilecek bilgi; aksi hâlde null. */
  authNotice: string | null;
  /** Doğrulamayı beklemeden giriş ekranına geçer; kayıtlı oturum silinmez. */
  skipAuthWait: () => void;
  user: User | null;
  portfolio: Portfolio | null;
  portfolioVersion: number;
  login: (user: User, token?: string | null) => void;
  logout: () => void;
  refreshPortfolio: () => Promise<void>;
  selected: SelectedAsset;
  selectAsset: (asset: SelectedAsset) => void;
  notify: (text: string, kind?: ToastKind) => void;
  /** Hamburger menüsündeki görünüm para birimi tercihi (cüzdan özetinde hangi tutarın öncelikli gösterileceği). */
  displayCurrency: DisplayCurrency;
  setDisplayCurrency: (c: DisplayCurrency) => void;
  /** Renk teması (Altın / Neon); giriş ekranında her zaman varsayılan tema kullanılır. */
  theme: ThemeId;
  setTheme: (t: ThemeId) => void;
  /** Görünüm yoğunluğu. Tema, yoğunluk ve para birimi profile özel `fc.prefs.<userId>` anahtarında saklanır. */
  density: Density;
  setDensity: (d: Density) => void;
  /** Profil avatarı: galeri (`img:<kategori>:<slug>`) ya da çizim (`db:<stil>:<tohum>`) kimliği; kullanıcıya özel saklanır. */
  avatarId: string | null;
  setAvatar: (id: string | null) => void;
  /** Profil biyografisi; kullanıcıya özel saklanır. */
  bio: string;
  setBio: (text: string) => void;
  /** Favori izleme listesi (Watchlist); kullanıcıya özel saklanır. */
  watchlist: string[];
  toggleWatchlist: (symbol: string) => void;
  isWatchlisted: (symbol: string) => boolean;
}

const Ctx = createContext<AppState | null>(null);
const LEGACY_CURRENCY_KEY = "fc.currency";
const LEGACY_DENSITY_KEY = "fc.density";
const AVATAR_PREFIX = "fc.avatar.";
const BIO_PREFIX = "fc.bio.";
const WATCHLIST_PREFIX = "fc.watchlist.";
const SESSION_CHECK_TIMEOUT_MS = 8_000;
const OFFLINE_HEALTH_CHECK_MS = 10_000;
const SERVER_WAKING_NOTICE = "Sunucu uyanıyor olabilir, birkaç saniye bekleyin…";

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp yalnızca AppProvider içinde kullanılabilir.");
  return ctx;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [backendOnline, setBackendOnline] = useState(true);
  const [user, setUser] = useState<User | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const skipAuthWait = useCallback(() => setAuthReady(true), []);
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [portfolioVersion, setPortfolioVersion] = useState(0);
  const [selected, setSelected] = useState<SelectedAsset>({ symbol: "THYAO.IS", name: "Türk Hava Yolları" });
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [avatarId, setAvatarIdState] = useState<string | null>(null);
  const [bio, setBioState] = useState("");
  const [watchlist, setWatchlist] = useState<string[]>([]);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastId = useRef(0);
  const userRef = useRef<User | null>(null);
  userRef.current = user;

  const appName = config?.app_name ?? FALLBACK_APP_NAME;

  useEffect(() => {
    api<AppConfig>("/api/v1/config")
      .then((c) => {
        setConfig(c);
        setBackendOnline(true);
      })
      .catch(() => setBackendOnline(false));
  }, []);

  useEffect(() => {
    document.title = `${appName} — Yapay Zekâ Destekli Finans Terminali`;
  }, [appName]);

  const updatePrefs = useCallback((patch: Partial<Prefs>) => {
    setPrefs((old) => {
      const next = { ...old, ...patch };
      applyPrefsToRoot(document.documentElement, next);
      const current = userRef.current;
      if (current) {
        try {
          localStorage.setItem(prefsKey(current.id), JSON.stringify(next));
        } catch {}
      }
      return next;
    });
  }, []);
  const setDisplayCurrency = useCallback((currency: DisplayCurrency) => updatePrefs({ currency }), [updatePrefs]);
  const setTheme = useCallback((theme: ThemeId) => updatePrefs({ theme }), [updatePrefs]);
  const setDensity = useCallback((density: Density) => updatePrefs({ density }), [updatePrefs]);

  const setAvatar = useCallback((id: string | null) => {
    setAvatarIdState(id);
    const current = userRef.current;
    if (!current) return;
    try {
      if (id) localStorage.setItem(AVATAR_PREFIX + current.id, id);
      else localStorage.removeItem(AVATAR_PREFIX + current.id);
    } catch {}
  }, []);

  const setBio = useCallback((text: string) => {
    setBioState(text);
    const current = userRef.current;
    if (!current) return;
    try {
      if (text) localStorage.setItem(BIO_PREFIX + current.id, text);
      else localStorage.removeItem(BIO_PREFIX + current.id);
    } catch {}
  }, []);

  const toggleWatchlist = useCallback((symbol: string) => {
    setWatchlist((old) => {
      const next = old.includes(symbol) ? old.filter((s) => s !== symbol) : [...old, symbol];
      const current = userRef.current;
      if (current) {
        try {
          localStorage.setItem(WATCHLIST_PREFIX + current.id, JSON.stringify(next));
        } catch {}
      }
      return next;
    });
  }, []);

  const isWatchlisted = useCallback((symbol: string) => watchlist.includes(symbol), [watchlist]);

  // Tercihler profile özeldir: oturum açılınca o profilinkiler (yoksa eski cihaz ayarları) yüklenir;
  // giriş ekranında varsayılanlar (Altın) uygulanır. Kayıtlı oturum doğrulanırken ilk boyama betiğinin seçimi korunur.
  useEffect(() => {
    if (!user) {
      if (!authReady) return;
      setPrefs(DEFAULT_PREFS);
      applyPrefsToRoot(document.documentElement, DEFAULT_PREFS);
      return;
    }
    let next = DEFAULT_PREFS;
    try {
      const raw = localStorage.getItem(prefsKey(user.id));
      next = raw
        ? parsePrefs(raw)
        : parsePrefs(JSON.stringify({ currency: localStorage.getItem(LEGACY_CURRENCY_KEY), density: localStorage.getItem(LEGACY_DENSITY_KEY) }));
    } catch {}
    setPrefs(next);
    applyPrefsToRoot(document.documentElement, next);
  }, [user?.id, authReady]); // eslint-disable-line react-hooks/exhaustive-deps

  // Giriş yapan kullanıcı değiştiğinde o kullanıcıya özel kayıtlı avatar/biyografi/izleme listesi yüklenir.
  useEffect(() => {
    if (!user) {
      setAvatarIdState(null);
      setBioState("");
      setWatchlist([]);
      return;
    }
    try {
      setAvatarIdState(localStorage.getItem(AVATAR_PREFIX + user.id));
      setBioState(localStorage.getItem(BIO_PREFIX + user.id) ?? "");
      const rawList = localStorage.getItem(WATCHLIST_PREFIX + user.id);
      setWatchlist(rawList ? (JSON.parse(rawList) as string[]) : []);
    } catch {
      setAvatarIdState(null);
      setBioState("");
      setWatchlist([]);
    }
  }, [user?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const notify = useCallback((text: string, kind: ToastKind = "info") => {
    const id = ++toastId.current;
    setToasts((t) => [...t.slice(-3), { id, kind, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5500);
  }, []);

  const refreshPortfolio = useCallback(async () => {
    const current = userRef.current;
    if (!current) return;
    try {
      const p = await api<Portfolio>(`/api/v1/users/${current.id}/portfolio`);
      writeCache("portfolio", p);
      setPortfolio(p);
      setUser(p.user);
      setPortfolioVersion((v) => v + 1);
    } catch (err) {
      notify(errorMessage(err), "error");
    }
  }, [notify]);

  const login = useCallback((u: User, token?: string | null) => {
    if (u.avatar_image !== undefined) primeMemberAvatar(u.id, u.avatar_image); // kendi profil yanıtı görseli taşır
    setUser(u);
    userRef.current = u;
    if (token !== undefined) setAuthToken(token);
    try {
      localStorage.setItem(USER_KEY, String(u.id));
      if (token) localStorage.setItem(TOKEN_KEY, token);
    } catch {}
    void refreshPortfolio();
  }, [refreshPortfolio]);

  const logout = useCallback(() => {
    setUser(null);
    setPortfolio(null);
    setAuthToken(null);
    clearCache(); // önbelleğe alınmış kullanıcı verisi oturumla birlikte silinir
    try {
      localStorage.removeItem(USER_KEY);
      localStorage.removeItem(TOKEN_KEY);
    } catch {}
  }, []);

  useEffect(() => {
    let stored: string | null = null;
    let token: string | null = null;
    try {
      stored = localStorage.getItem(USER_KEY);
      token = localStorage.getItem(TOKEN_KEY);
    } catch {}
    if (!stored || !token) {
      setAuthReady(true);
      return;
    }
    setAuthToken(token);
    // Önceki oturumdan kalan portföy anında gösterilir; doğrulama ve güncel veri arkadan gelir.
    const cached = readCache<Portfolio>("portfolio");
    if (cached && String(cached.value.user.id) === stored) {
      setUser(cached.value.user);
      userRef.current = cached.value.user;
      setPortfolio(cached.value);
      setAuthReady(true);
    }

    // Doğrulama en fazla SESSION_CHECK_TIMEOUT_MS bekler. Ağ hatası, zaman aşımı ve 5xx kayıtlı oturumu silmez:
    // sunucu (ör. uykudan uyanan Render) hazır olana kadar artan aralıklarla yeniden denenir.
    // Oturum yalnızca sunucu belirteci açıkça reddederse (401/403) silinir.
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;

    const verify = async () => {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), SESSION_CHECK_TIMEOUT_MS);
      try {
        const p = await api<Portfolio>(`/api/v1/users/${stored}/portfolio`, { signal: controller.signal });
        if (cancelled) return;
        setUser(p.user);
        userRef.current = p.user;
        setPortfolio(p);
        writeCache("portfolio", p);
        setBackendOnline(true);
        setAuthNotice(null);
        setAuthReady(true);
      } catch (err) {
        if (cancelled) return;
        const status = err instanceof ApiError ? err.status : 0; // AbortError (zaman aşımı) → 0
        if (status === 401 || status === 403) {
          setAuthToken(null);
          setUser(null);
          userRef.current = null;
          setPortfolio(null);
          clearCache();
          try {
            localStorage.removeItem(USER_KEY);
            localStorage.removeItem(TOKEN_KEY);
          } catch {}
          setAuthNotice(null);
          setAuthReady(true);
          return;
        }
        if (status === 0 || status >= 500) {
          setBackendOnline(false);
          setAuthNotice(SERVER_WAKING_NOTICE);
          attempt += 1;
          retryTimer = setTimeout(verify, Math.min(3_000 * attempt, 15_000));
          return;
        }
        // Diğer 4xx: oturum korunur, yeniden denenmez; kullanıcı giriş ekranından devam edebilir.
        setAuthNotice(null);
        setAuthReady(true);
      } finally {
        clearTimeout(timeout);
      }
    };
    void verify();
    return () => {
      cancelled = true;
      clearTimeout(retryTimer);
    };
  }, []);

  // Tarayıcı çubuğu rengi (viewport themeColor) etkin temayı izler.
  useEffect(() => {
    applyThemeColor(document, prefs.theme);
  }, [prefs.theme]);

  // "Kim giriş yapıyor?" listesi: yalnızca kimlik, kullanıcı adı, görünen ad ve avatar kimliği yazılır (şifre/belirteç asla).
  // Avatar kimliği doğrudan bu hesabın kaydından okunur; hesap geçişi sırasında önceki hesabın avatarı karışmaz.
  useEffect(() => {
    if (!user) return;
    try {
      const avatar_id = localStorage.getItem(AVATAR_PREFIX + user.id);
      const entry = { id: user.id, username: user.username, display_name: user.display_name, avatar_id };
      writeRecentAccounts(localStorage, upsertRecentAccount(readRecentAccounts(localStorage), entry));
    } catch {}
  }, [user?.id, user?.username, user?.display_name, avatarId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Her API yanıtı bağlantı durumunu günceller; sunucuya ulaşılamıyorken 10 sn'de bir sağlık kontrolü yapılır.
  useEffect(() => {
    setConnectivityHandler(setBackendOnline);
    return () => setConnectivityHandler(null);
  }, []);

  useEffect(() => {
    if (backendOnline) return;
    const t = setInterval(() => {
      api("/api/v1/health").catch(() => undefined);
    }, OFFLINE_HEALTH_CHECK_MS);
    return () => clearInterval(t);
  }, [backendOnline]);

  // Üyelik duvarı 401 döndürürse (belirtecin süresi dolmuş) oturum kapatılır ve giriş ekranına dönülür.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (!userRef.current) return;
      logout();
      notify("Oturumunuzun süresi doldu. Lütfen yeniden giriş yapın.", "info");
    });
    return () => setUnauthorizedHandler(null);
  }, [logout, notify]);

  useEffect(() => {
    if (!user) return;
    const t = setInterval(() => void refreshPortfolio(), 60_000);
    return () => clearInterval(t);
  }, [user?.id, refreshPortfolio]); // eslint-disable-line react-hooks/exhaustive-deps

  const value = useMemo<AppState>(
    () => ({
      appName, config, backendOnline, authReady, authNotice, skipAuthWait, user, portfolio, portfolioVersion, login, logout, refreshPortfolio,
      selected, selectAsset: setSelected, notify, displayCurrency: prefs.currency, setDisplayCurrency,
      theme: prefs.theme, setTheme, density: prefs.density, setDensity, avatarId, setAvatar,
      bio, setBio, watchlist, toggleWatchlist, isWatchlisted,
    }),
    [
      appName, config, backendOnline, authReady, authNotice, skipAuthWait, user, portfolio, portfolioVersion, login, logout, refreshPortfolio,
      selected, notify, prefs, setDisplayCurrency, setTheme, setDensity, avatarId, setAvatar,
      bio, setBio, watchlist, toggleWatchlist, isWatchlisted,
    ],
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`card pointer-events-auto flex items-start gap-3 px-4 py-3 text-sm ${
              t.kind === "success" ? "border-emerald/50" : t.kind === "error" ? "border-coral/50" : "border-electric/50"
            }`}
          >
            {t.kind === "success" ? (
              <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald" />
            ) : t.kind === "error" ? (
              <XCircle className="mt-0.5 size-4 shrink-0 text-coral" />
            ) : (
              <Info className="mt-0.5 size-4 shrink-0 text-electric" />
            )}
            <p className="flex-1 leading-snug text-slate-200">{t.text}</p>
            <button aria-label="Bildirimi kapat" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>
              <X className="size-4 text-slate-500 hover:text-slate-200" />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
