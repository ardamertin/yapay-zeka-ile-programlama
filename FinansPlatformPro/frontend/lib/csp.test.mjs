// Ağa çıkmayan birim testi: Content-Security-Policy (rapor modu) metni.
import { test } from "node:test";
import assert from "node:assert/strict";
import { apiOrigin, buildCsp } from "./csp.ts";

const parse = (csp) => Object.fromEntries(csp.split("; ").map((d) => { const [k, ...v] = d.split(" "); return [k, v]; }));

test("temel yönergeler", () => {
  const d = parse(buildCsp({ apiUrl: "https://api.ornek.com.tr/", recaptcha: false, dev: false }));
  assert.deepEqual(d["default-src"], ["'self'"]);
  assert.deepEqual(d["connect-src"], ["'self'", "https://api.ornek.com.tr"]);
  assert.deepEqual(d["img-src"], ["'self'", "data:", "blob:"]);
  assert.deepEqual(d["object-src"], ["'none'"]);
  assert.deepEqual(d["base-uri"], ["'self'"]);
  assert.deepEqual(d["frame-ancestors"], ["'none'"]);
  assert.deepEqual(d["frame-src"], ["'none'"]);
  assert.ok(!d["script-src"].includes("'unsafe-eval'"));
  assert.ok(!d["script-src"].some((s) => s.includes("google")));
});

test("reCAPTCHA yalnızca açıkken ve yalnızca Google yollarıyla eklenir", () => {
  const d = parse(buildCsp({ apiUrl: "http://localhost:8000", recaptcha: true, dev: false }));
  assert.deepEqual(d["script-src"].filter((s) => s.startsWith("https://")), ["https://www.google.com/recaptcha/", "https://www.gstatic.com/recaptcha/"]);
  assert.deepEqual(d["frame-src"], ["https://www.google.com/recaptcha/", "https://recaptcha.google.com/recaptcha/"]);
});

test("geliştirmede unsafe-eval, geçersiz API adresinde yalnızca 'self'", () => {
  const d = parse(buildCsp({ apiUrl: "yok", recaptcha: false, dev: true }));
  assert.ok(d["script-src"].includes("'unsafe-eval'"));
  assert.deepEqual(d["connect-src"], ["'self'"]);
  assert.equal(apiOrigin("http://localhost:8000/api"), "http://localhost:8000");
});
