import { readFileSync } from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import type {
  Anomalies, AppConfig, AuthResponse, Catalog, ChartData, Explain, Forecast, OrdersResponse, Overview, Portfolio, Quote, Radar,
  Ranking, Sentiment, TradingSettings, Transaction, User,
} from "../lib/api";

/** Yanıtlar `lib/api.ts` sözleşme tipleriyle denetlenir: sözleşme değişirse derleme burada kırılır. */
export const APP_NAME = "Duman Testi Markası"; // marka yalnızca GET /api/v1/config'ten gelmeli
export const TOKEN = "sahte-belirtec";
export const CREDENTIALS = { username: "duman_testi", password: "Yildiz7Kule" };

const DISCLAIMER = "Yatırım tavsiyesi değildir.";
const NOW = new Date().toISOString();
const days = (from: number, count: number) =>
  Array.from({ length: count }, (_, i) => new Date(Date.UTC(2026, 0, 1 + from + i)).toISOString().slice(0, 10));
const DAYS = days(0, 60);
const line = DAYS.map((time, i) => ({ time, value: 300 + i }));

const user: User = {
  id: 1, username: CREDENTIALS.username, display_name: "Duman Testi", balances: { TRY: 97_000, USD: 10_000 }, has_password: true,
  password_upgrade_required: false, created_at: NOW, has_avatar_image: false,
};
const quote = (symbol: string): Quote => ({
  symbol, name: symbol, category: "bist", currency: symbol.endsWith(".IS") || symbol.includes("TRY") ? "TRY" : "USD", price: 300,
  previous_close: 297, change: 3, change_pct: 1.01, updated_at: NOW, fetched_at: NOW, price_as_of: NOW, price_age_seconds: 1, price_stale: false,
});
const config: AppConfig = {
  app_name: APP_NAME, app_domain: "localhost", version: "test", initial_balances: { TRY: 100_000, USD: 10_000 }, fx_spread: 0.002,
  recaptcha_enabled: false, risk_profiles: { dusuk: "Düşük", orta: "Orta", yuksek: "Yüksek" },
};
const auth: AuthResponse = { message: "Hoş geldiniz!", user, token: TOKEN };
const portfolio: Portfolio = {
  user, fx_rate: 34, eur_rate: 37, stale_symbols: [],
  holdings: [{
    symbol: "THYAO.IS", currency: "TRY", quantity: 10, avg_cost: 300, price: 300, market_value: 3000, market_value_try: 3000,
    unrealized_pnl: 0, unrealized_pnl_pct: 0, weight_pct: 0.68, price_stale: false, price_as_of: NOW,
  }],
  totals: { cash_try: 437_000, holdings_try: 3000, equity_try: 440_000, equity_usd: 12_941, equity_eur: 11_891, initial_equity_try: 440_000, return_pct: 0 },
};
const catalog: Catalog = {
  bist: { label: "BIST", assets: [{ symbol: "THYAO.IS", name: "Türk Hava Yolları" }] },
  abd: { label: "ABD", assets: [{ symbol: "NVDA", name: "NVIDIA" }] },
};
const overview: Overview = { bist: { label: "BIST", quotes: [quote("THYAO.IS")] }, abd: { label: "ABD", quotes: [quote("NVDA")] } };
const chart: ChartData = {
  symbol: "THYAO.IS", name: "Türk Hava Yolları", category: "BIST", currency: "TRY", quote: quote("THYAO.IS"),
  candles: line.map(({ time, value }) => ({ time, open: value - 1, high: value + 2, low: value - 2, close: value, volume: 1000 })),
  volume: line.map(({ time }) => ({ time, value: 1000, color: "#22c55e" })),
  indicators: { ema9: line, ema21: line, bollinger_upper: line, bollinger_middle: line, bollinger_lower: line },
};
const anomalies: Anomalies = { anomaly_count: 0, observations: 60, anomalies: [], markers: [], summary: "Anomali bulunmadı." };
const explain: Explain = {
  symbol: "THYAO.IS", name: "Türk Hava Yolları", decision: "TUT", decision_label: "Tut", confidence_pct: 40, composite_score: 0.1,
  breakdown: [{ key: "trend", label: "Trend", weight_pct: 100, score: 0.1, impact: "Nötr", explanation: "Yatay seyir." }],
  summary: "Deneysel sinyal.", disclaimer: DISCLAIMER,
};
const forecast: Forecast = {
  symbol: "THYAO.IS", currency: "TRY", last_price: 300, horizon_days: 30, simulations: 1000, trend_label: "Yatay", expected_price: 303,
  expected_return_pct: 1, probability_up_pct: 52,
  risk_cone: days(60, 30).map((time, i) => ({ time, p5: 290 - i, p25: 296, p50: 300, p75: 304, p95: 310 + i })),
  risk: { var_95_pct: 8, cvar_95_pct: 10, daily_var_95_pct: 2, annual_volatility_pct: 30, var_95_amount: 800, cvar_95_amount: 1000, investment: 10_000 },
  summary: "Simülasyon özeti.", disclaimer: DISCLAIMER,
};
const sentiment: Sentiment = {
  symbol: "THYAO.IS", name: "Türk Hava Yolları", model: "Sözlük", score: 0, label: "Nötr", article_count: 0, positive_count: 0, neutral_count: 0,
  negative_count: 0, articles: [], summary_points: [], summary: "Haber bulunamadı.", updated_at: NOW, disclaimer: DISCLAIMER,
};
const radar: Radar = {
  scanned: 2, scored: 1, note: "Deneysel.", disclaimer: DISCLAIMER,
  rankings: [{ symbol: "THYAO.IS", name: "Türk Hava Yolları", decision: "TUT", confidence_pct: 40, composite_score: 0.1, ai_score: 55, top_factor: { label: "Trend", weight_pct: 40 } }],
};
const settings: TradingSettings = {
  trading_mode: "demo", broker: "paper", is_live: false, automation_level: "oneri", automation_label: "Yalnızca öneri",
  automation_levels: { oneri: "Yalnızca öneri", onayli: "Onaylı", otomatik: "Otomatik" }, kill_switch: false, global_kill_switch: false,
  limits: { max_order_try: 100_000, max_position_pct: 25, max_daily_loss_try: 10_000 }, daily_realized_pnl_try: 0,
};
const orders: OrdersResponse = { count: 0, orders: [] };
const transactions: Transaction[] = [];
const rankings: Ranking[] = [{
  rank: 1, title: "1. Sıra", user_id: 1, username: user.username, display_name: user.display_name, equity_try: 440_000, return_pct: 0,
  holding_count: 1, has_avatar_image: false, price_stale: false, stale_symbols: [],
}];
// Karne gerçek dosyadan okunur; sunucu yalnızca `disclaimer` ekler.
const scorecard = { ...JSON.parse(readFileSync(path.join(__dirname, "../../backend/data/model_karnesi.json"), "utf-8")), disclaimer: DISCLAIMER };

