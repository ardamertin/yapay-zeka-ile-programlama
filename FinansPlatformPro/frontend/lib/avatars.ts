export type AvatarCategory = "marvel" | "disney" | "dizi" | "anime";

export interface AvatarOption {
  id: string;
  category: AvatarCategory;
  label: string;
  emoji: string;
  gradient: string;
}

export const AVATAR_CATEGORIES: { key: AvatarCategory; label: string }[] = [
  { key: "marvel", label: "Süper Kahraman" },
  { key: "disney", label: "Masal" },
  { key: "dizi", label: "Dizi" },
  { key: "anime", label: "Anime" },
];

/** 24 avatar: her kategoride 6 tane. Telif hakkı taşıyan görseller yerine temsili emoji + gradyan kullanılır. */
export const AVATARS: AvatarOption[] = [
  { id: "marvel-1", category: "marvel", label: "Örümcek Kahraman", emoji: "🕷️", gradient: "from-red-600 to-blue-700" },
  { id: "marvel-2", category: "marvel", label: "Çelik Yürek", emoji: "🦾", gradient: "from-red-500 to-yellow-500" },
  { id: "marvel-3", category: "marvel", label: "Fırtına Tanrısı", emoji: "⚡", gradient: "from-sky-500 to-indigo-700" },
  { id: "marvel-4", category: "marvel", label: "Yeşil Dev", emoji: "💪", gradient: "from-green-600 to-emerald-800" },
  { id: "marvel-5", category: "marvel", label: "Kalkan Taşıyıcı", emoji: "🛡️", gradient: "from-blue-600 to-red-600" },
  { id: "marvel-6", category: "marvel", label: "Mor İstilacı", emoji: "🟣", gradient: "from-purple-700 to-fuchsia-900" },
  { id: "disney-1", category: "disney", label: "Büyülü Şato", emoji: "🏰", gradient: "from-pink-500 to-indigo-500" },
  { id: "disney-2", category: "disney", label: "Sihirli Fare", emoji: "🐭", gradient: "from-red-500 to-black" },
  { id: "disney-3", category: "disney", label: "Kardan Dost", emoji: "❄️", gradient: "from-cyan-400 to-blue-600" },
  { id: "disney-4", category: "disney", label: "Orman Kralı", emoji: "🦁", gradient: "from-amber-500 to-orange-700" },
  { id: "disney-5", category: "disney", label: "Dilek Lambası", emoji: "🧞", gradient: "from-sky-400 to-violet-600" },
  { id: "disney-6", category: "disney", label: "Deniz Kızı", emoji: "🐚", gradient: "from-teal-400 to-purple-500" },
  { id: "dizi-1", category: "dizi", label: "Ejderha Tahtı", emoji: "🐉", gradient: "from-slate-600 to-red-800" },
  { id: "dizi-2", category: "dizi", label: "Laboratuvar Ustası", emoji: "🧪", gradient: "from-green-500 to-lime-700" },
  { id: "dizi-3", category: "dizi", label: "Gizemli Dedektif", emoji: "🕵️", gradient: "from-stone-500 to-neutral-800" },
  { id: "dizi-4", category: "dizi", label: "Taç Varisi", emoji: "👑", gradient: "from-yellow-500 to-amber-700" },
  { id: "dizi-5", category: "dizi", label: "Tersine Dünya", emoji: "🌀", gradient: "from-red-600 to-slate-900" },
  { id: "dizi-6", category: "dizi", label: "Casusluk Oyunu", emoji: "🎭", gradient: "from-indigo-600 to-slate-800" },
  { id: "anime-1", category: "anime", label: "Ninja Yolu", emoji: "🍥", gradient: "from-orange-500 to-amber-700" },
  { id: "anime-2", category: "anime", label: "Kılıç Ustası", emoji: "⚔️", gradient: "from-slate-500 to-blue-800" },
  { id: "anime-3", category: "anime", label: "Şövalye Ruhu", emoji: "🥷", gradient: "from-purple-600 to-slate-900" },
  { id: "anime-4", category: "anime", label: "Sakura Rüzgârı", emoji: "🌸", gradient: "from-pink-400 to-rose-600" },
  { id: "anime-5", category: "anime", label: "Deniz Korsanı", emoji: "🏴‍☠️", gradient: "from-red-700 to-stone-900" },
  { id: "anime-6", category: "anime", label: "Titan Avcısı", emoji: "👹", gradient: "from-emerald-600 to-slate-800" },
];

export function findAvatar(id: string | null): AvatarOption | null {
  return AVATARS.find((a) => a.id === id) ?? null;
}

// ------------------------------------------------------------------ istemcide üretilen çizim avatarlar (DiceBear)
// Avatar tarayıcıda SVG olarak üretilir; dışarıya ağ çağrısı yapılmaz. Kayıt yalnızca "db:<stil>:<tohum>" metnidir
// ve mevcut avatar kimliğiyle aynı yerde (tarayıcıda, kullanıcıya özel) saklanır; SVG hiçbir yere gönderilmez.

