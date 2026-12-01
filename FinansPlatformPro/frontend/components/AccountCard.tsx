"use client";

import { useState } from "react";
import { KeyRound, Landmark, LogIn, LogOut, ShieldAlert, ShieldCheck, UserPlus } from "lucide-react";
import { useApp } from "./AppContext";
import { api, ApiError, errorMessage, type AuthResponse } from "@/lib/api";
import { money } from "@/lib/format";

const PIN_RE = /^\d{4,6}$/;
const PIN_RULE = "PIN 4–6 haneli olmalı ve yalnızca rakamlardan oluşmalıdır.";

function PinInput({ value, onChange, placeholder, autoFocus, required }: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  autoFocus?: boolean;
  required?: boolean;
}) {
  return (
    <input
      required={required}
      pattern={required ? "\\d{4,6}" : undefined}
      title={PIN_RULE}
      className="input font-mono tracking-[0.3em] placeholder:font-sans placeholder:tracking-normal"
      type="password"
      inputMode="numeric"
      autoComplete="off"
      maxLength={6}
      placeholder={placeholder}
      aria-label={placeholder}
      value={value}
      autoFocus={autoFocus}
      onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 6))}
    />
  );
}

export function AccountCard() {
  const { user, login, logout, notify, config } = useApp();
  const [mode, setMode] = useState<"giris" | "kayit">("giris");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [pin, setPin] = useState("");
  const [pinRequired, setPinRequired] = useState(false);
  const [busy, setBusy] = useState(false);

  const initial = config?.initial_balances ?? { TRY: 100_000, USD: 10_000 };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const name = username.trim().toLowerCase();
    if (name.length < 3) {
      notify("Kullanıcı adı en az 3 karakter olmalıdır.", "error");
      return;
    }
    if ((mode === "kayit" || pin) && !PIN_RE.test(pin)) {
      notify(mode === "kayit" && !pin ? "Hesap oluşturmak için 4–6 haneli bir PIN belirlemelisiniz." : PIN_RULE, "error");
      return;
    }
    setBusy(true);
    try {
      const res =
        mode === "kayit"
          ? await api<AuthResponse>("/api/v1/users", { body: { username: name, display_name: displayName.trim() || undefined, pin } })
          : await api<AuthResponse>("/api/v1/auth/login", { body: { username: name, pin: pin || undefined } });
      notify(res.message, res.pin_setup_required ? "info" : "success");
      login(res.user, res.token);
      setUsername("");
      setDisplayName("");
      setPin("");
      setPinRequired(false);
      setMode("giris");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401 && mode === "giris") setPinRequired(true);
      notify(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  }

  if (user) {
    return (
      <section className="card p-4">
        <div className="flex items-center gap-3">
          <div className="grid size-10 place-items-center rounded-xl bg-gradient-to-br from-electric to-emerald text-sm font-bold text-white">
            {user.display_name.slice(0, 2).toLocaleUpperCase("tr-TR")}
          </div>
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-1.5 truncate font-semibold text-white">
              {user.display_name}
              {user.has_pin && <ShieldCheck className="size-3.5 shrink-0 text-emerald" aria-label="PIN korumalı hesap" />}
            </p>
            <p className="truncate text-xs text-slate-400">@{user.username} · Yatırımcı No. {user.id}</p>
          </div>
          <button className="btn-ghost px-2.5" onClick={logout} title="Oturumu kapat" aria-label="Oturumu kapat">
            <LogOut className="size-4" />
          </button>
        </div>
        <PinSettings />
      </section>
    );
  }

  return (
    <section className="card p-4">
      <h2 className="card-title mb-3">
        <Landmark className="size-4 text-electric" /> Yatırımcı Hesabı
      </h2>
      <div className="mb-3 grid grid-cols-2 rounded-lg border border-line bg-night/60 p-1 text-xs font-semibold">
        {(["giris", "kayit"] as const).map((m) => (
          <button
            key={m}
            onClick={() => {
              setMode(m);
              setPinRequired(false);
            }}
            className={`rounded-md py-1.5 transition ${mode === m ? "bg-electric text-white" : "text-slate-400 hover:text-white"}`}
          >
            {m === "giris" ? "Giriş Yap" : "Yeni Hesap"}
          </button>
        ))}
      </div>
      <form onSubmit={submit} className="space-y-2.5">
        <input className="input" placeholder="Kullanıcı adı" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
        {mode === "kayit" && (
          <input className="input" placeholder="Görünen ad (isteğe bağlı)" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        )}
        <PinInput
          value={pin}
          onChange={setPin}
          autoFocus={pinRequired}
          required={mode === "kayit"}
          placeholder={mode === "kayit" ? "PIN (4–6 haneli rakam)" : "PIN kodunuz"}
        />
        <button className="btn-primary w-full" disabled={busy}>
          {mode === "giris" ? <LogIn className="size-4" /> : <UserPlus className="size-4" />}
          {busy ? "İşleniyor…" : mode === "giris" ? "Giriş Yap" : "Hesap Oluştur"}
        </button>
      </form>
      {mode === "kayit" && (
        <p className="mt-3 rounded-lg border border-emerald/30 bg-emerald/10 px-3 py-2 text-xs leading-relaxed text-emerald-300">
          Yeni hesabınıza <b>{money(initial.TRY, "TRY", 0)}</b> ve <b>{money(initial.USD, "USD", 0)}</b> sanal başlangıç bakiyesi tanımlanır.
        </p>
      )}
      {mode === "kayit" && (
        <p className="mt-2 flex gap-2 rounded-lg border border-electric/30 bg-electric/10 px-3 py-2 text-xs leading-relaxed text-blue-200">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
          <span>
            Hesabınız zorunlu PIN ile korunur. PIN&apos;iniz <b>PBKDF2-SHA256</b> ile tuzlanıp özetlenerek saklanır; açık hâliyle hiçbir yerde
            tutulmaz.
          </span>
        </p>
      )}
    </section>
  );
}

