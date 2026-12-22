import { expect, test, type Page } from "@playwright/test";
import { APP_NAME, CREDENTIALS, installFakeApi } from "./fakeApi";

/** Sekme adı → kart başlıkları ve yalnızca veri geldikten sonra çizilen metinler (başlıklar yüklenirken de görünür). */
const MODULES: { tab: string; headings: string[]; content: string[] }[] = [
  { tab: "Canlı Piyasa", headings: ["Türk Hava Yolları", "Deneysel Model Sinyali — Etken Kırılımı", "Monte Carlo Risk Konisi"],
    content: ["Yatay seyir.", "Simülasyon özeti."] },
  { tab: "Isı Haritası", headings: ["Küresel Isı Haritası", "Deneysel Sinyal Radarı — Skoru En Yüksek 5"], content: ["NVDA", "Türk Hava Yolları"] },
  { tab: "Alım-Satım", headings: ["Emir Girişi", "Açık Pozisyonlar", "İşlem Geçmişi"], content: ["Ort. Maliyet", "Henüz bir işleminiz bulunmuyor."] },
  { tab: "İşlem Merkezi", headings: ["Durum Şeridi", "Acil Durdurma", "Onay Bekleyen Emirler"], content: ["Şu anda onayınızı bekleyen bir emir yok.", "DEMO"] },
  { tab: "Strateji Testi", headings: ["Strateji Testi"], content: ["Testi Çalıştır"] },
  { tab: "Model Karnesi", headings: ["Fiyat yönü sinyallerinin isabeti", "Risk (VaR) tahmininin doğruluğu"], content: ["Yatırım tavsiyesi değildir."] },
  { tab: "Markowitz", headings: ["Optimizasyon Laboratuvarı", "Önerilen Portföy Dağılımı"], content: ["THYAO"] },
  { tab: "Yatırımcı Ligi", headings: ["Yatırımcı Ligi"], content: ["@duman_testi"] },
];

async function login(page: Page, password = CREDENTIALS.password) {
  await page.getByPlaceholder("Kullanıcı adı").fill(CREDENTIALS.username);
  await page.getByPlaceholder("Şifre", { exact: true }).fill(password);
  await page.locator("form").getByRole("button", { name: "Giriş Yap" }).click();
}

test("hatalı şifre Türkçe uyarı verir ve üyelik duvarı kapalı kalır", async ({ page, baseURL }) => {
  const { problems } = await installFakeApi(page, baseURL!);
  await page.goto("/");
  await login(page, "Yanlis7Sifre");
  await expect(page.getByText("Kullanıcı adı veya şifre hatalı.")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Terminal modülleri" })).toHaveCount(0);
  expect(problems).toEqual([]);
});

test("giriş yapılır ve 8 modülün tamamı açılır", async ({ page, baseURL }) => {
  const { problems } = await installFakeApi(page, baseURL!);
  await page.goto("/");
  await login(page);
  await expect(page.getByRole("heading", { level: 1, name: APP_NAME })).toBeVisible();

  const nav = page.getByRole("navigation", { name: "Terminal modülleri" });
  await expect(nav.getByRole("button")).toHaveCount(MODULES.length);
  for (const { tab, headings, content } of MODULES) {
    await test.step(tab, async () => {
      const button = nav.getByRole("button", { name: tab });
      await button.click();
      await expect(button).toHaveAttribute("aria-current", "page");
      for (const name of headings) {
        await expect(page.getByRole("main").getByRole("heading", { name, exact: true })).toBeVisible();
      }
      for (const text of content) {
        await expect(page.getByRole("main").getByText(text).first()).toBeVisible();
      }
      await expect(page.getByRole("main").getByText(/yükleniyor…|hesaplanıyor…/)).toHaveCount(0);
    });
  }
  expect(problems).toEqual([]);
});
