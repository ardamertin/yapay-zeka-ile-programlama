"use client";

import { useState } from "react";
import { Check, Dices, Eye, EyeOff, ImageUp, KeyRound, LogIn, LogOut, Palette, ScrollText, ShieldAlert, ShieldCheck, Trash, UserPlus, X } from "lucide-react";
import { useApp } from "./AppContext";
import { Recaptcha, RECAPTCHA_SITE_KEY } from "./Recaptcha";
import { api, errorMessage, type AuthResponse } from "@/lib/api";
import { money } from "@/lib/format";
import {
  AVATAR_CATEGORIES, AVATARS, encodeGeneratedAvatar, GENERATED_STYLES, generatedStyleInfo, MAX_SEED_LENGTH,
  normalizeSeed, parseGeneratedAvatar, randomSeed, type AvatarCategory, type GeneratedStyle,
} from "@/lib/avatars";
import { ACCEPTED_IMAGE_TYPES, encodeAvatarFile, fileProblem, UPLOAD_NOTE } from "@/lib/avatarImage";
import { primeMemberAvatar, useMemberAvatarImage } from "@/lib/memberAvatars";
import { GeneratedAvatarImg, UserAvatar } from "./UserAvatar";

// ------------------------------------------------------------------ şifre politikası (sunucudaki kuralların aynası)
const USERNAME_RE = /^[a-zA-Z0-9_-]{3,24}$/;
const USERNAME_RULE = "Kullanıcı adı 3–24 karakter olmalı ve yalnızca harf (a–z), rakam, alt çizgi (_) veya tire (-) içermelidir.";
const PASSWORD_RULE = "Şifre en az 8 karakter olmalı; en az 1 büyük harf, 1 küçük harf ve 1 rakam içermelidir.";
const PASSWORD_COMMON = "Bu şifre çok yaygın ve kolay tahmin edilebilir. Lütfen daha özgün bir şifre seçin.";
const PASSWORD_HAS_USERNAME = "Şifre kullanıcı adınızı içeremez.";
const COMMON_WORDS = new Set([
  "password", "pass", "passwd", "parola", "sifre", "şifre", "qwerty", "qwertyuiop", "asdf", "asdfgh", "zxcvbn", "admin",
  "welcome", "letmein", "iloveyou", "changeme", "abc", "abcd", "abcdef", "test", "deneme", "user", "login", "giris",
  "galatasaray", "fenerbahce", "fenerbahçe", "besiktas", "beşiktaş", "trabzonspor", "ataturk", "atatürk", "istanbul",
  "ankara", "izmir", "turkiye", "türkiye", "merhaba", "borsa", "finans",
]);
const LEET: Record<string, string> = { "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", $: "s", "!": "i" };

function isCommon(password: string, brand: string): boolean {
  const lowered = password.toLocaleLowerCase("tr-TR");
  const core = lowered.replace(/^[^\p{L}]+|[^\p{L}]+$/gu, "").replace(/[013457@$!]/g, (c) => LEET[c] ?? c);
  const coreLetters = core.replace(/[^a-zçğıöşü]/g, "");
  if (COMMON_WORDS.has(coreLetters) || coreLetters === brand.toLocaleLowerCase("tr-TR")) return true;
  const letters = new Set(lowered.replace(/[^a-zçğıöşü]/g, ""));
  const digits = password.replace(/\D/g, "");
  if (letters.size > 2 || digits.length < 4) return false;
  const steps = new Set<number>();
  for (let i = 1; i < digits.length; i++) steps.add((Number(digits[i]) - Number(digits[i - 1]) + 10) % 10);
  return steps.size === 1 && [0, 1, 9].includes([...steps][0]);
}

const RULES = [
  { label: "En az 8 karakter", test: (p: string) => p.length >= 8 },
  { label: "En az 1 büyük harf", test: (p: string) => /\p{Lu}/u.test(p) },
  { label: "En az 1 küçük harf", test: (p: string) => /\p{Ll}/u.test(p) },
  { label: "En az 1 rakam", test: (p: string) => /\d/.test(p) },
];

