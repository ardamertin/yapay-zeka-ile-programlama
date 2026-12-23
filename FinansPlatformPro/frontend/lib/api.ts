export const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

/** Arka uca ulaşılamadığında kullanılan yedek marka adı — backend `APP_NAME` varsayılanının aynasıdır. */
export const FALLBACK_APP_NAME = process.env.NEXT_PUBLIC_APP_NAME ?? "FinansCore";

let authToken: string | null = null;
let onUnauthorized: (() => void) | null = null;
let onConnectivity: ((online: boolean) => void) | null = null;

/** Tüm /api/v1 uç noktaları (giriş, kayıt, sağlık ve yapılandırma hariç) oturum belirteci ister. */
export function setAuthToken(token: string | null) {
  authToken = token;
}

/** Üyelik duvarı 401 döndürdüğünde (belirteç yok/süresi dolmuş) çağrılır — oturum kapatılır. */
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler;
}

/** Her istekte sunucuya ulaşılıp ulaşılamadığı bildirilir (ağ hatası → false, herhangi bir HTTP yanıtı → true). */
export function setConnectivityHandler(handler: ((online: boolean) => void) | null) {
  onConnectivity = handler;
}

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

type Json = Record<string, unknown> | unknown[];

export async function api<T>(path: string, init?: { method?: string; body?: Json; signal?: AbortSignal }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: init?.method ?? (init?.body ? "POST" : "GET"),
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
      },
      body: init?.body ? JSON.stringify(init.body) : undefined,
      signal: init?.signal,
      cache: "no-store",
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    onConnectivity?.(false);
    throw new ApiError("Sunucuya bağlanılamadı. Lütfen bağlantınızı kontrol edip tekrar deneyin.", 0);
  }
  onConnectivity?.(true);
  const data = await res.json().catch(() => null);
  if (res.status === 401 && authToken && res.headers.get("www-authenticate")) onUnauthorized?.();
  if (!res.ok) {
    const errors = (data?.errors as { field: string; message: string }[] | undefined) ?? [];
    const detail = errors.length ? errors.map((e) => e.message).join(" ") : data?.detail;
    throw new ApiError(typeof detail === "string" ? detail : "İstek işlenemedi. Lütfen tekrar deneyin.", res.status);
  }
  return data as T;
}

export const errorMessage = (err: unknown) =>
  err instanceof Error ? err.message : "Beklenmeyen bir hata oluştu.";

// ------------------------------------------------------------------ sözleşme tipleri
export type Currency = "TRY" | "USD" | string;
export type RiskProfile = "dusuk" | "orta" | "yuksek";

export interface AppConfig {
  app_name: string;
  app_domain: string;
  version: string;
  initial_balances: { TRY: number; USD: number };
  fx_spread: number;
  recaptcha_enabled?: boolean;
  risk_profiles: Record<RiskProfile, string>;
}

export interface Quote {
  symbol: string;
  name: string;
  category?: string;
  currency?: Currency;
  price?: number;
  previous_close?: number;
  change?: number;
  change_pct?: number | null;
  /** Son mum zamanı (piyasa kapalıyken eski olabilir). */
  updated_at?: string;
  /** Verinin sağlayıcıdan alındığı an ve yaşı (sn). */
  fetched_at?: string;
  price_age_seconds?: number;
  price_as_of?: string;
  /** Canlı veri alınamadı; son kayıtlı fiyat (yalnızca gösterim, emirde kullanılmaz). */
  price_stale?: boolean;
  error?: string;
}

export type Catalog = Record<string, { label: string; assets: { symbol: string; name: string }[] }>;
export type Overview = Record<string, { label: string; quotes: Quote[] }>;

export interface SearchResult {
  symbol: string;
  name: string;
  exchange: string;
  type: string;
  source: string;
}

export interface Candle {
  time: string | number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}
export interface LinePoint {
  time: string | number;
  value: number;
}

