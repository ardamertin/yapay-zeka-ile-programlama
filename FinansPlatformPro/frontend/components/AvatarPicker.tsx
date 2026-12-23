"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, Dices, ImageUp, Trash, X } from "lucide-react";
import { useApp } from "./AppContext";
import { useFocusTrap } from "@/lib/focusTrap";
import { api, errorMessage } from "@/lib/api";
import {
  encodeGeneratedAvatar, GENERATED_STYLES, generatedStyleInfo, MAX_SEED_LENGTH, normalizeSeed, parseGeneratedAvatar,
  randomSeed, type GeneratedStyle,
} from "@/lib/avatars";
import { findGalleryAvatar, GALLERY_CATEGORIES, galleryByCategory } from "@/lib/avatarCatalog";
import { ACCEPTED_IMAGE_TYPES, encodeAvatarFile, fileProblem, UPLOAD_NOTE } from "@/lib/avatarImage";
import { primeMemberAvatar, useMemberAvatarImage } from "@/lib/memberAvatars";
import { GalleryAvatarImg, GeneratedAvatarImg, PROTECTED_MEDIA, UserAvatar } from "./UserAvatar";

type PickerTab = "galeri" | "cizim" | "fotograf";
const TABS: { key: PickerTab; label: string }[] = [
  { key: "galeri", label: "Galeri" },
  { key: "cizim", label: "Çizimler" },
  { key: "fotograf", label: "Fotoğraf" },
];

/** "Profil Resmi Seç": kategori satırlarında büyük yuvarlak görseller (yatay kaydırma) + çizim ve fotoğraf sekmeleri. */
export function AvatarPickerDialog({ onClose }: { onClose: () => void }) {
  const { user, avatarId } = useApp();
  const panelRef = useRef<HTMLDivElement>(null);
  const [tab, setTab] = useState<PickerTab>(() =>
    user?.has_avatar_image ? "fotograf" : parseGeneratedAvatar(avatarId) ? "cizim" : "galeri",
  );

  useFocusTrap(panelRef);

  useEffect(() => {
    // Bu pencere "Profili düzenle" penceresinin üstünde açılır: Esc yalnızca bunu kapatsın diye yakalama evresinde durdurulur.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  if (!user) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-3 backdrop-blur-sm sm:p-6"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="profil-resmi-baslik"
        className="card flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden outline-none"
      >
        <div className="flex items-center gap-3 border-b border-line px-5 py-4">
          <UserAvatar userId={user.id} hasImage={user.has_avatar_image} displayName={user.display_name} username={user.username}
            avatarId={avatarId} className="size-11 rounded-full" />
          <h2 id="profil-resmi-baslik" className="flex-1 text-lg font-bold tracking-tight text-white">Profil Resmi Seç</h2>
          <button type="button" className="btn-ghost px-2 py-1" onClick={onClose} aria-label="Kapat">
            <X className="size-5" />
          </button>
        </div>

        <div className="flex gap-1 border-b border-line px-5 pt-2" role="tablist" aria-label="Profil resmi türü">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
              className={`-mb-px border-b-2 px-4 py-2 text-sm font-semibold transition ${
                tab === t.key ? "border-electric text-white" : "border-transparent text-slate-400 hover:text-white"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4" role="tabpanel">
          {user.has_avatar_image && tab !== "fotograf" && (
            <p className="mb-3 rounded-md border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
              Yüklediğin fotoğraf öncelikli gösterilir; seçimin görünsün istiyorsan Fotoğraf sekmesinden fotoğrafını kaldır.
            </p>
          )}
          {tab === "galeri" && <GalleryRows />}
          {tab === "cizim" && <div className="mx-auto max-w-md"><GeneratedAvatarEditor /></div>}
          {tab === "fotograf" && <div className="mx-auto max-w-md"><PhotoUploadEditor /></div>}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** Kategori başlıkları ve yatay kayan büyük yuvarlak görseller; tıklamak seçer, seçiliyse kaldırır. */
function GalleryRows() {
  const { avatarId, setAvatar } = useApp();
  const selected = findGalleryAvatar(avatarId);
  return (
    <div className="space-y-6">
      {GALLERY_CATEGORIES.map((c) => (
        <section key={c.key} aria-labelledby={`galeri-${c.key}`}>
          <h3 id={`galeri-${c.key}`} className="mb-2 text-sm font-semibold text-slate-200">{c.label}</h3>
          <div className="-mx-1 flex snap-x gap-4 overflow-x-auto px-1 pb-3 pt-1">
            {galleryByCategory(c.key).map((a) => {
              const on = selected?.id === a.id;
              return (
                <button
                  key={a.id}
                  type="button"
                  aria-pressed={on}
                  aria-label={a.label}
                  onClick={() => setAvatar(on ? null : a.id)}
                  className="group flex w-28 shrink-0 snap-start flex-col items-center gap-2 outline-none sm:w-[120px]"
                >
                  <span
                    className={`relative block size-24 rounded-full transition sm:size-[120px] ${
                      on
                        ? "ring-4 ring-electric ring-offset-2 ring-offset-night"
                        : "ring-1 ring-line group-hover:scale-105 group-hover:ring-2 group-hover:ring-electric/60 group-focus-visible:ring-2 group-focus-visible:ring-electric"
                    }`}
                  >
                    <GalleryAvatarImg src={a.src} alt="" className="size-full rounded-full" />
                    {on && (
                      <span className="absolute bottom-1 right-1 grid size-6 place-items-center rounded-full bg-electric text-on-accent shadow">
                        <Check className="size-4" />
                      </span>
                    )}
                  </span>
                  <span className={`w-full truncate text-center text-xs ${on ? "font-semibold text-white" : "text-slate-400"}`}>{a.label}</span>
                </button>
              );
            })}
          </div>
        </section>
      ))}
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
          <img src={preview} alt="Profil fotoğrafı önizlemesi" className="no-drag size-16 shrink-0 rounded-xl bg-night object-cover" {...PROTECTED_MEDIA} />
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