/** Son karar sunucudadır (`security.password_problem`); bu kontrol yalnızca anında geri bildirim içindir. */
export function passwordProblem(password: string, username: string, brand: string): string | null {
  if (!RULES.every((r) => r.test(password)) || password.length > 128) return PASSWORD_RULE;
  if (username.length >= 3 && password.toLowerCase().includes(username.toLowerCase())) return PASSWORD_HAS_USERNAME;
  if (isCommon(password, brand)) return PASSWORD_COMMON;
  return null;
}

function PasswordInput({ value, onChange, placeholder, autoComplete, autoFocus, required = true }: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  autoComplete: "current-password" | "new-password";
  autoFocus?: boolean;
  required?: boolean;
}) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <input
        className="input pr-10"
        type={visible ? "text" : "password"}
        autoComplete={autoComplete}
        maxLength={128}
        required={required}
        placeholder={placeholder}
        aria-label={placeholder}
        value={value}
        autoFocus={autoFocus}
        onChange={(e) => onChange(e.target.value)}
      />
      <button
        type="button"
        className="absolute inset-y-0 right-0 grid w-10 place-items-center text-slate-500 hover:text-white"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Şifreyi gizle" : "Şifreyi göster"}
        title={visible ? "Şifreyi gizle" : "Şifreyi göster"}
      >
        {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
      </button>
    </div>
  );
}

function PasswordChecklist({ password, username, brand }: { password: string; username: string; brand: string }) {
  if (!password) return null;
  const problem = passwordProblem(password, username, brand);
  const extra = problem === PASSWORD_COMMON || problem === PASSWORD_HAS_USERNAME ? problem : null;
  return (
    <div className="rounded-lg border border-line bg-night/50 px-3 py-2 text-[11px]">
      <ul className="grid grid-cols-2 gap-x-3 gap-y-1">
        {RULES.map((r) => {
          const ok = r.test(password);
          return (
            <li key={r.label} className={`flex items-center gap-1.5 ${ok ? "text-emerald-400" : "text-slate-500"}`}>
              {ok ? <Check className="size-3" /> : <X className="size-3" />} {r.label}
            </li>
          );
        })}
      </ul>
      {extra && <p className="mt-1.5 text-amber-300">{extra}</p>}
    </div>
  );
}