export interface ChartData {
  symbol: string;
  name: string;
  category: string;
  currency: Currency;
  candles: Candle[];
  volume: (LinePoint & { color: string })[];
  indicators: Record<"ema9" | "ema21" | "bollinger_upper" | "bollinger_middle" | "bollinger_lower", LinePoint[]>;
  quote: Quote;
}

export interface AnomalyMarker {
  time: string | number;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowDown" | "arrowUp";
  text: string;
}
export interface Anomalies {
  anomaly_count: number;
  observations: number;
  anomalies: { time: string | number; close: number; return_pct: number; severity: string; reasons: string[] }[];
  markers: AnomalyMarker[];
  summary: string;
}

export interface Explain {
  symbol: string;
  name: string;
  decision: "AL" | "SAT" | "TUT";
  decision_label: string;
  confidence_pct: number;
  composite_score: number;
  breakdown: { key: string; label: string; weight_pct: number; score: number; impact: string; explanation: string }[];
  summary: string;
  disclaimer: string;
  sentiment?: { score: number; label: SentimentLabel; article_count: number };
  /** Haber duygusu sunucuda arka planda hesaplanıyor; karar birkaç saniye içinde güncellenecek. */
  sentiment_pending?: boolean;
}

export type SentimentLabel = "Olumlu" | "Nötr" | "Olumsuz";
export interface NewsArticle {
  title: string;
  summary: string;
  publisher: string | null;
  url: string | null;
  published_at: string | null;
  source: "yfinance" | "rss";
  score: number;
  label: SentimentLabel;
  language: "tr" | "en";
  positive_terms: string[];
  negative_terms: string[];
}
export interface Sentiment {
  symbol: string;
  name: string;
  model: string;
  score: number;
  label: SentimentLabel;
  article_count: number;
  positive_count: number;
  neutral_count: number;
  negative_count: number;
  articles: NewsArticle[];
  summary_points: string[];
  summary: string;
  updated_at: string;
  disclaimer: string;
}

export interface Forecast {
  symbol: string;
  currency: Currency;
  last_price: number;
  horizon_days: number;
  simulations: number;
  trend_label: string;
  expected_price: number;
  expected_return_pct: number;
  probability_up_pct: number;
  risk_cone: { time: string; p5: number; p25: number; p50: number; p75: number; p95: number }[];
  risk: {
    var_95_pct: number;
    cvar_95_pct: number;
    daily_var_95_pct: number;
    annual_volatility_pct: number;
    var_95_amount?: number;
    cvar_95_amount?: number;
    investment?: number;
  };
  summary: string;
  disclaimer: string;
}

