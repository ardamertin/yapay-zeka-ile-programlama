// Ağa çıkmayan birim testi: tema tercihleri, ilk boyama betiği, grafik paleti ve WCAG AA kontrastı.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import {
  applyPrefsToRoot, contrastRatio, DEFAULT_PREFS, mixHex, parsePrefs, prefsKey, readPalette, rgba, THEME_BOOT_SCRIPT, THEMES,
} from "./theme.ts";

const CSS = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");

/** globals.css içindeki bir tema bloğunun --t-* değişkenleri (neon, altın değerlerini ezer). */
function themeVars(id) {
  const block = (selector) => {
    const start = CSS.indexOf(selector);
    assert.ok(start >= 0, `${selector} bloğu yok`);
    const body = CSS.slice(CSS.indexOf("{", start) + 1, CSS.indexOf("}", start));
    return Object.fromEntries([...body.matchAll(/(--t-[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  };
  const base = block(`[data-theme="altin"]`);
  return id === "altin" ? base : { ...base, ...block(`[data-theme="neon"]`) };
}

function fakeRoot() {
  const attrs = {};
  const classes = new Set();
  return {
    attrs,
    classes,
    setAttribute: (n, v) => (attrs[n] = v),
    classList: { add: (c) => classes.add(c), toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) },
  };
}

function runBoot(store, { throwOnAccess = false } = {}) {
  const root = fakeRoot();
  const localStorage = {
    getItem: (k) => {
      if (throwOnAccess) throw new Error("erişim yok");
      return k in store ? store[k] : null;
    },
  };
  vm.runInNewContext(THEME_BOOT_SCRIPT, { window: { localStorage }, document: { documentElement: root } });
  return root;
}

test("tercihler profile özel anahtarda tutulur ve bozuk veri varsayılana döner", () => {
  assert.equal(prefsKey(42), "fc.prefs.42");
  assert.deepEqual(parsePrefs(null), DEFAULT_PREFS);
  assert.deepEqual(parsePrefs("{bozuk"), DEFAULT_PREFS);
  assert.deepEqual(parsePrefs('{"theme":"mor","density":"x","currency":"GBP"}'), DEFAULT_PREFS);
  assert.deepEqual(parsePrefs('{"theme":"neon","density":"compact","currency":"EUR"}'), { theme: "neon", density: "compact", currency: "EUR" });
  assert.equal(DEFAULT_PREFS.theme, "altin");
  assert.deepEqual(THEMES.map((t) => t.label), ["Altın", "Neon"]);
});

test("ilk boyama betiği oturum yokken Altın, oturumda profilin temasını uygular", () => {
  assert.equal(runBoot({}).attrs["data-theme"], "altin");
  // Giriş ekranı: başka profilin tercihi olsa bile oturum yoksa varsayılan
  assert.equal(runBoot({ "fc.prefs.7": '{"theme":"neon"}' }).attrs["data-theme"], "altin");
  const root = runBoot({ "fc.user_id": "7", "fc.token": "x", "fc.prefs.7": '{"theme":"neon","density":"compact"}' });
  assert.equal(root.attrs["data-theme"], "neon");
  assert.ok(root.classes.has("compact"));
  assert.equal(runBoot({ "fc.user_id": "7", "fc.token": "x", "fc.prefs.7": "{bozuk" }).attrs["data-theme"], "altin");
  assert.equal(runBoot({}, { throwOnAccess: true }).attrs["data-theme"], "altin");
});

test("applyPrefsToRoot temayı ve yoğunluğu kök öğeye yazar", () => {
  const root = fakeRoot();
  applyPrefsToRoot(root, { theme: "neon", density: "compact" });
  assert.equal(root.attrs["data-theme"], "neon");
  assert.ok(root.classes.has("compact"));
  applyPrefsToRoot(root, { theme: "altin", density: "normal" });
  assert.equal(root.attrs["data-theme"], "altin");
  assert.ok(!root.classes.has("compact"));
});

test("grafik paleti iki temada da CSS değişkenlerinden eksiksiz okunur", () => {
  for (const { id } of THEMES) {
    const vars = themeVars(id);
    const p = readPalette((name) => vars[name] ?? "");
    assert.equal(p.bg, vars["--t-bg"]);
    for (const value of Object.values(p)) assert.match(value, /^#[0-9a-f]{6}$/i, `${id}: ${value}`);
  }
  assert.throws(() => readPalette(() => ""), /tanımsız/);
  assert.equal(rgba("#0ecb81", 0.35), "rgba(14,203,129,0.35)");
  assert.equal(mixHex("#ffffff", "#000000", 0.5), "#808080");
});

test("globals.css'te tema değişkenleri dışında sabit renk yoktur", () => {
  const outsideThemes = CSS.replace(/(:root,\s*)?\[data-theme="(altin|neon)"\]\s*\{[^}]*\}/g, "");
  assert.doesNotMatch(outsideThemes, /#[0-9a-f]{3,8}\b|rgba?\(/i);
});

test("Altın temasının istenen Binance tarzı tonları korunur", () => {
  const v = themeVars("altin");
  assert.deepEqual(
    [v["--t-bg"], v["--t-card"], v["--t-line"], v["--t-accent"], v["--t-fg"], v["--t-muted"], v["--t-up"], v["--t-down"]].map((x) => x.toUpperCase()),
    ["#0B0E11", "#181A20", "#2B3139", "#FCD535", "#EAECEF", "#848E9C", "#0ECB81", "#F6465D"],
  );
});

const PAIRS = [
  ["--t-fg", "--t-bg"], ["--t-fg", "--t-card"], ["--t-fg-2", "--t-card"],
  ["--t-muted", "--t-bg"], ["--t-muted", "--t-card"],
  ["--t-accent", "--t-card"], ["--t-up", "--t-card"], ["--t-down", "--t-card"],
  ["--t-on-accent", "--t-accent"], ["--t-on-accent", "--t-accent-from"], ["--t-on-accent", "--t-accent-to"],
  ["--t-on-signal", "--t-up"], ["--t-on-signal", "--t-down"],
];

test("her iki temada metin/zemin kontrastı WCAG AA (≥ 4.5:1)", () => {
  const rows = [];
  for (const { id } of THEMES) {
    const v = themeVars(id);
    for (const [fg, bg] of PAIRS) {
      const ratio = contrastRatio(v[fg], v[bg]);
      rows.push(`${id.padEnd(6)} ${fg.padEnd(14)} / ${bg.padEnd(16)} ${ratio.toFixed(2)}`);
      assert.ok(ratio >= 4.5, `${id}: ${fg} (${v[fg]}) / ${bg} (${v[bg]}) = ${ratio.toFixed(2)}`);
    }
  }
  if (process.env.KONTRAST_TABLOSU) console.log(rows.join("\n"));
});