// ------------------------------------------------------------------ giriş / kayıt formu (üyelik duvarında kullanılır)
export function AuthForm() {
  const { login, notify, config, appName } = useApp();
  const [mode, setMode] = useState<"giris" | "kayit">("giris");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [website, setWebsite] = useState(""); // bal küpü: gerçek kullanıcılar görmez, botlar doldurur
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaKey, setCaptchaKey] = useState(0);
  const [busy, setBusy] = useState(false);

  const initial = config?.initial_balances ?? { TRY: 100_000, USD: 10_000 };
  const captchaRequired = Boolean(RECAPTCHA_SITE_KEY);
  const resetCaptcha = () => {
    setCaptchaToken(null);
    setCaptchaKey((k) => k + 1); // reCAPTCHA belirteçleri tek kullanımlıktır
  };

  function switchMode(m: "giris" | "kayit") {
    setMode(m);
    setPassword("");
    resetCaptcha();
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const name = username.trim();
    if (mode === "kayit") {
      if (!USERNAME_RE.test(name)) return notify(USERNAME_RULE, "error");
      const problem = passwordProblem(password, name, appName);
      if (problem) return notify(problem, "error");
    } else if (name.length < 3) {
      return notify("Kullanıcı adı en az 3 karakter olmalıdır.", "error");
    }
    if (captchaRequired && !captchaToken) return notify("Lütfen “Ben robot değilim” doğrulamasını tamamlayın.", "error");

    setBusy(true);
    try {
      const res =
        mode === "kayit"
          ? await api<AuthResponse>("/api/v1/users", {
              body: {
                username: name,
                display_name: displayName.trim() || undefined,
                password,
                website,
                recaptcha_token: captchaToken ?? undefined,
              },
            })
          : await api<AuthResponse>("/api/v1/auth/login", {
              body: { username: name.toLowerCase(), password: password || undefined, recaptcha_token: captchaToken ?? undefined },
            });
      notify(res.message, res.password_upgrade_required ? "info" : "success");
      login(res.user, res.token);
    } catch (err) {
      notify(errorMessage(err), "error");
      setPassword("");
      resetCaptcha();
    } finally {
      setBusy(false);
    }
  }

  const blocked = busy || (captchaRequired && !captchaToken);

  return (
    <div>
      <div className="mb-4 grid grid-cols-2 rounded-xl border border-line bg-night/60 p-1 text-sm font-semibold" role="tablist">
        {(["giris", "kayit"] as const).map((m) => (
          <button
            key={m}
            role="tab"
            aria-selected={mode === m}
            onClick={() => switchMode(m)}
            className={`rounded-lg py-2 transition ${mode === m ? "bg-electric text-night" : "text-slate-400 hover:text-white"}`}
          >
            {m === "giris" ? "Giriş Yap" : "Kayıt Ol"}
          </button>
        ))}
      </div>
      <form onSubmit={submit} className="relative space-y-3">
        <input
          className="input"
          placeholder={mode === "kayit" ? "Kullanıcı adı (a–z, 0–9, _ -)" : "Kullanıcı adı"}
          aria-label="Kullanıcı adı"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          maxLength={mode === "kayit" ? 24 : 50}
          pattern={mode === "kayit" ? "[a-zA-Z0-9_\\-]{3,24}" : undefined}
          title={mode === "kayit" ? USERNAME_RULE : undefined}
          required
          autoFocus
        />
        {mode === "kayit" && (
          <input
            className="input"
            placeholder="Görünen ad (isteğe bağlı)"
            aria-label="Görünen ad"
            value={displayName}
            maxLength={100}
            onChange={(e) => setDisplayName(e.target.value.replace(/[<>"'`\\]/g, ""))}
          />
        )}
        {mode === "kayit" && (
          <div aria-hidden="true" className="pointer-events-none absolute -left-[10000px] top-auto h-px w-px overflow-hidden opacity-0">
            <label>
              Web siteniz (boş bırakın)
              <input type="text" name="website" tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} />
            </label>
          </div>
        )}
        <PasswordInput
          value={password}
          onChange={setPassword}
          placeholder={mode === "kayit" ? "Şifre (en az 8 karakter)" : "Şifre"}
          autoComplete={mode === "kayit" ? "new-password" : "current-password"}
        />
        {mode === "kayit" && <PasswordChecklist password={password} username={username.trim()} brand={appName} />}
        <Recaptcha key={captchaKey} onToken={setCaptchaToken} />
        <button className="btn-primary w-full py-2.5" disabled={blocked}>
          {mode === "giris" ? <LogIn className="size-4" /> : <UserPlus className="size-4" />}
          {busy ? "İşleniyor…" : mode === "giris" ? "Giriş Yap" : "Hesap Oluştur"}
        </button>
        {captchaRequired && !captchaToken && !busy && (
          <p className="text-center text-[11px] text-slate-500">Devam etmek için “Ben robot değilim” kutusunu işaretleyin.</p>
        )}
      </form>
      {mode === "kayit" && (
        <div className="mt-4 space-y-2 text-xs leading-relaxed">
          <p className="rounded-lg border border-emerald/30 bg-emerald/10 px-3 py-2 text-emerald-300">
            Yeni hesabınıza <b>{money(initial.TRY, "TRY", 0)}</b> ve <b>{money(initial.USD, "USD", 0)}</b> sanal başlangıç bakiyesi tanımlanır.
          </p>
          <p className="flex gap-2 rounded-lg border border-electric/30 bg-electric/10 px-3 py-2 text-amber-200">
            <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
            <span>
              Şifreniz <b>PBKDF2-SHA256</b> (600.000 tur) ile tuzlanıp özetlenerek saklanır; açık hâliyle hiçbir yerde tutulmaz.
              Yaygın şifreler (ör. Password123) kabul edilmez.
            </span>
          </p>
        </div>
      )}
      {mode === "giris" && (
        <p className="mt-4 text-center text-[11px] leading-relaxed text-slate-500">
          Eski 4–6 haneli PIN ile açılmış hesaplar PIN&apos;i şifre alanına girerek giriş yapar ve ardından güçlü bir şifre belirler.
        </p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ giriş yapılmış hesap kartı (sol panel)
export function AccountCard() {
  const { user, logout, avatarId } = useApp();
  if (!user) return null;
  return (
    <section className="card p-4">
      <div className="flex items-center gap-3">
        <UserAvatar userId={user.id} hasImage={user.has_avatar_image} displayName={user.display_name} avatarId={avatarId}
          className="size-10 rounded-xl" />
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 truncate font-semibold text-white">
            {user.display_name}
            {user.has_password && <ShieldCheck className="size-3.5 shrink-0 text-emerald" aria-label="Güçlü şifreyle korunan hesap" />}
          </p>
          <p className="truncate text-xs text-slate-400">@{user.username} · Yatırımcı No. {user.id}</p>
        </div>
        <button className="btn-ghost px-2.5" onClick={logout} title="Oturumu kapat" aria-label="Oturumu kapat">
          <LogOut className="size-4" />
        </button>
      </div>
      <AvatarSettings />
      <PasswordSettings />
    </section>
  );
}

function AvatarSettings() {
  const { avatarId, setAvatar } = useApp();
  const [opened, setOpen] = useState(false);
  const { user } = useApp();
  const [tab, setTab] = useState<AvatarCategory | "cizim" | "fotograf">(
    user?.has_avatar_image ? "fotograf" : parseGeneratedAvatar(avatarId) ? "cizim" : "marvel",
  );

  if (!opened) {
    return (
      <button
        className="mt-3 flex w-full items-center gap-2 rounded-lg border border-line px-3 py-2 text-left text-xs text-slate-400 transition hover:text-white"
        onClick={() => setOpen(true)}
      >
        <Palette className="size-3.5" /> Avatarını seç
      </button>
    );
  }

  return (
    <div className="mt-3 space-y-2 rounded-lg border border-line bg-night/50 p-3">
      <div className="flex flex-wrap gap-1 rounded-lg border border-line bg-night/60 p-1 text-xs font-semibold" role="tablist">
        {[...AVATAR_CATEGORIES, { key: "cizim" as const, label: "Çizim" }, { key: "fotograf" as const, label: "Fotoğraf" }].map((c) => (
          <button
            key={c.key}
            role="tab"
            aria-selected={tab === c.key}
            onClick={() => setTab(c.key)}
            className={`flex-1 whitespace-nowrap rounded-md px-2 py-1.5 transition ${tab === c.key ? "bg-electric text-night" : "text-slate-400 hover:text-white"}`}
          >
            {c.label}
          </button>
        ))}
      </div>
      {tab === "fotograf" ? (
        <PhotoUploadEditor />
      ) : tab === "cizim" ? (
        <GeneratedAvatarEditor />
      ) : (
      <div className="grid grid-cols-6 gap-1.5">
        {AVATARS.filter((a) => a.category === tab).map((a) => (
          <button
            key={a.id}
            title={a.label}
            onClick={() => setAvatar(avatarId === a.id ? null : a.id)}
            className={`grid aspect-square place-items-center rounded-lg bg-gradient-to-br text-lg transition ${a.gradient} ${
              avatarId === a.id ? "ring-2 ring-electric ring-offset-2 ring-offset-night" : "opacity-80 hover:opacity-100"
            }`}
          >
            {a.emoji}
          </button>
        ))}
      </div>
      )}
      <AvatarLicenses />
      <div className="flex justify-end">
        <button type="button" className="btn-ghost py-1.5 text-xs" onClick={() => setOpen(false)}>
          Kapat
        </button>
      </div>
    </div>
  );
}

/** Profil fotoğrafı: dosya tarayıcıda 256x256'ya kırpılıp yeniden kodlanır, önizlenir; sunucu ayrıca doğrular. */
function PhotoUploadEditor() {
  const { user, notify, refreshPortfolio } = useApp();
  const current = useMemberAvatarImage(user?.id, user?.has_avatar_image);
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"isleniyor" | "kaydediliyor" | "kaldiriliyor" | null>(null);
  if (!user) return null;
  const preview = draft ?? current;

  const pick = async (file: File | undefined) => {
    setError(null);
    if (!file) return;
    const problem = fileProblem(file);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy("isleniyor");
    try {
      setDraft(await encodeAvatarFile(file));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    if (!draft) return;
    setBusy("kaydediliyor");
    setError(null);
    try {
      const r = await api<{ message: string; user: { avatar_image: string | null } }>(
        `/api/v1/users/${user.id}/avatar-image`, { method: "PUT", body: { image: draft } },
      );
      primeMemberAvatar(user.id, r.user.avatar_image);
      setDraft(null);
      notify(r.message, "success");
      void refreshPortfolio();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy("kaldiriliyor");
    setError(null);
    try {
      const r = await api<{ message: string }>(`/api/v1/users/${user.id}/avatar-image`, { method: "DELETE" });
      primeMemberAvatar(user.id, null);
      setDraft(null);
      notify(r.message, "success");
      void refreshPortfolio();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-2.5">
      <div className="flex items-center gap-3 rounded-lg border border-line bg-night/60 p-2">
        {preview ? (
          // eslint-disable-next-line @next/next/no-img-element -- tarayıcıda kodlanmış küçük görsel (data URI)
          <img src={preview} alt="Profil fotoğrafı önizlemesi" className="size-16 shrink-0 rounded-xl bg-night object-cover" />
        ) : (
          <div className="grid size-16 shrink-0 place-items-center rounded-xl border border-dashed border-line text-[10px] text-slate-500">
            Fotoğraf yok
          </div>
        )}
        <div className="min-w-0 flex-1 space-y-1.5 text-[11px] text-slate-400">
          <p className="font-semibold text-white">{draft ? "Önizleme (henüz kaydedilmedi)" : current ? "Kayıtlı fotoğrafın" : "Kendi fotoğrafını yükle"}</p>
          <label className={`btn-ghost inline-flex cursor-pointer items-center gap-1.5 px-2.5 py-1 text-xs ${busy ? "pointer-events-none opacity-60" : ""}`}>
            <ImageUp className="size-3.5" /> {busy === "isleniyor" ? "Hazırlanıyor…" : "Fotoğraf yükle"}
            <input
              type="file"
              accept={ACCEPTED_IMAGE_TYPES.join(",")}
              className="sr-only"
              disabled={busy !== null}
              onChange={(e) => {
                void pick(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          <p>JPEG, PNG veya WebP; 256x256 kare olarak kırpılır.</p>
        </div>
      </div>
      <div className="flex flex-wrap justify-end gap-1.5">
        {draft && (
          <button type="button" className="btn-ghost px-2.5 py-1 text-xs" disabled={busy !== null} onClick={() => setDraft(null)}>
            Vazgeç
          </button>
        )}
        {current && !draft && (
          <button type="button" className="btn-ghost flex items-center gap-1.5 px-2.5 py-1 text-xs text-rose-300" disabled={busy !== null} onClick={remove}>
            <Trash className="size-3.5" /> {busy === "kaldiriliyor" ? "Kaldırılıyor…" : "Kaldır"}
          </button>
        )}
        <button type="button" className="btn-primary flex items-center gap-1.5 px-3 py-1 text-xs disabled:opacity-60"
          disabled={!draft || busy !== null} onClick={save}>
          <Check className="size-3.5" /> {busy === "kaydediliyor" ? "Kaydediliyor…" : "Kaydet"}
        </button>
      </div>
      {error && <p className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-1.5 text-[11px] text-rose-200" role="alert">{error}</p>}
      <p className="text-[11px] leading-relaxed text-amber-200/80">{UPLOAD_NOTE}</p>
    </div>
  );
}

/** Tarayıcıda üretilen çizim avatar: stil + tohum seçilir, önizlenir ve yalnızca "db:<stil>:<tohum>" metni kaydedilir. */
function GeneratedAvatarEditor() {
  const { avatarId, setAvatar } = useApp();
  const saved = parseGeneratedAvatar(avatarId);
  const [style, setStyle] = useState<GeneratedStyle>(saved?.style ?? "lorelei");
  const [seed, setSeed] = useState(() => saved?.seed ?? randomSeed());
  const clean = normalizeSeed(seed);
  const encoded = encodeGeneratedAvatar(style, seed);
  const isSaved = encoded !== null && encoded === avatarId;
  const info = generatedStyleInfo(style);

  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-3 gap-1.5" role="radiogroup" aria-label="Avatar stili">
        {GENERATED_STYLES.map((s) => (
          <button
            key={s.key}
            role="radio"
            aria-checked={style === s.key}
            onClick={() => setStyle(s.key)}
            title={s.label}
            className={`flex flex-col items-center gap-1 rounded-lg border p-1.5 text-[10px] transition ${
              style === s.key ? "border-electric bg-electric/10 text-white" : "border-line text-slate-400 hover:text-white"
            }`}
          >
            <GeneratedAvatarImg style={s.key} seed={clean || "?"} alt="" className="size-10 rounded-lg" />
            <span className="w-full truncate text-center">{s.label}</span>
          </button>
        ))}
      </div>
      <label className="block text-[11px] font-medium text-slate-400">
        Tohum (bir kelime ya da isim yazın; aynı tohum hep aynı avatarı üretir)
        <div className="mt-1 flex gap-1.5">
          <input
            className="input min-w-0 flex-1 py-1.5 text-xs"
            value={seed}
            maxLength={MAX_SEED_LENGTH}
            onChange={(e) => setSeed(e.target.value)}
            placeholder="ör. Cesur Kartal"
          />
          <button type="button" className="btn-ghost shrink-0 px-2 py-1.5" onClick={() => setSeed(randomSeed())}
            title="Rastgele tohum" aria-label="Rastgele tohum">
            <Dices className="size-4" />
          </button>
        </div>
      </label>
      <div className="flex items-center gap-3 rounded-lg border border-line bg-night/60 p-2">
        {clean ? (
          <GeneratedAvatarImg style={style} seed={clean} alt="Avatar önizlemesi" className="size-16 shrink-0 rounded-xl" />
        ) : (
          <div className="grid size-16 shrink-0 place-items-center rounded-xl border border-dashed border-line text-[10px] text-slate-500">
            Tohum yok
          </div>
        )}
        <div className="min-w-0 flex-1 text-[11px] leading-relaxed text-slate-400">
          <p className="truncate font-semibold text-white">{info.label}</p>
          <p className="truncate">Tasarım: {info.designer} · {info.license}</p>
          <button
            type="button"
            className="btn-primary mt-1.5 flex items-center gap-1.5 px-3 py-1 text-xs disabled:opacity-60"
            disabled={!encoded || isSaved}
            onClick={() => encoded && setAvatar(encoded)}
          >
            <Check className="size-3.5" /> {isSaved ? "Kaydedildi" : "Kaydet"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Çizim avatar stillerinin lisansları ve CC BY 4.0 için zorunlu atıflar. */
function AvatarLicenses() {
  return (
    <details className="rounded-lg border border-line bg-night/40 px-2.5 py-1.5 text-[11px] text-slate-400">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 font-semibold text-slate-300">
        <ScrollText className="size-3.5" /> Lisanslar ve atıflar
      </summary>
      <ul className="mt-2 space-y-1.5 leading-relaxed">
        {GENERATED_STYLES.map((s) => (
          <li key={s.key}>
            <span className="text-slate-200">{s.label}</span>: &ldquo;
            <a className="underline hover:text-white" href={s.sourceUrl} target="_blank" rel="noopener noreferrer">{s.source}</a>
            &rdquo;, tasarım {s.designer},{" "}
            <a className="underline hover:text-white" href={s.licenseUrl} target="_blank" rel="noopener noreferrer">{s.license}</a>
            {s.attributionRequired
              ? ". Atıf zorunludur; avatarlar bu tasarımdan DiceBear ile değiştirilerek (renk ve parça varyasyonları) üretilir."
              : " (kamu malı; atıf zorunlu değildir, teşekkür amacıyla anılmıştır)."}
          </li>
        ))}
        <li>
          Avatar üretim kütüphanesi:{" "}
          <a className="underline hover:text-white" href="https://www.dicebear.com" target="_blank" rel="noopener noreferrer">DiceBear</a>{" "}
          (kod MIT lisanslı, © Florian Körner). Avatarlar tarayıcınızda üretilir; hiçbir görsel sunucuya gönderilmez.
        </li>
        <li>Diğer 24 avatar, emoji ve renk geçişlerinden oluşur; telifli karakter görseli içermez.</li>
      </ul>
    </details>
  );
}

function PasswordSettings() {
  const { user, login, notify, appName } = useApp();
  const [opened, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [current, setCurrent] = useState("");
  const [busy, setBusy] = useState(false);
  if (!user) return null;
  const forced = user.password_upgrade_required; // eski PIN'li / kimlik bilgisiz hesap: işlem öncesi şifre zorunlu
  const open = opened || forced;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!user) return;
    const problem = passwordProblem(password, user.username, appName);
    if (problem) return notify(problem, "error");
    setBusy(true);
    try {
      const res = await api<AuthResponse>(`/api/v1/users/${user.id}/password`, {
        body: { password, current_password: current || undefined },
      });
      notify(res.message, "success");
      login(res.user, res.token);
      setOpen(false);
      setPassword("");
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
        className="mt-3 flex w-full items-center gap-2 rounded-lg border border-line px-3 py-2 text-left text-xs text-slate-400 transition hover:text-white"
        onClick={() => setOpen(true)}
      >
        <KeyRound className="size-3.5" /> Şifremi değiştir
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
            <b>Güvenlik güncellemesi:</b> PIN sistemi kaldırıldı. Alım-satım, döviz takası ve portföy kopyalama yapabilmek için
            güçlü bir şifre belirleyin.
          </p>
        </div>
      )}
      <PasswordInput
        value={current}
        onChange={setCurrent}
        placeholder={forced ? "Mevcut PIN'iniz (varsa)" : "Mevcut şifre"}
        autoComplete="current-password"
        required={!forced}
        autoFocus
      />
      <PasswordInput value={password} onChange={setPassword} placeholder="Yeni şifre" autoComplete="new-password" />
      <PasswordChecklist password={password} username={user.username} brand={appName} />
      <div className="flex gap-2">
        <button className="btn-primary flex-1 py-1.5 text-xs" disabled={busy}>
          {busy ? "Kaydediliyor…" : "Şifreyi Kaydet"}
        </button>
        {!forced && (
          <button type="button" className="btn-ghost py-1.5 text-xs" onClick={() => setOpen(false)}>
            Vazgeç
          </button>
        )}
      </div>
    </form>
  );
}
