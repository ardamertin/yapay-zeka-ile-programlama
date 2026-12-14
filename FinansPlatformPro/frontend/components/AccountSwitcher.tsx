"use client";

import { useState } from "react";
import { ArrowLeft, LogIn, Plus, Trash2 } from "lucide-react";
import { useApp } from "./AppContext";
import { PasswordInput } from "./AccountCard";
import { Recaptcha, RECAPTCHA_SITE_KEY } from "./Recaptcha";
import { UserAvatar } from "./UserAvatar";
import { api, errorMessage, type AuthResponse } from "@/lib/api";
import { readRecentAccounts, removeRecentAccount, writeRecentAccounts, type RecentAccount } from "@/lib/recentAccounts";

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** Bu cihazda daha önce giriş yapılmış hesaplar (yalnızca kimlik, kullanıcı adı, görünen ad ve avatar kimliği). */
export function useRecentAccounts(): [RecentAccount[], (id: number) => void] {
  const [list, setList] = useState<RecentAccount[]>(() => (typeof window === "undefined" ? [] : readRecentAccounts(storage())));
  const forget = (id: number) => {
    const next = removeRecentAccount(list, id);
    writeRecentAccounts(storage(), next);
    setList(next);
  };
  return [list, forget];
}

/**
 * "Kim giriş yapıyor?": karta tıklanınca o hesabın şifresi (reCAPTCHA açıksa doğrulaması da) sorulur.
 * "Hesap ekle" normal giriş/kayıt ekranına götürür.
 */
export function WhoIsLoggingIn({ accounts, onForget, onAddAccount }: {
  accounts: RecentAccount[];
  onForget: (id: number) => void;
  onAddAccount: () => void;
}) {
  const { appName } = useApp();
  const [chosen, setChosen] = useState<RecentAccount | null>(null);
  const [editing, setEditing] = useState(false);

  if (chosen) return <QuickLogin account={chosen} onBack={() => setChosen(null)} />;

  return (
    <div className="flex min-h-screen flex-col items-center justify-center px-4 py-12">
      <p className="mb-2 text-sm font-semibold text-slate-400">{appName}</p>
      <h1 className="text-3xl font-bold tracking-tight text-white sm:text-4xl">Kim giriş yapıyor?</h1>
      <ul className="mt-10 flex max-w-4xl flex-wrap justify-center gap-6 sm:gap-8">
        {accounts.map((a) => (
          <li key={a.id} className="relative">
            <button
              type="button"
              onClick={() => !editing && setChosen(a)}
              disabled={editing}
              className="group flex w-32 flex-col items-center gap-3 outline-none"
              aria-label={`${a.display_name} (@${a.username}) olarak giriş yap`}
            >
              <span className="block rounded-full ring-1 ring-line transition group-hover:scale-105 group-hover:ring-4 group-hover:ring-electric group-focus-visible:ring-4 group-focus-visible:ring-electric">
                <UserAvatar userId={a.id} hasImage={false} displayName={a.display_name} username={a.username} avatarId={a.avatar_id}
                  className="size-28 rounded-full" textClass="text-3xl" />
              </span>
              <span className="w-full truncate text-center text-sm font-semibold text-slate-200 group-hover:text-white">{a.display_name}</span>
              <span className="-mt-2 w-full truncate text-center text-xs text-slate-500">@{a.username}</span>
            </button>
            {editing && (
              <button
                type="button"
                onClick={() => onForget(a.id)}
                className="absolute right-1 top-1 grid size-9 place-items-center rounded-full bg-rose-500 text-white shadow-pop hover:bg-rose-400"
                aria-label={`${a.display_name} hesabını bu cihazdaki listeden kaldır`}
              >
                <Trash2 className="size-4" />
              </button>
            )}
          </li>
        ))}
        <li>
          <button type="button" onClick={onAddAccount} className="group flex w-32 flex-col items-center gap-3 outline-none">
            <span className="grid size-28 place-items-center rounded-full border-2 border-dashed border-line text-slate-500 transition group-hover:border-electric group-hover:text-electric group-focus-visible:border-electric">
              <Plus className="size-10" />
            </span>
            <span className="text-sm font-semibold text-slate-300 group-hover:text-white">Hesap ekle</span>
          </button>
        </li>
      </ul>
      <button type="button" className="btn-ghost mt-10 px-4 py-2 text-sm" onClick={() => setEditing((v) => !v)}>
        {editing ? "Bitti" : "Listeyi düzenle"}
      </button>
      <p className="mt-4 max-w-md text-center text-[11px] leading-relaxed text-slate-500">
        Bu listede yalnızca bu cihazda giriş yapılmış hesapların adı ve avatarı tutulur; şifre ya da oturum bilgisi saklanmaz.
      </p>
    </div>
  );
}

function QuickLogin({ account, onBack }: { account: RecentAccount; onBack: () => void }) {
  const { login, notify } = useApp();
  const [password, setPassword] = useState("");
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaKey, setCaptchaKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const captchaRequired = Boolean(RECAPTCHA_SITE_KEY);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (captchaRequired && !captchaToken) return notify("Lütfen “Ben robot değilim” doğrulamasını tamamlayın.", "error");
    setBusy(true);
    try {
      const res = await api<AuthResponse>("/api/v1/auth/login", {
        body: { username: account.username, password, recaptcha_token: captchaToken ?? undefined },
      });
      notify(res.message, res.password_upgrade_required ? "info" : "success");
      login(res.user, res.token);
    } catch (err) {
      notify(errorMessage(err), "error");
      setPassword("");
      setCaptchaToken(null);
      setCaptchaKey((k) => k + 1); // reCAPTCHA belirteçleri tek kullanımlıktır
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center px-4 py-12">
      <div className="card w-full max-w-sm p-6 text-center">
        <UserAvatar userId={account.id} hasImage={false} displayName={account.display_name} username={account.username}
          avatarId={account.avatar_id} className="mx-auto size-24 rounded-full" textClass="text-2xl" />
        <h1 className="mt-4 truncate text-xl font-bold text-white">{account.display_name}</h1>
        <p className="truncate text-sm text-slate-400">@{account.username}</p>
        <form onSubmit={submit} className="mt-5 space-y-3 text-left">
          <input type="text" name="username" autoComplete="username" value={account.username} readOnly hidden />
          <PasswordInput value={password} onChange={setPassword} placeholder="Şifre" autoComplete="current-password" autoFocus />
          <Recaptcha key={captchaKey} onToken={setCaptchaToken} />
          <button className="btn-primary w-full py-2.5" disabled={busy || !password || (captchaRequired && !captchaToken)}>
            <LogIn className="size-4" /> {busy ? "İşleniyor…" : "Giriş Yap"}
          </button>
        </form>
        <button type="button" className="btn-ghost mt-3 inline-flex items-center gap-1.5 px-3 py-1.5 text-sm" onClick={onBack}>
          <ArrowLeft className="size-4" /> Başka hesap seç
        </button>
      </div>
    </div>
  );
}
