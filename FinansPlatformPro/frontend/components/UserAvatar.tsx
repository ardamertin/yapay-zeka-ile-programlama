"use client";

import { findAvatar, generatedStyleInfo, parseGeneratedAvatar, type GeneratedStyle } from "@/lib/avatars";
import { useGeneratedAvatar } from "@/lib/dicebear";
import { useMemberAvatarImage } from "@/lib/memberAvatars";

/** Tarayıcıda üretilen SVG avatar; stil parçası yüklenene dek aynı boyutta yer tutucu gösterilir. */
export function GeneratedAvatarImg({ style, seed, alt, title, className }: {
  style: GeneratedStyle; seed: string; alt: string; title?: string; className: string;
}) {
  const uri = useGeneratedAvatar(style, seed);
  if (!uri) return <div className={`${className} animate-pulse bg-night/60`} title={title} aria-label={alt || undefined} />;
  // eslint-disable-next-line @next/next/no-img-element -- tarayıcıda üretilen SVG (data URI); optimizasyon gerekmez
  return <img src={uri} alt={alt} title={title} className={`${className} bg-night/60`} />;
}

/**
 * Avatar önceliği: yüklenen profil fotoğrafı → seçilen çizim/emoji avatar (yalnızca kendi hesabında bilinir) → baş harfler.
 * `className` boyut ve köşe yuvarlaklığını verir (ör. "size-10 rounded-xl").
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
    return <img src={photo} alt={`${displayName} profil fotoğrafı`} className={`${className} shrink-0 bg-night/60 object-cover`} />;
  }
  const generated = parseGeneratedAvatar(avatarId);
  if (generated) {
    const label = generatedStyleInfo(generated.style).label;
    return (
      <GeneratedAvatarImg style={generated.style} seed={generated.seed} alt={`${label} avatar`}
        title={`${label} · ${generated.seed}`} className={`${className} shrink-0`} />
    );
  }
  const emoji = findAvatar(avatarId);
  return (
    <div
      className={`grid shrink-0 place-items-center bg-gradient-to-br font-bold text-night ${className} ${textClass} ${emoji ? emoji.gradient : "from-electric to-amber-600"}`}
      title={emoji?.label}
      aria-hidden={!emoji}
    >
      {emoji ? <span className="text-lg">{emoji.emoji}</span> : displayName.slice(0, 2).toLocaleUpperCase("tr-TR")}
    </div>
  );
}
