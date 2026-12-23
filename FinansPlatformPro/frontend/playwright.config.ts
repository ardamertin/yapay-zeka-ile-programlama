import { defineConfig, devices } from "@playwright/test";

const PORT = 3100;

/** Duman testi: derlenmiş uygulama (`npm run build` sonrası) sahte API ile açılır; arka uç ve ağ gerekmez. */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://localhost:${PORT}`,
    locale: "tr-TR",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `npm run start -- --port ${PORT}`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
  },
});
