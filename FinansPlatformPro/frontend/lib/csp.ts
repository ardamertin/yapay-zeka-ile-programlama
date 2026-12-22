/**
 * Content-Security-Policy metni (şimdilik yalnızca Report-Only olarak gönderilir; tarayıcı engellemez, ihlali konsola yazar).
 *
 * 'unsafe-inline' (script-src): Next.js App Router sayfaya satır içi `self.__next_f.push(...)` betikleri ekler ve
 * ilk boyamadaki tema betiği (THEME_BOOT_SCRIPT) satır içidir. Bunlar ancak istek başına nonce (middleware + dinamik
 * işleme) ile daraltılabilir; nonce'a geçilince 'unsafe-inline' kaldırılır.
 * 'unsafe-inline' (style-src): React `style={...}` öznitelikleri, lightweight-charts ve reCAPTCHA satır içi stil yazar.
 * 'unsafe-eval' yalnızca geliştirme sunucusunda (React hata ayıklama) gerekir.
 */
export interface CspOptions {
  apiUrl: string;
  recaptcha: boolean;
  dev: boolean;
}

export function apiOrigin(apiUrl: string): string | null {
  try {
    return new URL(apiUrl).origin;
  } catch {
    return null;
  }
}

export function buildCsp({ apiUrl, recaptcha, dev }: CspOptions): string {
  const api = apiOrigin(apiUrl);
  const recaptchaScripts = recaptcha ? ["https://www.google.com/recaptcha/", "https://www.gstatic.com/recaptcha/"] : [];
  const recaptchaFrames = recaptcha ? ["https://www.google.com/recaptcha/", "https://recaptcha.google.com/recaptcha/"] : [];
  const directives: [string, string[]][] = [
    ["default-src", ["'self'"]],
    ["script-src", ["'self'", "'unsafe-inline'", ...(dev ? ["'unsafe-eval'"] : []), ...recaptchaScripts]],
    ["style-src", ["'self'", "'unsafe-inline'"]],
    ["connect-src", ["'self'", ...(api ? [api] : [])]],
    ["img-src", ["'self'", "data:", "blob:"]],
    ["font-src", ["'self'"]],
    ["frame-src", recaptchaFrames.length ? recaptchaFrames : ["'none'"]],
    ["object-src", ["'none'"]],
    ["base-uri", ["'self'"]],
    ["form-action", ["'self'"]],
    ["frame-ancestors", ["'none'"]],
  ];
  return directives.map(([name, values]) => `${name} ${values.join(" ")}`).join("; ");
}
