"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { ArrowLeftRight, Check, LogOut, Palette, ShieldCheck, UserPen, X } from "lucide-react";
import { useApp } from "./AppContext";
import { THEMES } from "@/lib/theme";
import { ProfileEditor } from "./AccountCard";
import { PROTECTED_MEDIA, UserAvatar } from "./UserAvatar";

type ItemId = "duzenle" | "degistir" | "cikis";
const ITEMS: { id: ItemId; label: string; icon: typeof UserPen; danger?: boolean }[] = [
  { id: "duzenle", label: "Profili düzenle", icon: UserPen },
  { id: "degistir", label: "Hesap değiştir", icon: ArrowLeftRight },
  { id: "cikis", label: "Çıkış yap", icon: LogOut, danger: true },
];

/** Üst çubuğun sağındaki yuvarlak avatar düğmesi ve profil menüsü (klavyeyle gezilebilir; Esc ve dışarı tıklama kapatır). */
export function ProfileMenu() {
  const { user, logout, avatarId, theme, setTheme } = useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const close = useCallback((returnFocus = true) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    itemRefs.current[0]?.focus();
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) close(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, close]);

  if (!user) return null;

  const choose = (id: ItemId) => {
    close(id === "duzenle");
    if (id === "duzenle") setEditing(true);
    else logout(); // "Hesap değiştir" şimdilik çıkış yapıp giriş ekranına götürür
  };

  const onMenuKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const items = itemRefs.current.filter(Boolean) as HTMLButtonElement[];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    const focusAt = (i: number) => items[(i + items.length) % items.length]?.focus();
    if (e.key === "ArrowDown") {
      e.preventDefault();
      focusAt(index + 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      focusAt(index - 1);
    } else if (e.key === "Home") {
      e.preventDefault();
      focusAt(0);
    } else if (e.key === "End") {
      e.preventDefault();
      focusAt(items.length - 1);
    } else if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if (e.key === "Tab") {
      close(false);
    }
  };

  return (
    <div className="relative" ref={rootRef}>
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="profil-menusu"
        aria-label="Profil menüsü"
        className={`no-drag grid size-10 place-items-center rounded-full ring-1 transition ${
          open ? "ring-2 ring-electric" : "ring-line hover:ring-electric/70"
        }`}
        {...PROTECTED_MEDIA}
      >
        <UserAvatar userId={user.id} hasImage={user.has_avatar_image} displayName={user.display_name} username={user.username} avatarId={avatarId}
          className="size-10 rounded-full" />
      </button>

      {open && (
        <div
          id="profil-menusu"
          role="menu"
          aria-label="Profil"
          onKeyDown={onMenuKey}
          className="absolute right-0 top-[calc(100%+10px)] z-[60] w-72 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-line bg-glass/95 shadow-pop backdrop-blur-xl"
        >
          <div className="flex items-center gap-3 border-b border-line bg-night/40 p-4" role="none">
            <UserAvatar userId={user.id} hasImage={user.has_avatar_image} displayName={user.display_name} username={user.username} avatarId={avatarId}
              className="size-12 rounded-full" />
            <div className="min-w-0">
              <p className="flex items-center gap-1.5 truncate font-semibold text-white">
                <span className="truncate">{user.display_name}</span>
                {user.has_password && <ShieldCheck className="size-3.5 shrink-0 text-emerald" aria-label="Güçlü şifreyle korunan hesap" />}
              </p>
              <p className="truncate text-xs text-slate-400">@{user.username}</p>
              <p className="text-[11px] text-slate-500">Yatırımcı No. {user.id}</p>
            </div>
          </div>
          <div className="p-1.5" role="none">
            {ITEMS.map((item, i) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  ref={(el) => {
                    itemRefs.current[i] = el;
                  }}
                  type="button"
                  role="menuitem"
                  tabIndex={-1}
                  onClick={() => choose(item.id)}
                  className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm outline-none transition focus-visible:bg-white/10 hover:bg-white/5 ${
                    item.danger ? "text-red-300" : "text-slate-200"
                  }`}
                >
                  <Icon className="size-4 shrink-0" /> {item.label}
                </button>
              );
            })}
          </div>
          <div className="border-t border-line p-1.5" role="group" aria-label="Tema">
            <p className="flex items-center gap-1.5 px-3 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400" role="none">
              <Palette className="size-3.5" /> Tema
            </p>
            {THEMES.map((t, j) => (
              <button
                key={t.id}
                ref={(el) => {
                  itemRefs.current[ITEMS.length + j] = el;
                }}
                type="button"
                role="menuitemradio"
                aria-checked={theme === t.id}
                tabIndex={-1}
                onClick={() => setTheme(t.id)}
                className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-200 outline-none transition focus-visible:bg-white/10 hover:bg-white/5"
              >
                <span data-theme={t.id} className="bg-accent-grad size-4 shrink-0 rounded-full ring-1 ring-line" aria-hidden />
                <span className="flex-1">{t.label}</span>
                {theme === t.id && <Check className="size-4 text-electric" aria-hidden />}
              </button>
            ))}
          </div>
        </div>
      )}

      {editing && <ProfileDialog onClose={() => {
        setEditing(false);
        buttonRef.current?.focus();
      }} />}
    </div>
  );
}

/** "Profili düzenle": avatar ve şifre ayarlarını içeren pencere (Esc ve arka plana tıklama kapatır). */
function ProfileDialog({ onClose }: { onClose: () => void }) {
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panelRef.current?.focus();
    const onKey = (e: globalThis.KeyboardEvent) => {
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

  // Başlık backdrop-filter kullandığı için pencere, başlığın içine hapsolmasın diye doğrudan <body>'ye çizilir.
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-start justify-center overflow-y-auto bg-black/60 p-4 pt-16 backdrop-blur-sm"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="profil-duzenle-baslik"
        className="card w-full max-w-md p-4 outline-none"
      >
        <div className="mb-1 flex items-center justify-between">
          <h2 id="profil-duzenle-baslik" className="card-title">
            <UserPen className="size-4 text-electric" /> Profili düzenle
          </h2>
          <button type="button" className="btn-ghost px-2 py-1" onClick={onClose} aria-label="Kapat">
            <X className="size-4" />
          </button>
        </div>
        <ProfileEditor />
      </div>
    </div>,
    document.body,
  );
}