const GET_ROUTES: [RegExp, (match: RegExpMatchArray) => unknown][] = [
  [/^market\/catalog$/, () => catalog],
  [/^market\/overview$/, () => overview],
  [/^market\/quote\/(.+)$/, (m) => quote(decodeURIComponent(m[1]))],
  [/^market\/chart\/.+$/, () => chart],
  [/^ai\/anomalies\/.+$/, () => anomalies],
  [/^ai\/explain\/.+$/, () => explain],
  [/^ai\/forecast\/.+$/, () => forecast],
  [/^ai\/sentiment\/.+$/, () => sentiment],
  [/^ai\/radar$/, () => radar],
  [/^model-karnesi$/, () => scorecard],
  [/^leaderboard$/, () => ({ title: "Yatırımcı Ligi", count: 1, rankings, stale_symbols: [] })],
  [/^users\/1\/portfolio$/, () => portfolio],
  [/^users\/1\/transactions$/, () => transactions],
  [/^users\/1\/trading-settings$/, () => settings],
  [/^users\/1\/orders$/, () => orders],
];
const PUBLIC: Record<string, unknown> = { "GET config": config, "GET health": { status: "ok" } };

const CORS = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };

/** Tarayıcının dışarı giden tüm isteklerini karşılar. Tanımsız uç, başka bir adres veya belirteçsiz istek `problems`'a yazılır. */
export async function installFakeApi(page: Page, baseURL: string): Promise<{ problems: string[] }> {
  const problems: string[] = [];
  page.on("pageerror", (err) => problems.push(`Sayfa hatası: ${err.message}`));
  await page.route((url) => url.origin !== new URL(baseURL).origin && url.protocol.startsWith("http"), async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const reply = (status: number, body: unknown) => route.fulfill({ status, headers: CORS, json: body });
    const method = request.method();
    if (!url.pathname.startsWith("/api/v1/")) {
      problems.push(`Beklenmeyen dış istek: ${url.href}`);
      return route.abort();
    }
    if (method === "OPTIONS") return reply(200, {});
    const name = url.pathname.slice("/api/v1/".length);
    const open = PUBLIC[`${method} ${name}`];
    if (open) return reply(200, open);
    if (method === "POST" && name === "auth/login") {
      const body = request.postDataJSON() as typeof CREDENTIALS;
      const ok = body.username === CREDENTIALS.username && body.password === CREDENTIALS.password;
      return ok ? reply(200, auth) : reply(401, { detail: "Kullanıcı adı veya şifre hatalı." });
    }
    if (request.headers().authorization !== `Bearer ${TOKEN}`) {
      problems.push(`Belirteçsiz istek: ${method} ${name}`);
      return reply(401, { detail: "Oturum gerekli." });
    }
    for (const [pattern, build] of method === "GET" ? GET_ROUTES : []) {
      const match = name.match(pattern);
      if (match) return reply(200, build(match));
    }
    problems.push(`Sahte API'de tanımsız uç: ${method} ${name}`);
    return reply(404, { detail: "Aradığınız kaynak bulunamadı." });
  });
  return { problems };
}
