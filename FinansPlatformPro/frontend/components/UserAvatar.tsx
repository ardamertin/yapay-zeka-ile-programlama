"use client";

import type { DragEvent, MouseEvent } from "react";
import { findAvatar, generatedStyleInfo, parseGeneratedAvatar, type GeneratedStyle } from "@/lib/avatars";
import { useGeneratedAvatar } from "@/lib/dicebear";
import { useMemberAvatarImage } from "@/lib/memberAvatars";

const prevent = (e: MouseEvent | DragEvent) => e.preventDefault();

/** Logo ve avatar öğeleri sürüklenmez, seçilmez ve sağ tık menüsü açmaz (`no-drag` sınıfıyla birlikte kullanılır). */
export const PROTECTED_MEDIA = { draggable: false, onDragStart: prevent, onContextMenu: prevent } as const;

/** Tarayıcıda üretilen SVG avatar; stil parçası yüklenene dek aynı boyutta yer tutucu gösterilir. */
export function GeneratedAvatarImg({ style, seed, alt, className }: {
  style: GeneratedStyle; seed: string; alt: string; className: string;
}) {
  const uri = useGeneratedAvatar(style, seed);
  if (!uri) return <div className={`${className} no-drag animate-pulse bg-night/60`} aria-label={alt || undefined} {...PROTECTED_MEDIA} />;
  // eslint-disable-next-line @next/next/no-img-element -- tarayıcıda üretilen SVG (data URI); optimizasyon gerekmez
  return <img src={uri} alt={alt} className={`${className} no-drag bg-night/60`} {...PROTECTED_MEDIA} />;
}

/**
 * Avatar önceliği: yüklenen profil fotoğrafı → seçilen çizim/emoji avatar (yalnızca kendi hesabında bilinir) → baş harfler.
 * `className` boyut ve köşe yuvarlaklığını verir (ör. "size-10 rounded-xl"). İpucu (title) gösterilmez; alt metin kalır.
 */
export function UserAvatar({ userId, hasImage, displayName, avatarId = null, className, textClass = "text-sm" }: {
  userId: number;
  hasImage?: boolean;
  displayName: string;
  avatarId?: string | null;
  className: string;
  textClass?: string;
}) {
  const photo = useMemberAvatarImage(userId, hasImage);
  if (photo) {
    // eslint-disable-next-line @next/next/no-img-element -- sunucuda yeniden kodlanmış küçük WebP (data URI)
    return <img src={photo} alt={`${displayName} profil fotoğrafı`} className={`${className} no-drag shrink-0 bg-night/60 object-cover`} {...PROTECTED_MEDIA} />;
  }
  const generated = parseGeneratedAvatar(avatarId);
  if (generated) {
    const label = generatedStyleInfo(generated.style).label;
    return <GeneratedAvatarImg style={generated.style} seed={generated.seed} alt={`${label} avatar`} className={`${className} shrink-0`} />;
  }
  const emoji = findAvatar(avatarId);
  return (
    <div
      className={`no-drag grid shrink-0 place-items-center bg-gradient-to-br font-bold text-on-accent ${className} ${textClass} ${emoji ? emoji.gradient : "from-electric to-electric-2"}`}
      role={emoji ? "img" : undefined}
      aria-label={emoji ? emoji.label : undefined}
      aria-hidden={emoji ? undefined : true}
      {...PROTECTED_MEDIA}
    >
      {emoji ? <span className="text-lg">{emoji.emoji}</span> : displayName.slice(0, 2).toLocaleUpperCase("tr-TR")}
    </div>
  );
}
