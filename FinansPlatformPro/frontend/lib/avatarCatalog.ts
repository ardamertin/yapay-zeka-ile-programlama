// Bu dosya avatar galerisinin kataloğudur. Görseller yalnızca CC0 / kamu malı kaynaklardandır;
// her görselin başlığı, yaratıcısı, kaynağı ve lisansı public/avatars/KAYNAKLAR.json içindedir.

export type GalleryCategory = "mitoloji" | "masal" | "hayvanlar" | "uzay" | "sanat" | "finans";

export interface GalleryAvatar {
  id: string;
  category: GalleryCategory;
  slug: string;
  label: string;
  src: string;
}

export const GALLERY_PREFIX = "img:";
export const GALLERY_SOURCES_URL = "/avatars/KAYNAKLAR.json";

export const GALLERY_CATEGORIES: { key: GalleryCategory; label: string }[] = [
  { key: "mitoloji", label: "Mitoloji ve Efsane" },
  { key: "masal", label: "Masal Kitapları" },
  { key: "hayvanlar", label: "Hayvanlar" },
  { key: "uzay", label: "Uzay" },
  { key: "sanat", label: "Sanat" },
  { key: "finans", label: "Finans" },
];

const ITEMS: [GalleryCategory, string, string][] = [
  ["mitoloji", "medusa", "Medusa"],
  ["mitoloji", "pegasus", "Pegasus ve Bellerofon"],
  ["mitoloji", "herakles", "Herakles ve Nemea Aslanı"],
  ["mitoloji", "sfenks", "Hatşepsut Sfenksi"],
  ["mitoloji", "tek-boynuz", "Tek Boynuzlu At"],
  ["mitoloji", "ejderha", "Ejderha"],
  ["masal", "cheshire-kedisi", "Cheshire Kedisi"],
  ["masal", "beyaz-tavsan", "Beyaz Tavşan"],
  ["masal", "sapkaci", "Şapkacı"],
  ["masal", "tirtil", "Alice ve Tırtıl"],
  ["masal", "cizmeli-kedi", "Çizmeli Kedi"],
  ["masal", "kirmizi-baslikli-kiz", "Kırmızı Başlıklı Kız"],
  ["hayvanlar", "gergedan", "Gergedan"],
  ["hayvanlar", "baykus", "Baykuş ve Kırlangıçlar"],
  ["hayvanlar", "horoz", "Horoz ve Tavuk"],
  ["hayvanlar", "kaplan", "Kaplan"],
  ["hayvanlar", "turnalar", "İki Turna"],
  ["hayvanlar", "kedi-kusu", "Kedi Kuşu"],
  ["uzay", "dunya-dogusu", "Dünya Doğuşu"],
  ["uzay", "mavi-bilye", "Mavi Bilye"],
  ["uzay", "saturn", "Satürn"],
  ["uzay", "gunes", "Güneş"],
  ["uzay", "pluton", "Plüton"],
  ["uzay", "neptun", "Neptün"],
  ["sanat", "bugday-tarlasi", "Selvili Buğday Tarlası"],
  ["sanat", "buyuk-dalga", "Büyük Dalga"],
  ["sanat", "nehir-kivrimi", "Nehir Kıvrımı"],
  ["sanat", "elmalar", "Elmalı Natürmort"],
  ["sanat", "aycicekleri", "Ayçiçekleri"],
  ["sanat", "sonbahar", "Catskill'de Sonbahar"],
  ["finans", "boga", "Boğa Heykeli"],
  ["finans", "ayi", "Ayı"],
  ["finans", "baykus-sikkesi", "Atina Baykuşlu Sikke"],
  ["finans", "kroisos-sikkesi", "Kroisos Altın Sikkesi"],
  ["finans", "yeni-borsa", "Yeni Borsa"],
  ["finans", "wall-street", "Wall Street, 1848"],
];

export const GALLERY_AVATARS: GalleryAvatar[] = ITEMS.map(([category, slug, label]) => ({
  id: `${GALLERY_PREFIX}${category}:${slug}`,
  category,
  slug,
  label,
  src: `/avatars/${category}/${slug}.webp`,
}));

/** `img:<kategori>:<slug>` kimliğini katalogda arar; tanınmayan ya da bozuk kimlikte null döner. */
export function findGalleryAvatar(id: string | null | undefined): GalleryAvatar | null {
  if (!id || !id.startsWith(GALLERY_PREFIX)) return null;
  return GALLERY_AVATARS.find((a) => a.id === id) ?? null;
}

export function galleryByCategory(category: GalleryCategory): GalleryAvatar[] {
  return GALLERY_AVATARS.filter((a) => a.category === category);
}
