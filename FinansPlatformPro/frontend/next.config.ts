import type { NextConfig } from "next";
import { buildCsp } from "./lib/csp";

const apiUrl = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/$/, "");
// Marka yedek adı: Vercel'de APP_NAME tanımlanırsa NEXT_PUBLIC_APP_NAME'e aktarılır (asıl kaynak /api/v1/config).
const appName = process.env.NEXT_PUBLIC_APP_NAME ?? process.env.APP_NAME;

if (process.env.VERCEL_ENV === "production" && !apiUrl) {
  throw new Error("NEXT_PUBLIC_API_URL tanımlı değil. Vercel → Settings → Environment Variables bölümünden arka uç adresini ekleyin.");
}
if (!apiUrl && process.env.NODE_ENV === "production") {
  console.warn("[uyarı] NEXT_PUBLIC_API_URL tanımlı değil; arka uç adresi olarak http://localhost:8000 kullanılacak.");
}

// CSP şimdilik yalnızca rapor modunda: ihlaller tarayıcı konsoluna yazılır, hiçbir şey engellenmez.
const csp = buildCsp({
  apiUrl: apiUrl || "http://localhost:8000", // lib/api.ts → API_BASE ile aynı yedek
  recaptcha: Boolean(process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY),
  dev: process.env.NODE_ENV !== "production",
});

const securityHeaders = [
  { key: "Content-Security-Policy-Report-Only", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  env: {
    ...(apiUrl ? { NEXT_PUBLIC_API_URL: apiUrl } : {}),
    ...(appName ? { NEXT_PUBLIC_APP_NAME: appName } : {}),
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
