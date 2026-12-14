"use client";

import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { ArrowLeft, Check, IdCard, KeyRound, Palette, ShieldCheck, ShieldAlert, UserPen } from "lucide-react";
import { useApp } from "./AppContext";
import { AvatarSettings, PasswordSettings } from "./AccountCard";
import { CURRENCY_OPTIONS, DENSITY_OPTIONS } from "./SettingsMenu";
import { api, errorMessage, type User } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useFocusTrap } from "@/lib/focusTrap";
import { THEMES } from "@/lib/theme";

const NAME_MAX = 100;
const UNSAFE_NAME = /[<>"'`\\\u0000-\u001f\u007f]/;
const NAME_LENGTH_RULE = `Görünen ad 1–${NAME_MAX} karakter olmalıdır.`;
const NAME_CHAR_RULE = "Görünen ad HTML/JS karakterleri (<, >, \", ', `, \\) veya kontrol karakterleri içeremez.";

/** Sunucudaki görünen ad kurallarının aynası; geçerliyse null. */
function displayNameProblem(value: string): string | null {
  const clean = value.trim();
  if (!clean || clean.length > NAME_MAX) return NAME_LENGTH_RULE;
  if (UNSAFE_NAME.test(clean)) return NAME_CHAR_RULE;
  return null;
}

/**
 * "Profili düzenle": tam ekran sayfa. Esc kapatır; odak sayfa içinde döner (Tab / Shift+Tab) ve kapanınca
 * tetikleyen düğmeye (`returnFocusRef`) döner.
 */
export function ProfilePage({ onClose, returnFocusRef }: { onClose: () => void; returnFocusRef: RefObject<HTMLElement | null> }) {
  const { user } = useApp();
  const panelRef = useRef<HTMLDivElement>(null);
  useFocusTrap(panelRef, returnFocusRef);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, [onClose]);

  if (!user) return null;

  // Başlık backdrop-filter kullandığı için sayfa, başlığın içine hapsolmasın diye doğrudan <body>'ye çizilir.
  return createPortal(
    <div
      ref={panelRef}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-labelledby="profil-duzenle-baslik"
      className="fixed inset-0 z-[70] overflow-y-auto bg-night outline-none"
    >
      <header className="sticky top-0 z-10 border-b border-line bg-night/90 backdrop-blur-xl">
        <div className="mx-auto flex max-w-3xl items-center gap-3 px-4 py-3">
          <button type="button" className="btn-ghost flex items-center gap-1.5 px-2.5 py-1.5 text-sm" onClick={onClose}>
            <ArrowLeft className="size-4" /> Geri
          </button>
          <h2 id="profil-duzenle-baslik" className="flex items-center gap-2 text-lg font-bold tracking-tight text-white">
            <UserPen className="size-5 text-electric" /> Profili düzenle
          </h2>
        </div>
      </header>

      <div className="mx-auto max-w-3xl space-y-4 px-4 py-6">
        <Section icon={<UserPen className="size-4 text-electric" />} title="Profil">
          <DisplayNameForm user={user} />
          <AvatarSettings />
        </Section>

        <Section icon={<Palette className="size-4 text-electric" />} title="Görünüm">
          <AppearanceSettings />
        </Section>

        <Section icon={<KeyRound className="size-4 text-electric" />} title="Güvenlik">
          <PasswordSettings />
        </Section>

        <Section icon={<IdCard className="size-4 text-electric" />} title="Hesap bilgisi">
          <AccountInfo user={user} />
        </Section>
      </div>
    </div>,
    document.body,
  );
}

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="card p-4 sm:p-5">
      <h3 className="card-title">{icon} {title}</h3>
      {children}
    </section>
  );
}

