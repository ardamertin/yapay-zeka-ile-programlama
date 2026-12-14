// Ağa çıkmayan birim testi: "Kim giriş yapıyor?" listesi yalnızca dört güvenli alanı saklar.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  MAX_RECENT_ACCOUNTS, parseRecentAccounts, readRecentAccounts, RECENT_ACCOUNTS_KEY, removeRecentAccount,
  sanitizeRecentAccount, upsertRecentAccount, writeRecentAccounts,
} from "./recentAccounts.ts";
import { nextFocusIndex } from "./focusTrap.ts";

const memory = () => {
  const data = new Map();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, String(v)), removeItem: (k) => data.delete(k) };
};

test("anahtar fc.recentAccounts'tur", () => assert.equal(RECENT_ACCOUNTS_KEY, "fc.recentAccounts"));

test("şifre, belirteç ve diğer alanlar hiçbir koşulda saklanmaz", () => {
  const store = memory();
  const list = upsertRecentAccount([], {
    id: 7, username: "arda_34", display_name: "Arda", avatar_id: "img:uzay:saturn",
    token: "gizli.belirtec", password: "Yildiz7Kule", balances: { TRY: 1 }, avatar_image: "data:image/webp;base64,AAA",
  });
  writeRecentAccounts(store, list);
  const raw = store.data.get(RECENT_ACCOUNTS_KEY);
  assert.deepEqual(JSON.parse(raw), [{ id: 7, username: "arda_34", display_name: "Arda", avatar_id: "img:uzay:saturn" }]);
  for (const word of ["gizli", "Yildiz7Kule", "token", "password", "balances", "base64"]) assert.ok(!raw.includes(word), word);
});

test("son giriş yapan başa alınır, tekrar etmez ve en fazla 6 hesap tutulur", () => {
  let list = [];
  for (let i = 1; i <= 8; i++) list = upsertRecentAccount(list, { id: i, username: `uye_${i}`, display_name: `Üye ${i}`, avatar_id: null });
  assert.equal(list.length, MAX_RECENT_ACCOUNTS);
  assert.deepEqual(list.map((a) => a.id), [8, 7, 6, 5, 4, 3]);
  list = upsertRecentAccount(list, { id: 5, username: "uye_5", display_name: "Yeni Ad", avatar_id: "db:thumbs:x" });
  assert.deepEqual(list.map((a) => a.id), [5, 8, 7, 6, 4, 3]);
  assert.equal(list[0].display_name, "Yeni Ad");
  assert.deepEqual(removeRecentAccount(list, 5).map((a) => a.id), [8, 7, 6, 4, 3]);
});

test("bozuk ya da zararlı kayıtlar ayıklanır", () => {
  assert.deepEqual(parseRecentAccounts("{bozuk"), []);
  assert.deepEqual(parseRecentAccounts('{"id":1}'), []);
  const raw = JSON.stringify([
    { id: 1, username: "iyi_uye", display_name: "<script>", avatar_id: "javascript:alert(1)" },
    { id: "2", username: "metin_id" }, { id: 3, username: "a b" }, { id: 1, username: "iyi_uye" },
  ]);
  assert.deepEqual(parseRecentAccounts(raw), [{ id: 1, username: "iyi_uye", display_name: "iyi_uye", avatar_id: null }]);
  assert.equal(sanitizeRecentAccount(null), null);
});

test("depolama erişilemezse boş liste döner, hata fırlatılmaz; boş liste anahtarı siler", () => {
  const broken = { getItem: () => { throw new Error("erişim yok"); }, setItem: () => { throw new Error("dolu"); }, removeItem: () => {} };
  assert.deepEqual(readRecentAccounts(broken), []);
  assert.doesNotThrow(() => writeRecentAccounts(broken, []));
  const store = memory();
  store.setItem(RECENT_ACCOUNTS_KEY, "[]");
  writeRecentAccounts(store, []);
  assert.equal(store.data.has(RECENT_ACCOUNTS_KEY), false);
});

test("odak tuzağı: Tab sonda başa, Shift+Tab başta sona döner", () => {
  assert.equal(nextFocusIndex(2, 3, false), 0);
  assert.equal(nextFocusIndex(0, 3, true), 2);
  assert.equal(nextFocusIndex(1, 3, false), 2);
  assert.equal(nextFocusIndex(-1, 3, false), 0);
  assert.equal(nextFocusIndex(-1, 3, true), 2);
  assert.equal(nextFocusIndex(0, 0, false), null);
});