export interface Balances {
  TRY: number;
  USD: number;
}
export interface User {
  id: number;
  username: string;
  display_name: string;
  balances: Balances;
  has_password: boolean;
  password_upgrade_required: boolean;
  created_at: string | null;
  /** Profil fotoğrafı var mı (liste yanıtları yalnızca bu bayrağı taşır). */
  has_avatar_image?: boolean;
  /** Yalnızca hesap sahibinin kendi profil yanıtlarında: sunucuda yeniden kodlanmış WebP data URI'si. */
  avatar_image?: string | null;
}
export interface AuthResponse {
  message: string;
  user: User;
  token: string;
  password_upgrade_required?: boolean;
}
export interface RadarRow {
  symbol: string;
  name: string;
  decision: "AL" | "SAT" | "TUT";
  confidence_pct: number;
  composite_score: number;
  ai_score: number;
  top_factor: { label: string; weight_pct: number };
}
export interface Radar {
  scanned: number;
  scored: number;
  rankings: RadarRow[];
  sentiment_pending?: boolean;
  note: string;
  disclaimer: string;
}
export interface Holding {
  symbol: string;
  currency: Currency;
  quantity: number;
  avg_cost: number;
  price: number;
  market_value: number;
  market_value_try: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  weight_pct: number;
  /** Güncel fiyat alınamadı; değer son bilinen veya maliyet fiyatıyla hesaplandı. */
  price_stale?: boolean;
  /** Fiyatın alındığı an; maliyetle değerlendiyse null. */
  price_as_of?: string | null;
}
export interface Portfolio {
  user: User;
  fx_rate: number;
  /** EUR/TRY kuru (yalnızca gösterim); alınamadıysa null. */
  eur_rate?: number | null;
  holdings: Holding[];
  /** Fiyatı alınamayan semboller. */
  stale_symbols?: string[];
  totals: {
    cash_try: number;
    holdings_try: number;
    equity_try: number;
    equity_usd: number;
    /** EUR/TRY kuru alınamadıysa null — istemci TL gösterimine düşer. */
    equity_eur?: number | null;
    initial_equity_try: number;
    return_pct: number;
  };
}
/** Hesap sahibi olmayanlara dönen kamusal görünüm; tutar, lot ve bakiye alanları yalnızca sahibinin yanıtında bulunur. */
export type PublicHoldingKey = "symbol" | "currency" | "weight_pct" | "unrealized_pnl_pct" | "price_stale" | "price_as_of";
export interface PortfolioView {
  user?: User;
  holdings: (Pick<Holding, PublicHoldingKey> & Partial<Omit<Holding, PublicHoldingKey>> & { name?: string })[];
  totals: Pick<Portfolio["totals"], "return_pct"> & Partial<Portfolio["totals"]>;
}
export interface Transaction {
  id: number;
  kind: string;
  kind_label: string;
  symbol: string | null;
  currency: Currency;
  quantity: number | null;
  price: number | null;
  amount: number;
  fx_rate: number | null;
  realized_pnl: number | null;
  note: string | null;
  created_at: string | null;
  /** Emirde kullanılan fiyatın sağlayıcıdan alındığı an. */
  price_as_of?: string | null;
}
export interface Ranking {
  rank: number;
  title: string;
  user_id: number;
  username: string;
  display_name: string;
  equity_try: number;
  return_pct: number;
  holding_count: number;
  has_avatar_image?: boolean;
  /** Bu kullanıcının getirisinde fiyatı alınamayan varlık var. */
  price_stale?: boolean;
  stale_symbols?: string[];
}
export interface Optimization {
  risk_profile: RiskProfile;
  risk_profile_label: string;
  budget: number;
  allocations: {
    symbol: string;
    weight_pct: number;
    amount: number;
    price: number;
    quantity: number;
    expected_annual_return_pct: number;
  }[];
  metrics: {
    expected_annual_return_pct: number;
    annual_volatility_pct: number;
    sharpe_ratio: number;
    daily_var_95_pct: number;
    daily_var_95_amount: number;
    average_correlation: number;
  };
  summary: string;
  note: string;
  disclaimer: string;
}
export interface MessageResponse {
  message: string;
  balances?: Balances;
  /** Alım-satım/kopyalama: kullanılan fiyatın sağlayıcıdan alındığı an. */
  price_as_of?: string;
}

// ------------------------------------------------------------------ emir altyapısı (İşlem Merkezi)
export type AutomationLevel = "oneri" | "onayli" | "otomatik";
export type OrderSide = "AL" | "SAT" | "TUT";
export type OrderSource = "kullanici" | "yapay_zeka" | "kopyalama";
export type OrderStatus = "ONERI" | "ONAY_BEKLIYOR" | "ISLENIYOR" | "REDDEDILDI" | "GERCEKLESTI" | "IPTAL" | "HATA";

export interface RiskLimits {
  max_order_try: number;
  max_position_pct: number;
  max_daily_loss_try: number;
}
export interface TradingSettings {
  trading_mode: string;
  broker: string;
  is_live: boolean;
  automation_level: AutomationLevel;
  automation_label: string;
  automation_levels: Record<AutomationLevel, string>;
  kill_switch: boolean;
  global_kill_switch: boolean;
  limits: RiskLimits;
  daily_realized_pnl_try: number;
}
export interface RiskCheck {
  rule: string;
  label?: string;
  passed: boolean;
  [key: string]: unknown;
}
export interface RiskAssessment {
  approved: boolean;
  summary: string;
  reasons: string[];
  checks: RiskCheck[];
}
export interface OrderRecord {
  id: number;
  user_id: number;
  source: OrderSource;
  automation_level: AutomationLevel | null;
  broker: string;
  symbol: string;
  side: OrderSide;
  quantity: number | null;
  amount: number | null;
  sell_all: boolean;
  price: number | null;
  currency: Currency | null;
  value_try: number | null;
  reason: string | null;
  risk_approved: boolean | null;
  risk_summary: string | null;
  status: OrderStatus;
  status_label: string;
  result_message: string | null;
  filled_quantity: number | null;
  price_as_of?: string | null;
  created_at: string | null;
  updated_at: string | null;
}
export interface OrdersResponse {
  count: number;
  orders: OrderRecord[];
}