export type GeneratedStyle = "lorelei" | "notionists" | "openPeeps" | "thumbs" | "adventurer" | "micah";

export interface GeneratedStyleInfo {
  key: GeneratedStyle;
  label: string;
  /** Tasarımın lisansı (paketin LICENSE dosyasındaki "Design" bölümü). */
  license: "CC0 1.0" | "CC BY 4.0";
  licenseUrl: string;
  designer: string;
  source: string;
  sourceUrl: string;
  /** CC BY 4.0 tasarımlar atıf zorunluluğu taşır; atıf "Lisanslar ve atıflar" bölümünde gösterilir. */
  attributionRequired: boolean;
}

const CC0 = { license: "CC0 1.0", licenseUrl: "https://creativecommons.org/publicdomain/zero/1.0/", attributionRequired: false } as const;
const CC_BY = { license: "CC BY 4.0", licenseUrl: "https://creativecommons.org/licenses/by/4.0/", attributionRequired: true } as const;

export const GENERATED_STYLES: GeneratedStyleInfo[] = [
  { key: "lorelei", label: "Zarif Portre", designer: "Lisa Wischofsky", source: "Lorelei",
    sourceUrl: "https://www.figma.com/community/file/1198749693280469639", ...CC0 },
  { key: "notionists", label: "Çizgi Not", designer: "Zoish", source: "Notionists",
    sourceUrl: "https://heyzoish.gumroad.com/l/notionists", ...CC0 },
  { key: "openPeeps", label: "Eskiz İnsanlar", designer: "Pablo Stanley", source: "Open Peeps",
    sourceUrl: "https://www.openpeeps.com/", ...CC0 },
  { key: "thumbs", label: "Neşeli Şekil", designer: "DiceBear", source: "Thumbs", sourceUrl: "https://www.dicebear.com", ...CC0 },
  { key: "adventurer", label: "Maceracı", designer: "Lisa Wischofsky", source: "Adventurer",
    sourceUrl: "https://www.figma.com/community/file/1184595184137881796", ...CC_BY },
  { key: "micah", label: "Minimal Portre", designer: "Micah Lanier", source: "Avatar Illustration System",
    sourceUrl: "https://www.figma.com/community/file/829741575478342595", ...CC_BY },
];

export const GENERATED_PREFIX = "db:";
export const MAX_SEED_LENGTH = 40;

/** Tohumu güvenli ve kısa tutar: baştaki/sondaki boşluklar atılır, kontrol karakterleri silinir, en çok 40 karakter. */
export function normalizeSeed(seed: string): string {
  return seed.replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, MAX_SEED_LENGTH);
}

export function isGeneratedStyle(value: string): value is GeneratedStyle {
  return GENERATED_STYLES.some((s) => s.key === value);
}

/** Stil + tohumu avatar kimliği metnine çevirir; geçersizse null. */
export function encodeGeneratedAvatar(style: string, seed: string): string | null {
  const clean = normalizeSeed(seed);
  if (!isGeneratedStyle(style) || !clean) return null;
  return `${GENERATED_PREFIX}${style}:${encodeURIComponent(clean)}`;
}

/** Avatar kimliği bir üretilmiş avatarsa stil ve tohumu döner; değilse ya da bozuksa null. */
export function parseGeneratedAvatar(id: string | null): { style: GeneratedStyle; seed: string } | null {
  if (!id || !id.startsWith(GENERATED_PREFIX)) return null;
  const rest = id.slice(GENERATED_PREFIX.length);
  const sep = rest.indexOf(":");
  if (sep <= 0) return null;
  const style = rest.slice(0, sep);
  let seed: string;
  try {
    seed = normalizeSeed(decodeURIComponent(rest.slice(sep + 1)));
  } catch {
    return null;
  }
  return isGeneratedStyle(style) && seed ? { style, seed } : null;
}

export function generatedStyleInfo(style: GeneratedStyle): GeneratedStyleInfo {
  return GENERATED_STYLES.find((s) => s.key === style)!;
}

const SEED_ADJECTIVES = ["Cesur", "Sakin", "Neşeli", "Bilge", "Hızlı", "Parlak", "Gizemli", "Kararlı", "Meraklı", "Sabırlı"];
const SEED_NOUNS = ["Kartal", "Boğa", "Ayı", "Tilki", "Şahin", "Yunus", "Kaplan", "Baykuş", "Kurt", "Ceylan"];

/** "Cesur Kartal 42" biçiminde rastgele Türkçe tohum; `random` testte sabitlenebilir. */
export function randomSeed(random: () => number = Math.random): string {
  const pick = <T,>(list: T[]) => list[Math.floor(random() * list.length) % list.length];
  return `${pick(SEED_ADJECTIVES)} ${pick(SEED_NOUNS)} ${Math.floor(random() * 100)}`;
}
