import type { DisplayCurrency } from "./currency";

export type ThemeId = "altin" | "neon";
export type Density = "normal" | "compact";

export const THEMES: { id: ThemeId; label: string }[] = [
  { id: "altin", label: "Altın" },
  { id: "neon", label: "Neon" },
];
export const DEFAULT_THEME: ThemeId = "altin";

/** Profile özel görünüm tercihleri: `fc.prefs.<userId>` anahtarında JSON olarak saklanır. */
export interface Prefs {
  theme: ThemeId;
  density: Density;
  currency: DisplayCurrency;
}

export const DEFAULT_PREFS: Prefs = { theme: DEFAULT_THEME, density: "normal", currency: "TRY" };
export const PREFS_PREFIX = "fc.prefs.";
export const USER_KEY = "fc.user_id";
export const TOKEN_KEY = "fc.token";

export const prefsKey = (userId: number | string) => `${PREFS_PREFIX}${userId}`;

export function parsePrefs(raw: string | null | undefined): Prefs {
  let p: Partial<Record<keyof Prefs, unknown>> = {};
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    if (parsed && typeof parsed === "object") p = parsed as typeof p;
  } catch {}
  return {
    theme: p.theme === "neon" || p.theme === "altin" ? p.theme : DEFAULT_PREFS.theme,
    density: p.density === "compact" ? "compact" : "normal",
    currency: p.currency === "USD" || p.currency === "EUR" || p.currency === "TRY" ? p.currency : DEFAULT_PREFS.currency,
  };
}

/** Kök öğeye temayı ve yoğunluğu uygular (ilk boyamadan önceki betik ile aynı sonucu verir). */
export function applyPrefsToRoot(root: { setAttribute(n: string, v: string): void; classList: { toggle(c: string, on: boolean): void } }, prefs: Pick<Prefs, "theme" | "density">) {
  root.setAttribute("data-theme", prefs.theme);
  root.classList.toggle("compact", prefs.density === "compact");
}

/** Tarayıcı çubuğu rengi (viewport themeColor): her temanın arka planı (`--t-bg`) ile aynıdır. */
export const THEME_COLORS: Record<ThemeId, string> = { altin: "#0b0e11", neon: "#070814" };

interface MetaHost {
  querySelectorAll(selector: string): ArrayLike<{ setAttribute(n: string, v: string): void }>;
  createElement(tag: "meta"): { setAttribute(n: string, v: string): void };
  head: { appendChild(node: unknown): unknown } | null;
}

/** `<meta name="theme-color">` içeriğini temaya göre günceller; etiket yoksa oluşturur. */
export function applyThemeColor(doc: MetaHost, theme: ThemeId): void {
  const color = THEME_COLORS[theme] ?? THEME_COLORS[DEFAULT_THEME];
  const metas = doc.querySelectorAll('meta[name="theme-color"]');
  for (let i = 0; i < metas.length; i++) metas[i].setAttribute("content", color);
  if (metas.length === 0 && doc.head) {
    const meta = doc.createElement("meta");
    meta.setAttribute("name", "theme-color");
    meta.setAttribute("content", color);
    doc.head.appendChild(meta);
  }
}

/**
 * İlk boyamadan önce çalışan satır içi betik (FOUC önleme). Kayıtlı oturum varsa o profilin temasını,
 * yoksa (giriş ekranı) varsayılan "Altın" temasını uygular. Depolama erişilemezse sessizce varsayılana döner.
 */
export const THEME_BOOT_SCRIPT = `(function(){var t=${JSON.stringify(DEFAULT_THEME)},c=false;try{var s=window.localStorage,u=s.getItem(${JSON.stringify(USER_KEY)});if(u&&s.getItem(${JSON.stringify(TOKEN_KEY)})){var p=JSON.parse(s.getItem(${JSON.stringify(PREFS_PREFIX)}+u)||"{}")||{};if(p.theme==="neon"||p.theme==="altin")t=p.theme;c=p.density==="compact";}}catch(e){}var r=document.documentElement;r.setAttribute("data-theme",t);if(c)r.classList.add("compact");try{var k=${JSON.stringify(THEME_COLORS)}[t],m=document.querySelectorAll('meta[name="theme-color"]');for(var i=0;i<m.length;i++)m[i].setAttribute("content",k);if(!m.length){var e=document.createElement("meta");e.setAttribute("name","theme-color");e.setAttribute("content",k);document.head.appendChild(e);}}catch(e){}})();`;

/* ---------- Renk yardımcıları (grafikler ve kontrast denetimi) ---------- */

export function hexToRgb(hex: string): [number, number, number] {
  let h = hex.trim().replace(/^#/, "");
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  if (!/^[0-9a-fA-F]{6}$/.test(h)) throw new Error(`Geçersiz renk: ${hex}`);
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
}

const toHex = (n: number) => Math.round(Math.max(0, Math.min(255, n))).toString(16).padStart(2, "0");

export function rgba(hex: string, alpha: number): string {
  const [r, g, b] = hexToRgb(hex);
  return `rgba(${r},${g},${b},${alpha})`;
}

/** `a` rengini `t` oranında `b` üzerine karıştırır (opak sonuç). */
export function mixHex(a: string, b: string, t: number): string {
  const x = hexToRgb(a);
  const y = hexToRgb(b);
  return `#${x.map((v, i) => toHex(y[i] + (v - y[i]) * t)).join("")}`;
}

function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG 2.x kontrast oranı (1–21). */
export function contrastRatio(fg: string, bg: string): number {
  const a = luminance(fg);
  const b = luminance(bg);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

/* ---------- Grafik paleti: CSS tema değişkenlerinden okunur ---------- */

export interface ChartPalette {
  bg: string;
  card: string;
  line: string;
  fg: string;
  muted: string;
  accent: string;
  up: string;
  down: string;
  chart1: string;
  chart2: string;
  chart3: string;
}

const PALETTE_VARS: Record<keyof ChartPalette, string> = {
  bg: "--t-bg",
  card: "--t-card",
  line: "--t-line",
  fg: "--t-fg",
  muted: "--t-muted",
  accent: "--t-accent",
  up: "--t-up",
  down: "--t-down",
  chart1: "--t-chart-1",
  chart2: "--t-chart-2",
  chart3: "--t-chart-3",
};

/** `read` bir CSS değişkeninin değerini döndürür (tarayıcıda getComputedStyle). */
export function readPalette(read: (name: string) => string): ChartPalette {
  const out = {} as ChartPalette;
  for (const [key, name] of Object.entries(PALETTE_VARS) as [keyof ChartPalette, string][]) {
    const value = read(name).trim();
    if (!value) throw new Error(`Tema değişkeni tanımsız: ${name}`);
    out[key] = value;
  }
  return out;
}
