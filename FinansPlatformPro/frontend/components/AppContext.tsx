"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, Info, XCircle, X } from "lucide-react";
import {
  api, errorMessage, FALLBACK_APP_NAME, setAuthToken, setUnauthorizedHandler, type AppConfig, type Portfolio, type User,
} from "@/lib/api";
import { clearCache, readCache, writeCache } from "@/lib/cache";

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
  user: User | null;
  portfolio: Portfolio | null;
  portfolioVersion: number;
  login: (user: User, token?: string | null) => void;
  logout: () => void;
  refreshPortfolio: () => Promise<void>;
  selected: SelectedAsset;
  selectAsset: (asset: SelectedAsset) => void;
  notify: (text: string, kind?: ToastKind) => void;
}

const Ctx = createContext<AppState | null>(null);
const USER_KEY = "fc.user_id";
const TOKEN_KEY = "fc.token";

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
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [portfolioVersion, setPortfolioVersion] = useState(0);
  const [selected, setSelected] = useState<SelectedAsset>({ symbol: "THYAO.IS", name: "Türk Hava Yolları" });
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
    api<Portfolio>(`/api/v1/users/${stored}/portfolio`)
      .then((p) => {
        setUser(p.user);
        userRef.current = p.user;
        setPortfolio(p);
        writeCache("portfolio", p);
      })
      .catch(() => {
        setAuthToken(null);
        setUser(null);
        userRef.current = null;
        setPortfolio(null);
        clearCache();
        try {
          localStorage.removeItem(USER_KEY);
          localStorage.removeItem(TOKEN_KEY);
        } catch {}
      })
      .finally(() => setAuthReady(true));
  }, []);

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
      appName, config, backendOnline, authReady, user, portfolio, portfolioVersion, login, logout, refreshPortfolio,
      selected, selectAsset: setSelected, notify,
    }),
    [appName, config, backendOnline, authReady, user, portfolio, portfolioVersion, login, logout, refreshPortfolio, selected, notify],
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
