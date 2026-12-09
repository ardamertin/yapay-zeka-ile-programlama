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
