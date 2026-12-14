"use client";

import { useEffect, useState } from "react";
import type { Style } from "@dicebear/core";
import type { GeneratedStyle } from "./avatars";

// Her stil yalnızca gerektiğinde ayrı bir parça olarak yüklenir; ilk sayfa yüküne eklenmez.
// Avatar tarayıcıda SVG olarak üretilir, dışarıya ağ çağrısı yapılmaz.
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- her stilin seçenek tipi farklı; yalnızca tohum + köşe yarıçapı verilir
type AnyStyle = Style<any>;
const LOADERS: Record<GeneratedStyle, () => Promise<AnyStyle>> = {
  lorelei: () => import("@dicebear/lorelei"),
  notionists: () => import("@dicebear/notionists"),
  openPeeps: () => import("@dicebear/open-peeps"),
  thumbs: () => import("@dicebear/thumbs"),
  adventurer: () => import("@dicebear/adventurer"),
  micah: () => import("@dicebear/micah"),
};

const cache = new Map<string, string>();
const cacheKey = (style: GeneratedStyle, seed: string) => `${style}\u0000${seed}`;

/** Avatarı üretip <img> için data URI döner; sonuç önbelleğe alınır. */
export async function loadGeneratedAvatarUri(style: GeneratedStyle, seed: string): Promise<string> {
  const key = cacheKey(style, seed);
  const hit = cache.get(key);
  if (hit) return hit;
  const [{ createAvatar }, styleModule] = await Promise.all([import("@dicebear/core"), LOADERS[style]()]);
  const uri = createAvatar(styleModule, { seed, radius: 12 }).toDataUri();
  if (cache.size > 200) cache.clear();
  cache.set(key, uri);
  return uri;
}

/** Üretilen avatarın data URI'si; stil yüklenirken null. */
export function useGeneratedAvatar(style: GeneratedStyle, seed: string): string | null {
  const [uri, setUri] = useState<string | null>(() => cache.get(cacheKey(style, seed)) ?? null);
  useEffect(() => {
    let alive = true;
    const hit = cache.get(cacheKey(style, seed));
    if (hit) {
      setUri(hit);
      return;
    }
    loadGeneratedAvatarUri(style, seed)
      .then((u) => alive && setUri(u))
      .catch(() => alive && setUri(null));
    return () => {
      alive = false;
    };
  }, [style, seed]);
  return uri;
}
