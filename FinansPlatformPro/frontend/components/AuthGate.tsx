"use client";

import { Activity, BrainCircuit, CandlestickChart, Gauge, Loader2, Lock, Newspaper, ShieldCheck, Trophy } from "lucide-react";
import { useApp } from "./AppContext";
import { AuthForm } from "./AccountCard";
import { PROTECTED_MEDIA } from "./UserAvatar";
import { money } from "@/lib/format";

const FEATURES = [
  { icon: CandlestickChart, title: "Canlı Piyasa Terminali", text: "BIST, ABD, emtia, döviz ve kripto için TradingView grafikleri." },
  { icon: BrainCircuit, title: "Açıklanabilir Yapay Zekâ", text: "Deneysel AL / SAT / TUT sinyallerinin etken etken kırılımı; geçmiş isabeti Model Karnesi'nde." },
  { icon: Gauge, title: "Monte Carlo Risk Konisi", text: "1.000 senaryoluk simülasyonla %95 VaR analizi." },
  { icon: Newspaper, title: "Haber & Duygu Analizi", text: "Güncel haberlerden Türkçe/İngilizce duygu skoru." },
  { icon: Trophy, title: "Yatırımcı Ligi", text: "Sanal bakiyeyle yarışın, liderin portföyünü kopyalayın." },
];

/** Oturum kontrolü sürerken gösterilen yükleme ekranı. */
export function AuthSplash() {
  const { appName, authNotice, skipAuthWait } = useApp();
  return (
    <div className="grid min-h-screen place-items-center">
      <div className="flex flex-col items-center gap-3 text-sm text-slate-400">
        <div {...PROTECTED_MEDIA} className="no-drag grid size-12 place-items-center rounded-2xl bg-gradient-to-br from-electric to-amber-600 shadow-[0_0_32px_-4px_rgba(240,185,11,0.8)]">
          <Activity className="size-6 text-night" />
        </div>
        <p className="font-semibold text-white">{appName}</p>
        <p className="flex items-center gap-2">
          <Loader2 className="size-4 animate-spin text-electric" /> Oturum kontrol ediliyor…
        </p>
        {authNotice && (
          <div role="status" className="mt-1 flex max-w-xs flex-col items-center gap-2 text-center">
            <p className="text-xs text-amber-200">{authNotice} Otomatik olarak yeniden deneniyor.</p>
            <button className="text-xs text-electric hover:underline" onClick={skipAuthWait}>
              Beklemeden giriş ekranına geç
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/** Tam üyelik duvarı: giriş yapılmadan platformun hiçbir içeriği görüntülenmez. */
export function AuthGate() {
  const { appName, backendOnline, config } = useApp();
  const initial = config?.initial_balances ?? { TRY: 100_000, USD: 10_000 };
  return (
    <div className="relative grid min-h-screen lg:grid-cols-[minmax(0,1.1fr)_minmax(420px,0.9fr)]">
      <section className="relative hidden overflow-hidden border-r border-line lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div
          className="pointer-events-none absolute inset-0 opacity-60"
          style={{
            backgroundImage:
              "radial-gradient(600px 400px at 20% 20%, rgba(240,185,11,0.16), transparent 60%), radial-gradient(500px 400px at 80% 90%, rgba(16,185,129,0.12), transparent 60%)",
          }}
        />
        <div className="relative flex items-center gap-3">
          <div {...PROTECTED_MEDIA} className="no-drag grid size-11 place-items-center rounded-2xl bg-gradient-to-br from-electric to-amber-600 shadow-[0_0_28px_-4px_rgba(240,185,11,0.8)]">
            <Activity className="size-6 text-night" />
          </div>
          <div>
            <p className="text-xl font-bold tracking-tight text-white">{appName}</p>
            <p className="text-xs text-slate-400">Yapay Zekâ Destekli Finans Terminali</p>
          </div>
        </div>

        <div className="relative max-w-xl">
          <h1 className="text-4xl font-bold leading-tight tracking-tight text-white xl:text-5xl">
            Piyasaları yapay zekâyla <span className="bg-gradient-to-r from-electric to-amber-500 bg-clip-text text-transparent">okuyun</span>.
          </h1>
          <p className="mt-4 text-base leading-relaxed text-slate-400">
            Canlı veriler, açıklanabilir deneysel model sinyalleri ve risk analizi tek terminalde. {money(initial.TRY, "TRY", 0)} ve{" "}
            {money(initial.USD, "USD", 0)} sanal bakiyeyle risk almadan deneyin.
          </p>
          <ul className="mt-8 grid gap-4 sm:grid-cols-2">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3">
                <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-line bg-glass">
                  <Icon className="size-4 text-electric" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-white">{title}</p>
                  <p className="text-xs leading-relaxed text-slate-500">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative flex items-center gap-2 text-xs text-slate-500">
          <ShieldCheck className="size-3.5 text-emerald" />
          Güçlü şifre, robot doğrulaması, IP bazlı hız sınırı ve şifreli oturumlarla korunur. İçerikler yatırım tavsiyesi değildir.
        </p>
      </section>

      <section className="flex min-h-screen flex-col justify-center px-4 py-10 sm:px-8">
        <div className="mx-auto w-full max-w-[420px]">
          <div className="mb-6 flex items-center gap-3 lg:hidden">
            <div {...PROTECTED_MEDIA} className="no-drag grid size-10 place-items-center rounded-xl bg-gradient-to-br from-electric to-amber-600">
              <Activity className="size-5 text-night" />
            </div>
            <div>
              <p className="text-lg font-bold text-white">{appName}</p>
              <p className="text-[11px] text-slate-400">Yapay Zekâ Destekli Finans Terminali</p>
            </div>
          </div>
          <div className="card p-6 sm:p-7">
            <div className="mb-5">
              <h2 className="flex items-center gap-2 text-xl font-bold text-white">
                <Lock className="size-5 text-electric" /> Hoş geldiniz
              </h2>
              <p className="mt-1 text-sm text-slate-400">Platformu kullanmak için giriş yapın veya ücretsiz hesap oluşturun.</p>
            </div>
            <AuthForm />
          </div>
          {!backendOnline && (
            <p className="mt-4 rounded-lg border border-coral/40 bg-coral/10 px-3 py-2 text-center text-xs text-red-300">
              Sunucuya şu anda ulaşılamıyor. Lütfen birkaç dakika sonra tekrar deneyin.
            </p>
          )}
          <p className="mt-6 text-center text-[11px] text-slate-500">
            © {new Date().getFullYear()} {appName} · Sanal bakiyeyle eğitim amaçlı simülasyon
          </p>
        </div>
      </section>
    </div>
  );
}
