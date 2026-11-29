import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { AppProvider } from "@/components/AppContext";
import { API_BASE, FALLBACK_APP_NAME } from "@/lib/api";
import "./globals.css";

const inter = Inter({ subsets: ["latin", "latin-ext"], variable: "--font-inter" });
const jetbrains = JetBrains_Mono({ subsets: ["latin", "latin-ext"], variable: "--font-jetbrains" });

/** Marka adı sunucu tarafında da /api/v1/config'ten okunur (saatlik yenilenir); ulaşılamazsa yedek ad kullanılır. */
async function fetchBrand(): Promise<{ name: string; domain?: string }> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/config`, { next: { revalidate: 3600 }, signal: AbortSignal.timeout(3000) });
    if (res.ok) {
      const c = (await res.json()) as { app_name?: string; app_domain?: string };
      if (c.app_name) return { name: c.app_name, domain: c.app_domain };
    }
  } catch {}
  return { name: FALLBACK_APP_NAME };
}

export async function generateMetadata(): Promise<Metadata> {
  const brand = await fetchBrand();
  const title = `${brand.name} — Yapay Zekâ Destekli Finans Terminali`;
  const description = "Canlı piyasa verisi, açıklanabilir yapay zekâ, haber duygu analizi, risk analizi ve sanal portföy yönetimi.";
  return {
    title,
    description,
    applicationName: brand.name,
    ...(brand.domain ? { metadataBase: new URL(`https://${brand.domain}`) } : {}),
    openGraph: { title, description, siteName: brand.name, locale: "tr_TR", type: "website" },
  };
}

export const viewport: Viewport = { themeColor: "#060913" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="tr">
      <body className={`${inter.variable} ${jetbrains.variable} min-h-screen font-sans antialiased`}>
        <AppProvider>{children}</AppProvider>
      </body>
    </html>
  );
}
