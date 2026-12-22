"""Merkezî uygulama ayarları — marka adı dahil tüm yapılandırmanın tek kaynağı."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

APP_NAME: str = os.getenv("APP_NAME", "FinansCore")
APP_DOMAIN: str = os.getenv("APP_DOMAIN", "finanscore.com.tr")

DEFAULT_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl={hl}&gl={gl}&ceid={ceid}"


DEV_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000"


def _allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS") or os.getenv("CORS_ORIGINS") or DEV_ORIGINS
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def normalize_database_url(url: str) -> str:
    """Supabase/Render biçimindeki `postgres://` ve `postgresql://` adreslerini psycopg 3 sürücüsüne yönlendirir."""
    url = url.strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@dataclass(frozen=True)
class Settings:
    app_name: str = APP_NAME
    app_domain: str = APP_DOMAIN
    app_version: str = os.getenv("APP_VERSION", "1.1.0")
    database_url: str = normalize_database_url(os.getenv("DATABASE_URL") or f"sqlite:///{(BASE_DIR / 'finans.db').as_posix()}")
    # İzinli ön yüz adresleri: ALLOWED_ORIGINS (eski adı CORS_ORIGINS) tanımlıysa YALNIZCA bu adresler;
    # tanımlı değilse geliştirme ortamı (localhost:3000).
    cors_origins: list[str] = field(default_factory=lambda: _allowed_origins())
    cors_origin_regex: str | None = os.getenv("CORS_ORIGIN_REGEX") or None  # yalnızca açıkça verilirse uygulanır

    # Ortam: ENV=production → Swagger/ReDoc kapalı, sağlık yanıtı sade
    environment: str = (os.getenv("ENV") or os.getenv("ENVIRONMENT") or "development").strip().lower()
    max_body_bytes: int = int(os.getenv("MAX_BODY_BYTES", str(64 * 1024)))
    # Model Karnesi (ölçüm sonuçları) dosyası; scripts/model_karnesi_olustur.py üretir
    model_scorecard_path: str = os.getenv("MODEL_SCORECARD_PATH", str(BASE_DIR / "data" / "model_karnesi.json"))
    audit_high_value_try: Decimal = Decimal(os.getenv("AUDIT_HIGH_VALUE_TRY", "50000"))
    admin_token: str | None = os.getenv("ADMIN_TOKEN") or None  # tanımlıysa denetim kaydı uç noktası açılır
    password_hash_iterations: int = int(os.getenv("PASSWORD_HASH_ITERATIONS", "600000"))
    password_hash_concurrency: int = int(os.getenv("PASSWORD_HASH_CONCURRENCY", "2"))  # aynı anda en fazla PBKDF2 hesabı

    # Google reCAPTCHA v2 — RECAPTCHA_SECRET_KEY boşsa doğrulama kapalıdır (geliştirme/test)
    recaptcha_secret_key: str | None = os.getenv("RECAPTCHA_SECRET_KEY") or None
    recaptcha_allowed_hostnames: list[str] = field(default_factory=lambda: [
        h.strip() for h in os.getenv("RECAPTCHA_ALLOWED_HOSTNAMES", "").split(",") if h.strip()
    ])

    # IP bazlı hız sınırları (istek / dakika)
    rate_limit_enabled: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() not in ("0", "false", "hayir", "hayır")
    # İstemci IP'si: X-Forwarded-For sağdan okunur, iç ağ atlamaları atlanır, bu kadar genel IP sayılır.
    # 1: tek vekil (Render/Railway kenarı). 0: başlık yok sayılır (uygulama doğrudan internete açıksa).
    trusted_proxy_hops: int = int(os.getenv("TRUSTED_PROXY_HOPS", "1"))
    rate_limit_signup: int = int(os.getenv("RATE_LIMIT_SIGNUP", "3"))
    rate_limit_login: int = int(os.getenv("RATE_LIMIT_LOGIN", "10"))
    rate_limit_trade: int = int(os.getenv("RATE_LIMIT_TRADE", "30"))
    rate_limit_ai: int = int(os.getenv("RATE_LIMIT_AI", "40"))
    rate_limit_password: int = int(os.getenv("RATE_LIMIT_PASSWORD", "5"))  # şifre değiştirme (her deneme PBKDF2)
    # Okuma kovaları: yoğun bir oturum dakikada ≈64 piyasa ve ≈31 diğer GET isteği atar (hesap: PR açıklaması).
    # Varsayılanlar bunun 5 katından fazladır; aynı ağı (okul/ev) paylaşan birkaç kişi tek IP'den girebilir.
    rate_limit_piyasa: int = int(os.getenv("RATE_LIMIT_PIYASA", "360"))  # /api/v1/market/*
    rate_limit_okuma: int = int(os.getenv("RATE_LIMIT_OKUMA", "240"))    # diğer GET uçları (portföy, lig, geçmiş, karne)

    # Veritabanı bağlantı havuzu (yalnızca PostgreSQL)
    db_pool_size: int = int(os.getenv("DB_POOL_SIZE", "5"))
    db_max_overflow: int = int(os.getenv("DB_MAX_OVERFLOW", "5"))
    db_pool_recycle: int = int(os.getenv("DB_POOL_RECYCLE", "300"))

    # Oturum belirteci (tüm /api/v1 uç noktaları). Üretimde SECRET_KEY sabit verilmelidir; aksi hâlde
    # her yeniden başlatmada oturumlar geçersizleşir.
    secret_key: str = os.getenv("SECRET_KEY") or secrets.token_urlsafe(48)
    token_ttl_hours: int = int(os.getenv("TOKEN_TTL_HOURS", "168"))
    login_max_attempts: int = int(os.getenv("LOGIN_MAX_ATTEMPTS") or os.getenv("PIN_MAX_ATTEMPTS") or "5")
    login_lock_minutes: int = int(os.getenv("LOGIN_LOCK_MINUTES") or os.getenv("PIN_LOCK_MINUTES") or "5")

    # Önbellek süreleri (saniye)
    quote_cache_ttl: int = int(os.getenv("QUOTE_CACHE_TTL", "60"))
    history_cache_ttl: int = int(os.getenv("HISTORY_CACHE_TTL", "60"))
    search_cache_ttl: int = int(os.getenv("SEARCH_CACHE_TTL", "3600"))
    ai_cache_ttl: int = int(os.getenv("AI_CACHE_TTL", "300"))
    news_cache_ttl: int = int(os.getenv("NEWS_CACHE_TTL", "1800"))
    # Önbellekler stale-while-revalidate çalışır: süre dolunca eski veri anında döner, yenileme arka planda yapılır.
    external_timeout: float = float(os.getenv("EXTERNAL_TIMEOUT", "5"))  # yfinance / RSS / reCAPTCHA (sn)
    # Yahoo'ya aynı anda gönderilecek en fazla indirme: ani istek patlaması hız kısıtlamasına (boş yanıt) yol açar
    max_parallel_downloads: int = int(os.getenv("MAX_PARALLEL_DOWNLOADS", "4"))
    # Başarısız indirme sembol bazında hatırlanır; bu sürede sağlayıcıya yeniden gidilmez (sn)
    market_error_ttl: int = int(os.getenv("MARKET_ERROR_TTL", "30"))  # zaman aşımı / ağ hatası; 429'da başlangıç
    market_backoff_max: int = int(os.getenv("MARKET_BACKOFF_MAX", "300"))  # 429'da üstel artışın üst sınırı
    market_not_found_first_ttl: int = int(os.getenv("MARKET_NOT_FOUND_FIRST_TTL", "60"))  # katalog dışı ilk boş yanıt
    market_not_found_ttl: int = int(os.getenv("MARKET_NOT_FOUND_TTL", "600"))  # süre bitince yine boşsa "sembol yok"
    market_backoff_max_entries: int = int(os.getenv("MARKET_BACKOFF_MAX_ENTRIES", "2000"))  # bellek üst sınırı
    # Emir fiyatı en fazla bu kadar eski olabilir (sn; verinin sağlayıcıdan alındığı andan itibaren). Aşılırsa
    # önce taze fiyat çekilir, o da olmazsa emir 503 ile reddedilir.
    max_order_price_age: int = int(os.getenv("MAX_ORDER_PRICE_AGE", "900"))
    # Son iyi fiyat veritabanına (last_prices) sembol başına en fazla bu sıklıkta yazılır (sn); yalnızca gösterim yedeği
    last_price_persist_interval: int = int(os.getenv("LAST_PRICE_PERSIST_INTERVAL", "300"))
    leaderboard_cache_ttl: int = int(os.getenv("LEADERBOARD_CACHE_TTL", "30"))  # lig sonucu bellekte (sn); 0 = kapalı
    warmup_enabled: bool = os.getenv("WARMUP_ENABLED", "true").lower() not in ("0", "false", "hayir", "hayır")
    warmup_symbols: list[str] = field(default_factory=lambda: [s.strip() for s in os.getenv(
        "WARMUP_SYMBOLS", "THYAO.IS,ASELS.IS,BTC-USD,ETH-USD,AAPL,GC=F,USDTRY=X,EURTRY=X").split(",") if s.strip()])

    # Haber yedek kaynağı: {query}, {hl}, {gl}, {ceid} yer tutuculu RSS adresi (boş bırakılırsa kapalı)
    news_rss_template: str = os.getenv("NEWS_RSS_TEMPLATE", DEFAULT_NEWS_RSS)

    # Sanal cüzdan başlangıç bakiyeleri
    initial_try_balance: Decimal = Decimal(os.getenv("INITIAL_TRY_BALANCE", "100000"))
    initial_usd_balance: Decimal = Decimal(os.getenv("INITIAL_USD_BALANCE", "10000"))
    fx_spread: Decimal = Decimal(os.getenv("FX_SPREAD", "0.002"))  # 0.002 = %0,2

    monte_carlo_simulations: int = int(os.getenv("MONTE_CARLO_SIMULATIONS", "1000"))

    # İşlem modu: "demo" (yalnızca sanal PaperBroker) | "live" (gerçek broker; henüz hiçbiri tanımlı değil)
    trading_mode: str = (os.getenv("TRADING_MODE") or "demo").strip().lower()
    broker: str = (os.getenv("BROKER") or "paper").strip().lower()

    # Risk motoru limitleri — her emir bu limitlerden geçer (sınır değerin kendisi kabul edilir)
    risk_max_order_try: Decimal = Decimal(os.getenv("RISK_MAX_ORDER_TRY", "100000"))        # tek emir üst tutarı (TL karşılığı)
    risk_max_position_pct: Decimal = Decimal(os.getenv("RISK_MAX_POSITION_PCT", "25"))     # tek sembolün portföydeki en fazla payı (%)
    risk_max_daily_loss_try: Decimal = Decimal(os.getenv("RISK_MAX_DAILY_LOSS_TRY", "10000"))  # günlük gerçekleşen zarar sınırı

    @property
    def is_production(self) -> bool:
        return self.environment in ("production", "prod", "uretim", "üretim")


settings = Settings()

DISCLAIMER = (
    "Bu içerik yapay zekâ modelleri tarafından üretilmiştir ve yatırım tavsiyesi değildir. "
    "Yatırım kararlarınızı kendi araştırmanıza dayanarak veriniz."
)

ORDER_PRICE_UNAVAILABLE = "Güncel fiyat alınamadığı için emir verilemedi; biraz sonra tekrar deneyin."

BACKTEST_DISCLAIMER = (
    f"{DISCLAIMER} Geçmiş performans sonuçları gelecekteki getiriyi garanti etmez."
)