// ------------------------------------------------------------------ geriye dönük test (backtest)
export type BacktestPeriod = "1y" | "2y";

export interface BacktestMetrics {
  total_return_pct: number;
  annualized_return_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  trade_count: number;
  win_rate_pct: number;
  avg_win_pct: number;
  avg_loss_pct: number;
  time_in_market_pct: number;
  buy_hold_return_pct: number;
  buy_hold_aligned_return_pct: number;
  /** Açık pozisyon varsa: o pozisyon piyasa fiyatından çıkış maliyetleriyle kapatılmış kabul edilirse toplam getiri. */
  total_return_after_exit_costs_pct?: number;
}
export interface BacktestTrade {
  entry_date: string;
  entry_price: number;
  exit_date: string;
  exit_price: number;
  return_pct: number;
}
export interface BacktestOpenPosition {
  entry_date: string;
  entry_price: number;
  exit_date: string;
  exit_price: number;
  return_pct: number;
}
export interface BacktestResponse {
  symbol: string;
  period: BacktestPeriod;
  periods_per_year: number;
  metrics: BacktestMetrics;
  trades: BacktestTrade[];
  equity_curve: { time: string; value: number }[];
  open_position: BacktestOpenPosition | null;
  disclaimer: string;
}

export const getBacktest = (symbol: string, period: BacktestPeriod) =>
  api<BacktestResponse>(`/api/v1/backtest?symbol=${encodeURIComponent(symbol)}&period=${period}`);

// ------------------------------------------------------------------ Model Karnesi (geçmiş veride ölçülmüş isabet)
export interface ScorecardDirectionModel {
  name: string;
  label: string;
  observations: number;
  accuracy_pct: number | null;
  ci_low: number | null;
  ci_high: number | null;
  /** Aynı günlerde "fiyat hep yükselir" saf tahmininin isabeti. */
  naive_accuracy_pct: number | null;
  verdict: string;
}
export interface ScorecardStrategy {
  name: string;
  label: string;
  /** Strateji − al-tut getiri farkının varlıklar arası medyanı (yüzde puan). */
  median_diff_pct_points: number | null;
  ci_low: number | null;
  ci_high: number | null;
  verdict: string;
}
export type VarVerdict = "Hedefe uygun" | "Riski olduğundan az gösteriyor" | "Riski olduğundan fazla gösteriyor" | "Veri yetersiz";
/** Risk (VaR) doğruluğu: gerçekleşen kaybın VaR'ı aşma oranı (ihlal) ve aynı günlerdeki iki taban (scripts/var_dogruluk.py). */
export interface ScorecardVarLevel {
  confidence_pct: number;
  expected_violation_pct: number;
  observed_violation_pct: number | null;
  observations: number;
  /** Kupiec POF testi p-değeri (H0: ihlal oranı beklenene eşit). */
  kupiec_p: number | null;
  baseline_historical_violation_pct: number | null;
  baseline_ewma_violation_pct: number | null;
  verdict: VarVerdict;
}
export interface ModelScorecard {
  generated_at: string;
  data_period: { start: string | null; end: string | null };
  direction_models: ScorecardDirectionModel[];
  strategies: ScorecardStrategy[];
  var_levels: ScorecardVarLevel[];
  notes: string[];
  disclaimer: string;
}

export const getModelKarnesi = (signal?: AbortSignal) => api<ModelScorecard>("/api/v1/model-karnesi", { signal });
