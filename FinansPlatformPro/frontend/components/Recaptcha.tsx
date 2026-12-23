"use client";

import { useEffect, useRef, useState } from "react";

/** Google reCAPTCHA v2 site anahtarı — tanımlı değilse widget gösterilmez (geliştirme ortamı). */
export const RECAPTCHA_SITE_KEY = process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY ?? "";

interface GreCaptcha {
  render: (el: HTMLElement, opts: Record<string, unknown>) => number;
  reset: (id?: number) => void;
}
declare global {
  interface Window {
    grecaptcha?: GreCaptcha & { ready?: (cb: () => void) => void };
    __recaptchaOnLoad?: () => void;
  }
}

let scriptPromise: Promise<void> | null = null;

function loadScript(): Promise<void> {
  if (typeof window === "undefined") return Promise.reject(new Error("tarayıcı yok"));
  if (window.grecaptcha?.render) return Promise.resolve();
  if (!scriptPromise) {
    scriptPromise = new Promise<void>((resolve, reject) => {
      window.__recaptchaOnLoad = () => resolve();
      const s = document.createElement("script");
      s.src = "https://www.google.com/recaptcha/api.js?onload=__recaptchaOnLoad&render=explicit&hl=tr";
      s.async = true;
      s.defer = true;
      s.onerror = () => {
        scriptPromise = null;
        reject(new Error("reCAPTCHA yüklenemedi"));
      };
      document.head.appendChild(s);
    });
  }
  return scriptPromise;
}

/**
 * "Ben robot değilim" kutusu. Her başarılı doğrulamada `onToken(token)`, süresi dolunca `onToken(null)` çağrılır.
 * Belirteçler tek kullanımlıktır: her gönderimden sonra `key` değiştirilerek widget yeniden oluşturulmalıdır.
 */
export function Recaptcha({ onToken }: { onToken: (token: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const callback = useRef(onToken);
  callback.current = onToken;
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!RECAPTCHA_SITE_KEY) return;
    let cancelled = false;
    loadScript()
      .then(() => {
        if (cancelled || !box.current || !window.grecaptcha) return;
        box.current.innerHTML = "";
        const target = document.createElement("div");
        box.current.appendChild(target);
        window.grecaptcha.render(target, {
          sitekey: RECAPTCHA_SITE_KEY,
          theme: "dark",
          callback: (token: string) => callback.current(token),
          "expired-callback": () => callback.current(null),
          "error-callback": () => callback.current(null),
        });
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      callback.current(null);
    };
  }, []);

  if (!RECAPTCHA_SITE_KEY) return null;
  return (
    <div className="flex min-h-[78px] flex-col items-center justify-center">
      <div ref={box} className="origin-center scale-[0.92] sm:scale-100" />
      {failed && (
        <p className="text-center text-xs text-red-400">
          Robot doğrulaması yüklenemedi. Reklam engelleyicinizi kapatıp sayfayı yenileyin.
        </p>
      )}
    </div>
  );
}
