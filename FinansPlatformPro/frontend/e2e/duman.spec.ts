import { expect, test, type Page } from "@playwright/test";
import { APP_NAME, CREDENTIALS, installFakeApi } from "./fakeApi";

/** Sekme adı → modül gerçekten çizildiğinde görünen kart başlıkları. */
const MODULES: [tab: string, headings: string[]][] = [
  ["Canlı Piyasa", ["Türk Hava Yolları", "Deneysel Model Sinyali — Etken Kırılımı", "Monte Carlo Risk Konisi"]],
  ["Isı Haritası", ["Küresel Isı Haritası", "Deneysel Sinyal Radarı — Skoru En Yüksek 5"]],
  ["Alım-Satım", ["Emir Girişi", "Açık Pozisyonlar", "İşlem Geçmişi"]],
  ["İşlem Merkezi", ["Durum Şeridi", "Acil Durdurma", "Onay Bekleyen Emirler"]],
  ["Strateji Testi", ["Strateji Testi"]],
  ["Model Karnesi", ["Fiyat yönü sinyallerinin isabeti", "Risk (VaR) tahmininin doğruluğu"]],
  ["Markowitz", ["Optimizasyon Laboratuvarı", "Önerilen Portföy Dağılımı"]],
  ["Yatırımcı Ligi", ["Yatırımcı Ligi"]],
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
  for (const [tab, headings] of MODULES) {
    await test.step(tab, async () => {
      const button = nav.getByRole("button", { name: tab });
      await button.click();
      await expect(button).toHaveAttribute("aria-current", "page");
      for (const name of headings) {
        await expect(page.getByRole("main").getByRole("heading", { name, exact: true })).toBeVisible();
      }
      await expect(page.getByRole("main").getByText(/yükleniyor…/)).toHaveCount(0);
    });
  }
  expect(problems).toEqual([]);
});