function DisplayNameForm({ user }: { user: User }) {
  const { login, notify } = useApp();
  const [name, setName] = useState(user.display_name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const unchanged = name.trim() === user.display_name;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const problem = displayNameProblem(name);
    if (problem) return setError(problem);
    setBusy(true);
    setError(null);
    try {
      const res = await api<{ message: string; user: User }>(`/api/v1/users/${user.id}/profile`, {
        method: "PATCH",
        body: { display_name: name.trim() },
      });
      login({ ...user, ...res.user }); // belirteç değişmez; yalnızca kullanıcı bilgisi tazelenir
      setName(res.user.display_name);
      notify(res.message, "success");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="mt-3 space-y-1.5">
      <label htmlFor="gorunen-ad" className="block text-xs font-medium text-slate-400">Görünen ad</label>
      <div className="flex gap-2">
        <input
          id="gorunen-ad"
          className="input min-w-0 flex-1"
          value={name}
          maxLength={NAME_MAX}
          onChange={(e) => {
            setName(e.target.value);
            setError(null);
          }}
          aria-invalid={error ? true : undefined}
          aria-describedby="gorunen-ad-not"
          autoComplete="nickname"
        />
        <button className="btn-primary flex shrink-0 items-center gap-1.5 px-3 text-sm disabled:opacity-60" disabled={busy || unchanged}>
          <Check className="size-4" /> {busy ? "Kaydediliyor…" : "Kaydet"}
        </button>
      </div>
      <p id="gorunen-ad-not" className={`text-[11px] ${error ? "text-rose-300" : "text-slate-500"}`} role={error ? "alert" : undefined}>
        {error ?? `Ligde ve profilinde görünen ad. Kullanıcı adın (@${user.username}) değişmez.`}
      </p>
    </form>
  );
}

function AppearanceSettings() {
  const { theme, setTheme, density, setDensity, displayCurrency, setDisplayCurrency } = useApp();
  const option = (on: boolean) =>
    `flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-sm font-semibold transition ${
      on ? "border-electric bg-electric/15 text-white" : "border-line text-slate-400 hover:text-white"
    }`;
  return (
    <div className="mt-3 space-y-4">
      <fieldset>
        <legend className="mb-1.5 text-xs font-medium text-slate-400">Tema</legend>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Tema">
          {THEMES.map((t) => (
            <button key={t.id} type="button" role="radio" aria-checked={theme === t.id} onClick={() => setTheme(t.id)} className={option(theme === t.id)}>
              <span data-theme={t.id} className="bg-accent-grad size-4 rounded-full ring-1 ring-line" aria-hidden /> {t.label}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1.5 text-xs font-medium text-slate-400">Görünüm yoğunluğu</legend>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Görünüm yoğunluğu">
          {DENSITY_OPTIONS.map((d) => {
            const Icon = d.icon;
            return (
              <button key={d.key} type="button" role="radio" aria-checked={density === d.key} onClick={() => setDensity(d.key)} className={option(density === d.key)}>
                <Icon className="size-4" /> {d.label}
              </button>
            );
          })}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1.5 text-xs font-medium text-slate-400">Görünüm para birimi</legend>
        <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Görünüm para birimi">
          {CURRENCY_OPTIONS.map((c) => {
            const Icon = c.icon;
            return (
              <button key={c.key} type="button" role="radio" aria-checked={displayCurrency === c.key} onClick={() => setDisplayCurrency(c.key)}
                className={option(displayCurrency === c.key)}>
                <Icon className="size-4 shrink-0" /> <span className="truncate">{c.label}</span>
              </button>
            );
          })}
        </div>
      </fieldset>
      <p className="text-[11px] text-slate-500">Görünüm tercihleri bu hesaba özeldir; hesabı değiştirince o hesabın tercihleri yüklenir.</p>
    </div>
  );
}

function AccountInfo({ user }: { user: User }) {
  const rows: [string, ReactNode][] = [
    ["Kullanıcı adı", <span key="u" className="font-mono">@{user.username}</span>],
    ["Yatırımcı No.", user.id],
    ["Kayıt tarihi", user.created_at ? dateTime(user.created_at) : "—"],
    [
      "Hesap koruması",
      user.has_password ? (
        <span key="p" className="inline-flex items-center gap-1 text-emerald-400"><ShieldCheck className="size-3.5" /> Güçlü şifre</span>
      ) : (
        <span key="p" className="inline-flex items-center gap-1 text-amber-300"><ShieldAlert className="size-3.5" /> Şifre belirlenmeli</span>
      ),
    ],
  ];
  return (
    <dl className="mt-3 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[160px_1fr]">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-xs text-slate-400 sm:pt-0.5">{label}</dt>
          <dd className="text-slate-200">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
