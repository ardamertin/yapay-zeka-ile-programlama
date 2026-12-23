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
  /** CC BY 4.0 tasarımlar atıf zorunluluğu taşır; atıf sayfa altındaki "Telif ve Lisanslar" bölümünde gösterilir. */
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

/** Kayıtlı avatar kimliği tanınmadığında (ör. kaldırılan eski emoji seti "marvel-1") kullanılan stil. */
export const DEFAULT_AVATAR_STYLE: GeneratedStyle = "thumbs";

/** Kullanıcı adından üretilen varsayılan çizim avatar; tohum boşsa "?" kullanılır, hata verilmez. */
export function defaultGeneratedAvatar(username: string): { style: GeneratedStyle; seed: string } {
  return { style: DEFAULT_AVATAR_STYLE, seed: normalizeSeed(username) || "?" };
}
