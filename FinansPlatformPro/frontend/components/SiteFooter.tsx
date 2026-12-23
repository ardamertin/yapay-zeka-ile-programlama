"use client";

import { useState } from "react";
import { ScrollText, ShieldAlert } from "lucide-react";
import { useApp } from "./AppContext";
import { GENERATED_STYLES } from "@/lib/avatars";
import { GALLERY_CATEGORIES, GALLERY_SOURCES_URL } from "@/lib/avatarCatalog";
import { UPLOAD_NOTE } from "@/lib/avatarImage";
import { TRADINGVIEW_ATTRIBUTION } from "@/lib/signalText";

interface GallerySource {
  id: string;
  category: string;
  label: string;
  title: string;
  creator: string;
  date: string;
  source: string;
  source_url: string;
  license: string;
  license_url: string;
}

const linkClass = "underline decoration-slate-600 underline-offset-2 hover:text-white";

/** Sayfa altı: yasal uyarı ve açılır "Telif ve Lisanslar" bölümü (liste yalnızca açıldığında KAYNAKLAR.json'dan yüklenir). */
export function SiteFooter() {
  const { appName, config } = useApp();
  const [sources, setSources] = useState<GallerySource[] | null>(null);
  const [failed, setFailed] = useState(false);

  const load = () => {
    if (sources || failed) return;
    fetch(GALLERY_SOURCES_URL)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((list: GallerySource[]) => setSources(list))
      .catch(() => setFailed(true));
  };

  return (
    <footer className="border-t border-line px-4 py-4 text-[11px] leading-relaxed text-slate-500">
      <div className="mx-auto max-w-[1680px] space-y-2">
        <details
          className="mx-auto max-w-4xl rounded-lg border border-line bg-night/40 px-3 py-2 text-left"
          onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && load()}
        >
          <summary className="flex cursor-pointer list-none items-center justify-center gap-1.5 font-semibold text-slate-300">
            <ScrollText className="size-3.5" /> Telif ve Lisanslar
          </summary>
          <div className="mt-3 space-y-3 text-slate-400">
            <section>
              <h3 className="mb-1 font-semibold text-slate-300">Profil galerisi görselleri</h3>
              <p className="mb-1.5">
                Galerideki görsellerin tamamı CC0 ya da kamu malıdır; 256x256 kare olarak kırpılıp WebP biçimine dönüştürülmüştür.
              </p>
              {failed && <p className="text-rose-300">Kaynak listesi yüklenemedi.</p>}
              {!sources && !failed && <p>Yükleniyor…</p>}
              {sources &&
                GALLERY_CATEGORIES.map((c) => (
                  <div key={c.key} className="mb-1.5">
                    <p className="font-medium text-slate-300">{c.label}</p>
                    <ul className="ml-3 list-disc pl-2">
                      {sources.filter((s) => s.category === c.key).map((s) => (
                        <li key={s.id}>
                          <span className="text-slate-200">{s.label}</span>: &ldquo;{s.title}&rdquo;, {s.creator}
                          {s.date ? ` (${s.date})` : ""}.{" "}
                          <a className={linkClass} href={s.source_url} target="_blank" rel="noopener noreferrer">{s.source}</a>
                          {" · "}
                          <a className={linkClass} href={s.license_url} target="_blank" rel="noopener noreferrer">{s.license}</a>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
            </section>
            <section>
              <h3 className="mb-1 font-semibold text-slate-300">Grafik kütüphanesi</h3>
              <p>
                Fiyat grafikleri {TRADINGVIEW_ATTRIBUTION.text} ile çizilir —{" "}
                <a className={linkClass} href={TRADINGVIEW_ATTRIBUTION.url} target="_blank" rel="noopener noreferrer">{TRADINGVIEW_ATTRIBUTION.site}</a>
                {" "}(Apache 2.0 lisansı).
              </p>
            </section>
            <section>
              <h3 className="mb-1 font-semibold text-slate-300">Çizim avatarları (DiceBear)</h3>
              <ul className="ml-3 list-disc pl-2">
                {GENERATED_STYLES.map((s) => (
                  <li key={s.key}>
                    <span className="text-slate-200">{s.label}</span>: &ldquo;
                    <a className={linkClass} href={s.sourceUrl} target="_blank" rel="noopener noreferrer">{s.source}</a>
                    &rdquo;, tasarım {s.designer},{" "}
                    <a className={linkClass} href={s.licenseUrl} target="_blank" rel="noopener noreferrer">{s.license}</a>
                    {s.attributionRequired
                      ? ". Atıf zorunludur; avatarlar bu tasarımdan DiceBear ile değiştirilerek (renk ve parça varyasyonları) üretilir."
                      : " (kamu malı; atıf zorunlu değildir, teşekkür amacıyla anılmıştır)."}
                  </li>
                ))}
                <li>
                  Avatar üretim kütüphanesi:{" "}
                  <a className={linkClass} href="https://www.dicebear.com" target="_blank" rel="noopener noreferrer">DiceBear</a>{" "}
                  (kod MIT lisanslı, © Florian Körner). Avatarlar tarayıcınızda üretilir; hiçbir görsel sunucuya gönderilmez.
                </li>
              </ul>
            </section>
            <section>
              <h3 className="mb-1 font-semibold text-slate-300">Fotoğraf yükleme</h3>
              <p>{UPLOAD_NOTE}</p>
            </section>
          </div>
        </details>
        <p className="flex items-center justify-center gap-1.5 text-center">
          <ShieldAlert className="size-3.5 shrink-0" />
          <span>
            {appName} üzerindeki içerikler yapay zekâ modelleri tarafından üretilir; işlemler sanal bakiyeyle yapılır.{" "}
            <b className="text-slate-300">Yatırım tavsiyesi değildir.</b>
          </span>
        </p>
        <p className="text-center">
          © {new Date().getFullYear()} {appName}
          {config?.app_domain ? ` · ${config.app_domain}` : ""}
          {config?.version ? ` · Sürüm ${config.version}` : ""}
        </p>
      </div>
    </footer>
  );
}
