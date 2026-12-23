"use client";

import { useEffect, useSyncExternalStore } from "react";
import { api } from "./api";
import { isSafeImageDataUri } from "./avatarImage";

// Üyelerin profil fotoğrafları liste yanıtlarına eklenmez; gerektiğinde tek tek ayrı uçtan çekilip bellekte tutulur.
const images = new Map<number, string | null>();
const inflight = new Map<number, Promise<void>>();
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Kaydetme/kaldırma sonrası yerel önbelleği günceller (yeniden istek atılmaz). */
export function primeMemberAvatar(userId: number, image: string | null) {
  images.set(userId, isSafeImageDataUri(image) ? image : null);
  emit();
}

function load(userId: number) {
  if (images.has(userId) || inflight.has(userId)) return;
  const p = api<{ image: string | null }>(`/api/v1/users/${userId}/avatar-image`)
    .then((r) => primeMemberAvatar(userId, r.image))
    .catch(() => undefined) // görsel alınamazsa baş harfler gösterilmeye devam eder
    .finally(() => inflight.delete(userId));
  inflight.set(userId, p);
}

/** Üyenin profil fotoğrafı (yalnızca güvenli data URI) ya da null. `hasImage` false ise hiç istek atılmaz. */
export function useMemberAvatarImage(userId: number | null | undefined, hasImage: boolean | undefined): string | null {
  const image = useSyncExternalStore(
    subscribe,
    () => (userId != null ? images.get(userId) ?? null : null),
    () => null,
  );
  useEffect(() => {
    if (userId == null) return;
    if (hasImage) load(userId);
    else if (images.get(userId)) primeMemberAvatar(userId, null);
  }, [userId, hasImage]);
  return hasImage ? image : null;
}