function PinSettings() {
  const { user, login, notify } = useApp();
  const [opened, setOpen] = useState(false);
  const forced = Boolean(user && !user.has_pin); // PIN'siz eski hesap: işlem yapmadan önce PIN zorunlu
  const open = opened || forced;
  const [pin, setPin] = useState("");
  const [current, setCurrent] = useState("");
  const [busy, setBusy] = useState(false);
  if (!user) return null;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!user) return;
    if (!PIN_RE.test(pin)) {
      notify(PIN_RULE, "error");
      return;
    }
    setBusy(true);
    try {
      const res = await api<AuthResponse>(`/api/v1/users/${user.id}/pin`, { body: { pin, current_pin: current || undefined } });
      notify(res.message, "success");
      login(res.user, res.token);
      setOpen(false);
      setPin("");
      setCurrent("");
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button
        className={`mt-3 flex w-full items-center gap-2 rounded-lg border px-3 py-2 text-left text-xs transition ${
          user.has_pin ? "border-line text-slate-400 hover:text-white" : "border-amber-400/40 bg-amber-400/10 text-amber-200 hover:bg-amber-400/15"
        }`}
        onClick={() => setOpen(true)}
      >
        {user.has_pin ? <KeyRound className="size-3.5" /> : <ShieldAlert className="size-3.5" />}
        {user.has_pin ? "PIN kodunu değiştir" : "Hesabınız korumasız — PIN belirleyin"}
      </button>
    );
  }

  return (
    <form
      onSubmit={save}
      className={`mt-3 space-y-2 rounded-lg border p-3 ${forced ? "border-amber-400/50 bg-amber-400/10" : "border-line bg-night/50"}`}
    >
      {forced && (
        <div className="flex gap-2 text-xs leading-relaxed text-amber-200">
          <ShieldAlert className="mt-0.5 size-4 shrink-0" />
          <p>
            <b>Güvenlik güncellemesi:</b> Hesabınızda PIN tanımlı değil. Alım-satım, döviz takası ve portföy kopyalama yapabilmek için
            4–6 haneli bir PIN belirleyin.
          </p>
        </div>
      )}
      {user.has_pin && <PinInput value={current} onChange={setCurrent} placeholder="Mevcut PIN" autoFocus required />}
      <PinInput value={pin} onChange={setPin} placeholder="Yeni PIN (4–6 haneli rakam)" autoFocus={!user.has_pin} required />
      <div className="flex gap-2">
        <button className="btn-primary flex-1 py-1.5 text-xs" disabled={busy}>
          {busy ? "Kaydediliyor…" : "PIN Kodunu Kaydet"}
        </button>
        {!forced && (
          <button type="button" className="btn-ghost py-1.5 text-xs" onClick={() => setOpen(false)}>
            Vazgeç
          </button>
        )}
      </div>
      <p className="text-[11px] text-slate-500">PIN&apos;iniz PBKDF2-SHA256 ile özetlenerek saklanır.</p>
    </form>
  );
}
