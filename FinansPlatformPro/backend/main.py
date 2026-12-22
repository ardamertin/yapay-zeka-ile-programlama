"""FastAPI uygulaması — yüksek hızlı, önbellekli AI & veri servisi."""
from __future__ import annotations

import hmac
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any, Callable, Literal

import pandas as pd
from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.cache import SWRCache, submit_background
from backend.core.config import APP_NAME, BACKTEST_DISCLAIMER, settings
from backend.core.rate_limit import (
    AuthGateMiddleware, BodySizeLimitMiddleware, ClientIPMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware, SlidingWindowLimiter,
    rule,
)
from backend.core.security import (
    DISPLAY_NAME_RULE, PASSWORD_MAX_LENGTH, USERNAME_RULE, create_token, decode_token_claims, is_safe_text, is_valid_username,
    password_problem, recaptcha_enabled, verify_recaptcha,
)
from backend.services import ai_engine, market_data, sentiment_engine
from backend.services.ai_engine import AIEngineError
from backend.services.backtest import BacktestParams, run_backtest
from backend.services.market_data import MarketDataError
from backend.services.avatar_image import MAX_DATA_URI_CHARS
from backend.services.model_scorecard import ScorecardError, load_scorecard
from backend.services.brokers import create_broker, validate_trading_config
from backend.services.order_service import OrderService
from backend.services.portfolio_db import AUTOMATION_LEVELS, ORDER_STATUSES, PASSWORD_REQUIRED, PortfolioError, PortfolioService
from backend.services.risk_engine import RiskLimits

logger = logging.getLogger(APP_NAME)


# --------------------------------------------------------------------------- bağımlılıklar
def _price_tuple(quote: dict[str, Any]) -> tuple[float, str, dict[str, Any]]:
    return float(quote["price"]), quote["currency"], {"as_of": quote.get("price_as_of"), "stale": bool(quote.get("price_stale"))}


def market_price_provider(symbol: str) -> tuple[float, str, dict[str, Any]]:
    """Gösterim fiyatı: canlı veri yoksa son kayıtlı fiyat (`stale`) dönebilir."""
    return _price_tuple(market_data.get_quote(symbol))


def market_order_price_provider(symbol: str) -> tuple[float, str, dict[str, Any]]:
    """Emir/kopyalama fiyatı: yalnızca yaşı MAX_ORDER_PRICE_AGE'i aşmayan canlı fiyat."""
    return _price_tuple(market_data.get_order_quote(symbol))


def market_order_usdtry() -> tuple[float, dict[str, Any]]:
    quote = market_data.get_order_quote("USDTRY=X")
    return float(quote["price"]), {"as_of": quote.get("price_as_of"), "stale": bool(quote.get("price_stale"))}


def create_portfolio_service(database_url: str | None = None) -> PortfolioService:
    svc = PortfolioService(database_url or settings.database_url, market_price_provider, market_data.get_usdtry,
                           market_data.get_eurtry, order_price_provider=market_order_price_provider,
                           order_fx_provider=market_order_usdtry)
    market_data.set_price_store(svc)  # son iyi fiyat veritabanında saklanır (yeniden başlatma sonrası gösterim yedeği)
    return svc


@asynccontextmanager
async def lifespan(app: FastAPI):
    # TRADING_MODE=live + gerçek broker yoksa (veya değer geçersizse) uygulama Türkçe hata ile açılmaz.
    validate_trading_config(settings.trading_mode, settings.broker)
    if not hasattr(app.state, "portfolio"):
        app.state.portfolio = create_portfolio_service()
    if not os.getenv("SECRET_KEY"):
        logger.warning("SECRET_KEY tanımlı değil; geçici anahtar üretildi. Üretimde sabit bir SECRET_KEY verin.")
    if "*" in settings.cors_origins:
        logger.warning("ALLOWED_ORIGINS='*' — tüm kaynaklara izin veriliyor. Üretimde yalnızca ön yüz adresinizi tanımlayın.")
    if settings.warmup_enabled:  # sunucu açılışını bloklamadan arka planda önyükleme
        submit_background(warm_up)
    yield


def get_portfolio_service(request: Request) -> PortfolioService:
    return request.app.state.portfolio


def get_order_service(request: Request) -> OrderService:
    """Broker + risk motoru; uygulamanın portföy servisine bağlıdır (testlerde portföy değişince yeniden kurulur)."""
    svc: PortfolioService = request.app.state.portfolio
    current = getattr(request.app.state, "orders", None)
    if current is None or current.portfolio is not svc:
        broker = create_broker(settings.trading_mode, settings.broker, svc)
        current = request.app.state.orders = OrderService(svc, broker, RiskLimits.from_settings())
    return current


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _bearer(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


SESSION_INVALID = "Oturumunuzun süresi doldu veya geçersiz. Lütfen yeniden giriş yapın."
PASSWORD_SETUP_REQUIRED = "Güvenlik gereği işlem yapabilmek için önce hesabınıza güçlü bir şifre belirlemelisiniz."


def token_owner(token: str | None) -> int | None:
    """İmzası, süresi ve sürümü geçerli belirtecin sahibi. Şifre değişince belirteç sürümü artar; eski belirteçler
    burada reddedilir. Veritabanında olmayan kullanıcılar için yalnızca imza ve süre denetlenir (sürüm 0)."""
    claims = decode_token_claims(token)
    if claims is None:
        return None
    uid, version = claims
    svc = getattr(app.state, "portfolio", None)
    current = svc.token_version(uid) if svc is not None else 0
    return uid if version == (current if current is not None else 0) else None


def issue_token(svc: PortfolioService, user_id: int) -> str:
    return create_token(user_id, version=svc.token_version(user_id) or 0)


def require_session(request: Request, user_id: int = Path(...)) -> int:
    """Geçerli oturum belirteci (giriş veya kayıt sonrası verilen) zorunludur."""
    if token_owner(_bearer(request)) != user_id:
        raise PortfolioError(SESSION_INVALID, 401)
    return user_id


OWNER_ONLY = "Bu işlemi yalnızca hesap sahibi yapabilir."


def require_owner(request: Request, user_id: int = Path(...)) -> int:
    """Geçerli oturum zorunlu (yoksa 401); oturum başka bir hesaba aitse 403."""
    owner = token_owner(_bearer(request))
    if owner is None:
        raise PortfolioError(SESSION_INVALID, 401)
    if owner != user_id:
        raise PortfolioError(OWNER_ONLY, 403)
    return user_id


def authorize_user(request: Request, user_id: int = Path(...),
                   svc: PortfolioService = Depends(get_portfolio_service)) -> int:
    """Alım-satım, döviz takası ve kopyalama: oturum sahibi + güçlü şifreli hesap zorunludur.
    Eski PIN'li veya kimlik bilgisiz hesaplar önce şifre belirlemelidir."""
    require_session(request, user_id)
    if svc.credential_status(user_id) == "legacy":
        raise PortfolioError(PASSWORD_SETUP_REQUIRED, 403)
    return user_id


# Yapay zekâ sonuçları 5 dk taze; sonrasında eski sonuç anında döner, yeniden hesaplama arka planda yapılır.
_ai_cache = SWRCache(ttl=settings.ai_cache_ttl, maxsize=1024, name="yapay zekâ")
# Haber duygusu henüz hazır değilken üretilen geçici XAI sonuçları kısa süre tutulur.
_ai_pending_cache = SWRCache(ttl=15, max_stale=15, maxsize=256, name="geçici yapay zekâ")


def cached_ai(key: tuple, compute: Callable[[], Any]) -> Any:
    return _ai_cache.get(key, compute)


# --------------------------------------------------------------------------- uygulama
# Üretimde (ENV=production) API şeması ve Swagger/ReDoc arayüzleri yayınlanmaz.
app = FastAPI(
    title=f"{APP_NAME} API",
    version=settings.app_version,
    description=f"{APP_NAME} yapay zekâ destekli finans platformu — piyasa verisi, tahmin, risk ve sanal portföy servisleri.",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)
USER_PATH = r"^/api/v1/users/\d+"
RATE_RULES = [
    rule("kayit", "POST", r"^/api/v1/users/?$", settings.rate_limit_signup),
    rule("giris", "POST", r"^/api/v1/auth/login/?$", settings.rate_limit_login),
    rule("islem", "POST", USER_PATH + r"/(buy|sell|fx-swap|copy|ai-order|automation|kill-switch|orders(/\d+/(approve|cancel))?)/?$",
         settings.rate_limit_trade),
    # Profil fotoğrafı yazma/silme "işlem" kotasını paylaşır; okuma (lig listesi) ayrı ve daha geniş kotadadır.
    rule("islem", "PUT,DELETE", USER_PATH + r"/avatar-image/?$", settings.rate_limit_trade),
    rule("islem", "PATCH", USER_PATH + r"/profile/?$", settings.rate_limit_trade),
    # Şifre değiştirme her denemede PBKDF2 hesaplar: ayrı ve sıkı kova (hesap kilidi de ayrıca uygulanır)
    rule("sifre", "POST", USER_PATH + r"/password/?$", settings.rate_limit_password),
    rule("avatar_okuma", "GET", USER_PATH + r"/avatar-image/?$", settings.rate_limit_trade * 4),
    rule("emir_sorgu", "GET", USER_PATH + r"/(orders(/\d+)?|trading-settings)/?$", settings.rate_limit_trade * 2),
    # Yönetici uçları: giriş kovasından ayrı, düşük limitli kendi kovası (denetim kaydı okuma dahil)
    rule("yonetici", "POST,DELETE", r"^/api/v1/admin/", settings.rate_limit_login),
    rule("yonetici", "GET", r"^/api/v1/security/logs/?$", settings.rate_limit_login),
    rule("yapay_zeka", "GET,POST", r"^/api/v1/ai/", settings.rate_limit_ai),
    rule("yapay_zeka", "GET", r"^/api/v1/backtest/?$", settings.rate_limit_ai),  # geriye dönük test: AI kovasıyla aynı kota
    rule("piyasa", "GET", r"^/api/v1/market/", settings.rate_limit_piyasa),
    rule("okuma", "GET", r"^/api/v1/(users(/\d+/(portfolio|transactions))?|leaderboard|model-karnesi)/?$", settings.rate_limit_okuma),
]
# Hız kovası gerektirmeyen uçlar (yöntem, yol). Yeni uç eklenip kovası unutulursa test_rate_limit_coverage kırılır.
RATE_LIMIT_EXEMPT = {
    ("GET", "/api/v1/health"),  # sağlık kontrolü (platform ve çevrimdışı yoklaması)
    ("GET", "/api/v1/config"),  # yalnızca marka ve herkese açık ayarlar
}
rate_limiter = SlidingWindowLimiter()


def _log_rate_limit(bucket: str, ip: str, path: str) -> None:
    svc = getattr(app.state, "portfolio", None)
    if svc is not None:
        svc.log_event("HIZ_SINIRI_ASILDI", ip=ip, detail=f"{bucket} kovası · {path}")


# Üyelik duvarı: yalnızca bu uç noktalar oturumsuz erişilebilir; diğer tüm /api/v1/* istekleri Bearer belirteci ister.
PUBLIC_ENDPOINTS = [
    ("POST", r"^/api/v1/auth/login/?$"),
    ("POST", r"^/api/v1/users/?$"),       # kayıt
    ("GET", r"^/api/v1/health/?$"),
    ("GET", r"^/api/v1/config/?$"),       # yalnızca marka adı ve herkese açık ayarlar (giriş ekranı için)
    ("GET", r"^/api/v1/security/logs/?$"),  # kendi yönetici anahtarıyla korunur
    ("POST", r"^/api/v1/admin/kill-switch/?$"),  # kendi yönetici anahtarıyla korunur
    ("DELETE", r"^/api/v1/admin/users/\d+/avatar-image/?$"),  # kendi yönetici anahtarıyla korunur
]

# Middleware sırası (dıştan içe): istemci IP'si → CORS → güvenlik başlıkları → hız sınırı → üyelik duvarı → gövde boyutu sınırı →
# sıkıştırma → uygulama. CORS en dışta olduğundan 401/413/429 yanıtları da tarayıcıda okunabilir.
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
app.add_middleware(AuthGateMiddleware, verify=lambda token: token_owner(token) is not None, public=PUBLIC_ENDPOINTS)
app.add_middleware(RateLimitMiddleware, rules=RATE_RULES, limiter=rate_limiter, enabled=settings.rate_limit_enabled,
                   on_reject=_log_rate_limit)
app.add_middleware(SecurityHeadersMiddleware, hsts=settings.app_domain not in ("", "localhost"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=False,  # oturum çerez değil Authorization başlığıyla taşınır
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "WWW-Authenticate"],
    max_age=7200,  # ön kontrol (OPTIONS) yanıtı tarayıcıda 2 saat saklanır (Chrome üst sınırı); tekrar eden OPTIONS azalır
)
# En dışta: hız sınırı ve denetim kaydı X-Forwarded-For'un sağdan çözülmüş (sahtelenemeyen) değerini görür.
app.add_middleware(ClientIPMiddleware, trusted_hops=settings.trusted_proxy_hops)


# --------------------------------------------------------------------------- Türkçe hata işleyiciler
_VALIDATION_MESSAGES = {
    "missing": "Bu alan zorunludur.",
    "greater_than": "Değer {gt} değerinden büyük olmalıdır.",
    "greater_than_equal": "Değer en az {ge} olmalıdır.",
    "less_than": "Değer {lt} değerinden küçük olmalıdır.",
    "less_than_equal": "Değer en fazla {le} olmalıdır.",
    "string_too_short": "En az {min_length} karakter girilmelidir.",
    "string_too_long": "En fazla {max_length} karakter girilebilir.",
    "string_pattern_mismatch": "Geçersiz biçim.",
    "too_short": "En az {min_length} öğe seçilmelidir.",
    "too_long": "En fazla {max_length} öğe seçilebilir.",
    "int_parsing": "Geçerli bir tam sayı girilmelidir.",
    "float_parsing": "Geçerli bir sayı girilmelidir.",
    "decimal_parsing": "Geçerli bir sayı girilmelidir.",
    "bool_parsing": "Geçerli bir mantıksal değer (true/false) girilmelidir.",
    "literal_error": "Geçersiz seçim. İzin verilen değerler: {expected}.",
    "json_invalid": "Geçersiz JSON gövdesi.",
    "list_type": "Bir liste girilmelidir.",
    "string_type": "Bir metin girilmelidir.",
    "model_attributes_type": "Geçersiz istek gövdesi.",
    "dict_type": "Geçersiz istek gövdesi.",
}


def _ctx_value(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(int(value)) if float(value).is_integer() else str(value).replace(".", ",")
    return str(value).replace("'", "").replace(" or ", ", ")


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for err in exc.errors():
        if err.get("type") == "value_error" and isinstance((err.get("ctx") or {}).get("error"), ValueError):
            field = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
            errors.append({"field": field, "message": str(err["ctx"]["error"])})
            continue
        template = _VALIDATION_MESSAGES.get(err.get("type", ""), "Geçersiz değer.")
        ctx = {k: _ctx_value(v) for k, v in (err.get("ctx") or {}).items()}
        try:
            message = template.format(**ctx)
        except (KeyError, IndexError):
            message = template
        field = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
        errors.append({"field": field, "message": message})
    return JSONResponse(status_code=422, content={"detail": "İstek doğrulanamadı.", "errors": errors})


_HTTP_MESSAGES = {
    404: "Aradığınız kaynak bulunamadı.",
    405: "Bu HTTP yöntemine izin verilmiyor.",
    401: "Bu işlem için kimlik doğrulaması gereklidir.",
    403: "Bu işlem için yetkiniz bulunmuyor.",
}


@app.exception_handler(StarletteHTTPException)
async def http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) and not exc.detail.isascii() else _HTTP_MESSAGES.get(exc.status_code, "İstek işlenemedi.")
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.exception_handler(MarketDataError)
@app.exception_handler(AIEngineError)
@app.exception_handler(PortfolioError)
async def domain_handler(_: Request, exc: MarketDataError | AIEngineError | PortfolioError) -> JSONResponse:
    retry_after = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message}, headers=headers)


@app.exception_handler(Exception)
async def unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Beklenmeyen hata: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Beklenmeyen bir sunucu hatası oluştu. Lütfen daha sonra tekrar deneyin."})


# --------------------------------------------------------------------------- şemalar
RiskProfile = Literal["dusuk", "orta", "yuksek"]


def _password_or_error(value: Any, username: str | None, missing_message: str) -> str:
    if value is None or not str(value):
        raise ValueError(missing_message)
    problem = password_problem(str(value), username)
    if problem:
        raise ValueError(problem)
    return str(value)


class CreateUserRequest(BaseModel):
    username: str
    display_name: str | None = Field(default=None, max_length=100)
    password: str | None = Field(default=None, validate_default=True)  # zorunlu; politika ihlalinde Türkçe 422
    website: str | None = Field(default=None, max_length=200)          # bal küpü (honeypot): insanlar boş bırakır
    recaptcha_token: str | None = Field(default=None, max_length=4096)

    @field_validator("username")
    @classmethod
    def username_strict(cls, value: str) -> str:
        if not is_valid_username(value.strip()):
            raise ValueError(USERNAME_RULE)
        return value.strip()

    @field_validator("display_name")
    @classmethod
    def display_name_safe(cls, value: str | None) -> str | None:
        if value is not None and not is_safe_text(value):
            raise ValueError(DISPLAY_NAME_RULE)
        return value

    @field_validator("password", mode="before")
    @classmethod
    def password_strong(cls, value: Any, info: ValidationInfo) -> str:
        return _password_or_error(value, info.data.get("username"), PASSWORD_REQUIRED)


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str | None = Field(default=None, max_length=PASSWORD_MAX_LENGTH)
    recaptcha_token: str | None = Field(default=None, max_length=4096)


class SetPasswordRequest(BaseModel):
    password: str | None = Field(default=None, validate_default=True)
    current_password: str | None = Field(default=None, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("password", mode="before")
    @classmethod
    def password_strong(cls, value: Any) -> str:
        return _password_or_error(value, None, "Yeni şifre girilmelidir.")


class UpdateProfileRequest(BaseModel):
    # Uzunluk ve karakter kuralları serviste uygulanır (Türkçe 422); alan sınırı yalnızca aşırı büyük gövdeleri keser.
    display_name: str = Field(max_length=500)


class AvatarImageRequest(BaseModel):
    # Gövde zaten en fazla 64 KB; alan sınırı ayrıca doğrulayıcıda da uygulanır.
    image: str = Field(max_length=MAX_DATA_URI_CHARS)


class TradeRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    quantity: float | None = Field(default=None, gt=0)
    amount: float | None = Field(default=None, gt=0)


class SellRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    quantity: float | None = Field(default=None, gt=0)
    sell_all: bool = False


class FxSwapRequest(BaseModel):
    from_currency: Literal["TRY", "USD"]
    amount: float = Field(gt=0)


class OptimizeRequest(BaseModel):
    symbols: list[str] = Field(min_length=2, max_length=20)
    budget: float = Field(gt=0)
    risk_profile: RiskProfile = "orta"
    period: str = "1y"


class CopyRequest(BaseModel):
    leader_id: int | None = None


class OrderBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["AL", "SAT"]
    quantity: float | None = Field(default=None, gt=0)
    amount: float | None = Field(default=None, gt=0)
    sell_all: bool = False
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_safe(cls, value: str | None) -> str | None:
        if value is not None and not is_safe_text(value):
            raise ValueError("Emir notu HTML veya betik karakterleri içeremez.")
        return value


class AiOrderBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    quantity: float | None = Field(default=None, gt=0)
    amount: float | None = Field(default=None, gt=0)


class AutomationBody(BaseModel):
    level: Literal["oneri", "onayli", "otomatik"]


class KillSwitchBody(BaseModel):
    active: bool


# --------------------------------------------------------------------------- genel
@app.get("/", tags=["Genel"])
def root() -> dict[str, Any]:
    body: dict[str, Any] = {"app": APP_NAME, "status": "çalışıyor", "message": f"{APP_NAME} API hizmetinize hazır."}
    if not settings.is_production:
        body["docs"] = "/docs"
    return body


@app.get("/api/v1/health", tags=["Genel"])
def health(request: Request) -> JSONResponse:
    database = "bağlı"
    svc = getattr(request.app.state, "portfolio", None)
    try:
        if svc is not None:
            svc.ping()
    except Exception as exc:  # pragma: no cover - altyapı hatası
        logger.error("Veritabanı sağlık kontrolü başarısız: %s", exc)
        database = "ulaşılamıyor"
    healthy = database == "bağlı"
    if settings.is_production:  # üretimde altyapı ayrıntısı sızdırılmaz
        return JSONResponse(status_code=200 if healthy else 503, content={"status": "ok" if healthy else "error"})
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "sağlıklı" if healthy else "sorunlu", "app": APP_NAME, "version": settings.app_version,
                 "database": database, "database_engine": "postgresql" if settings.database_url.startswith("postgresql") else "sqlite"},
    )


@app.get("/api/v1/config", tags=["Genel"])
def public_config() -> dict[str, Any]:
    return {
        "app_name": APP_NAME,
        "app_domain": settings.app_domain,
        "version": settings.app_version,
        "language": "tr-TR",
        "initial_balances": {"TRY": float(settings.initial_try_balance), "USD": float(settings.initial_usd_balance)},
        "fx_spread": float(settings.fx_spread),
        "recaptcha_enabled": recaptcha_enabled(),
        "risk_profiles": {k: v["label"] for k, v in ai_engine.RISK_PROFILES.items()},
        "trading_mode": settings.trading_mode,
    }


# --------------------------------------------------------------------------- piyasa
@app.get("/api/v1/market/catalog", tags=["Piyasa"])
def catalog() -> dict[str, Any]:
    return market_data.list_catalog()


@app.get("/api/v1/market/overview", tags=["Piyasa"])
def overview(category: str | None = Query(default=None)) -> dict[str, Any]:
    return market_data.get_market_overview(category)


@app.get("/api/v1/market/quote/{symbol}", tags=["Piyasa"])
def quote(symbol: str) -> dict[str, Any]:
    return market_data.get_quote(symbol)


@app.get("/api/v1/market/search", tags=["Piyasa"])
def search(q: str = Query(min_length=1, max_length=50), limit: int = Query(default=10, ge=1, le=25)) -> dict[str, Any]:
    results = market_data.search(q, limit)
    return {"query": q, "count": len(results), "results": results}


@app.get("/api/v1/market/chart/{symbol}", tags=["Piyasa"])
def chart(symbol: str, period: str = "1y", interval: str = "1d") -> dict[str, Any]:
    return market_data.get_chart(symbol, period, interval)


# --------------------------------------------------------------------------- yapay zekâ
def _usdtry_close(period: str) -> pd.Series | None:
    try:
        return market_data.get_history("USDTRY=X", period, "1d")["Close"]
    except MarketDataError:
        return None


@app.get("/api/v1/ai/forecast/{symbol}", tags=["Yapay Zekâ"])
def ai_forecast(
    symbol: str,
    horizon: int = Query(default=30, ge=5, le=180),
    investment: float | None = Query(default=None, gt=0),
    period: str = "2y",
) -> dict[str, Any]:
    sym = market_data.normalize_symbol(symbol)

    def compute() -> dict[str, Any]:
        df = market_data.get_history(sym, period, "1d")
        result = ai_engine.forecast(df, horizon=horizon, investment=investment, seed=42)
        return {"symbol": sym, "name": market_data.asset_info(sym)["name"], "currency": market_data.resolve_currency(sym, df), **result}

    return cached_ai(("forecast", sym, horizon, investment, period), compute)


@app.get("/api/v1/ai/anomalies/{symbol}", tags=["Yapay Zekâ"])
def ai_anomalies(symbol: str, period: str = "1y", contamination: float = Query(default=0.03, gt=0, le=0.2)) -> dict[str, Any]:
    sym = market_data.normalize_symbol(symbol)

    def compute() -> dict[str, Any]:
        df = market_data.get_history(sym, period, "1d")
        return {"symbol": sym, **ai_engine.detect_anomalies(df, contamination)}

    return cached_ai(("anomalies", sym, period, contamination), compute)


def _ready_sentiment(sym: str) -> dict[str, Any] | None:
    """Haber duygusunu beklemeden getirir: hazır değilse None döner ve hesaplama arka planda başlar."""
    try:
        return sentiment_engine.peek_sentiment(sym, market_data.asset_info(sym)["name"])
    except Exception as exc:  # haber kaynağı hatası teknik kararı engellemez
        logger.info("Duygu analizi atlandı %s: %s", sym, exc)
        return None


def _explain(sym: str, period: str = "1y", include_sentiment: bool = True) -> dict[str, Any]:
    sentiment = _ready_sentiment(sym) if include_sentiment else None
    pending = include_sentiment and sentiment is None

    def compute() -> dict[str, Any]:
        df = market_data.get_history(sym, period, "1d")
        currency = market_data.resolve_currency(sym, df)
        usdtry = _usdtry_close(period) if currency == "TRY" else None
        result = ai_engine.explain_decision(df, currency, usdtry, sentiment)
        if sentiment is not None:
            result["sentiment"] = {k: sentiment[k] for k in ("score", "label", "article_count")}
        result["sentiment_pending"] = pending  # haber duygusu birkaç saniye içinde karara eklenecek
        return {"symbol": sym, "name": market_data.asset_info(sym)["name"], "currency": currency, **result}

    if pending:
        return _ai_pending_cache.get(("explain", sym, period), compute)
    return cached_ai(("explain", sym, period, include_sentiment), compute)


@app.get("/api/v1/ai/explain/{symbol}", tags=["Yapay Zekâ"])
def ai_explain(symbol: str, period: str = "1y", include_sentiment: bool = True) -> dict[str, Any]:
    return _explain(market_data.normalize_symbol(symbol), period, include_sentiment)


_radar_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="radar")


@app.get("/api/v1/ai/radar", tags=["Yapay Zekâ"])
def ai_radar(limit: int = Query(default=5, ge=1, le=20)) -> dict[str, Any]:
    """Tüm katalog varlıklarını tek istekte XAI skoruyla tarar (AI Fırsat Radarı)."""
    result = _radar()
    return {**result, "rankings": result["rankings"][:limit]}


def _radar() -> dict[str, Any]:
    symbols = [a["symbol"] for cat in market_data.list_catalog().values() for a in cat["assets"]]
    # Haber duyguları hazır değilse geçici sonuç kısa süre tutulur; hazır olunca tam sonuç 5 dk önbelleğe girer.
    ready = all(_ready_sentiment(sym) is not None for sym in symbols)

    def compute() -> dict[str, Any]:

        def safe(sym: str) -> dict[str, Any] | None:
            try:
                return _explain(sym)
            except (MarketDataError, AIEngineError) as exc:
                logger.info("Radar taramasında atlandı %s: %s", sym, exc)
                return None

        rows = []
        for res in _radar_executor.map(safe, symbols):
            if res is None:
                continue
            lead = max(res["breakdown"], key=lambda b: b["weight_pct"])
            rows.append({
                "symbol": res["symbol"], "name": res["name"], "decision": res["decision"],
                "confidence_pct": res["confidence_pct"], "composite_score": res["composite_score"],
                "ai_score": round((res["composite_score"] + 1) * 50),
                "top_factor": {"label": lead["label"], "weight_pct": lead["weight_pct"]},
            })
        rows.sort(key=lambda r: (-r["ai_score"], r["symbol"]))
        return {"scanned": len(symbols), "scored": len(rows), "rankings": rows, "sentiment_pending": not ready,
                "note": "AI Skoru, XAI bileşik skorunun 0–100 ölçeğine dönüştürülmüş hâlidir (50 = nötr).",
                "disclaimer": ai_engine.DISCLAIMER}

    return cached_ai(("radar",), compute) if ready else _ai_pending_cache.get(("radar",), compute)


# --------------------------------------------------------------------------- arka plan önyükleme (warm-up)
def warm_up() -> None:
    """Popüler sembollerin fiyat, grafik, haber duygusu, XAI, anomali ve risk konisi sonuçlarını paralel olarak önbelleğe alır;
    ardından ısı haritası ve AI radarını hazırlar. İlk kullanıcı soğuk önbellekle karşılaşmaz."""
    started = time.monotonic()

    def one(sym: str) -> None:
        try:
            sym = market_data.normalize_symbol(sym)
            market_data.get_quote(sym)
            market_data.get_chart(sym, "1y", "1d")
            sentiment_engine.get_sentiment(sym, market_data.asset_info(sym)["name"])
            _explain(sym)
            # Terminal ekranının varsayılan istekleri (anomali + Monte Carlo risk konisi) de hazır olsun
            ai_anomalies(sym, period="1y", contamination=0.03)
            ai_forecast(sym, horizon=30, investment=10000, period="2y")
        except Exception as exc:
            logger.info("Önyükleme atlandı %s: %s", sym, exc)

    # 1) Hazırlık: Yahoo oturum çerezi tek istekle alınır; ardından gelen paralel istekler kısıtlamaya takılmaz.
    #    USD/TRY tüm TL varlıkların dolar bazlı değerlemesinde ortaktır.
    market_data.prime("USDTRY=X", timeout=30)
    # 2) Popüler semboller — sınırlı paralellik (indirmeler ayrıca küresel olarak sınırlandırılır)
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="onyukleme") as pool:
        list(pool.map(one, settings.warmup_symbols))
    for task in (market_data.get_market_overview, _radar):
        try:
            task()
        except Exception as exc:
            logger.info("Önyükleme adımı atlandı: %s", exc)
    logger.info("Önyükleme tamamlandı (%.1f sn).", time.monotonic() - started)


@app.get("/api/v1/ai/sentiment/{symbol}", tags=["Yapay Zekâ"])
def ai_sentiment(symbol: str) -> dict[str, Any]:
    sym = market_data.normalize_symbol(symbol)
    return sentiment_engine.get_sentiment(sym, market_data.asset_info(sym)["name"])


@app.post("/api/v1/ai/optimize", tags=["Yapay Zekâ"])
def ai_optimize(body: OptimizeRequest) -> dict[str, Any]:
    symbols = list(dict.fromkeys(market_data.normalize_symbol(s) for s in body.symbols))
    if len(symbols) < 2:
        raise AIEngineError("Portföy optimizasyonu için en az 2 farklı varlık seçilmelidir.")
    usdtry = market_data.get_history("USDTRY=X", body.period, "1d")["Close"]
    usdtry.index = usdtry.index.normalize()
    usdtry = usdtry[~usdtry.index.duplicated(keep="last")]
    series: dict[str, pd.Series] = {}
    for sym in symbols:
        df = market_data.get_history(sym, body.period, "1d")
        close = df["Close"].copy()
        close.index = close.index.normalize()
        close = close[~close.index.duplicated(keep="last")]
        currency = market_data.resolve_currency(sym, df)
        if currency == "USD":
            rate = usdtry.reindex(close.index.union(usdtry.index)).sort_index().ffill().reindex(close.index)
            close = close * rate
        elif currency != "TRY":
            raise AIEngineError(f"'{sym}' {currency} cinsinden; optimizasyonda yalnızca TRY veya USD varlıklar desteklenir.")
        series[sym] = close
    prices = pd.DataFrame(series).dropna()
    result = ai_engine.optimize_portfolio(prices, body.budget, body.risk_profile)
    result["currency"] = "TRY"
    result["note"] = "USD cinsinden varlıklar güncel USD/TRY kuruyla TL'ye çevrilerek değerlendirilmiştir; adetler TL fiyatına göre hesaplanmıştır."
    return result


# --------------------------------------------------------------------------- strateji / geriye dönük test
BACKTEST_MIN_CANDLES = 60
BacktestPeriod = Literal["1y", "2y"]
_DEFAULT_BACKTEST_PARAMS = BacktestParams()


def periods_per_year_for_symbol(symbol: str) -> int:
    """Kripto piyasaları 7/24 işlem görür (365 gün); diğer varlıklarda 252 işlem günü esas alınır."""
    is_crypto = symbol in market_data.BINANCE_SYMBOLS or market_data.asset_info(symbol)["category"] == "kripto"
    return 365 if is_crypto else BacktestParams().periods_per_year


@app.get("/api/v1/backtest", tags=["Strateji"])
def backtest_endpoint(
    symbol: str = Query(min_length=1, max_length=32),
    period: BacktestPeriod = "1y",
    commission_pct: float = Query(default=_DEFAULT_BACKTEST_PARAMS.commission_pct, ge=0, le=0.05),
    slippage_pct: float = Query(default=_DEFAULT_BACKTEST_PARAMS.slippage_pct, ge=0, le=0.05),
) -> dict[str, Any]:
    sym = market_data.normalize_symbol(symbol)
    df = market_data.get_history(sym, period, "1d")
    if len(df) < BACKTEST_MIN_CANDLES:
        raise MarketDataError(
            f"'{sym}' için geriye dönük test yapılabilecek yeterli veri yok (en az {BACKTEST_MIN_CANDLES} mum gereklidir).",
            400,
        )
    params = BacktestParams(commission_pct=commission_pct, slippage_pct=slippage_pct,
                            periods_per_year=periods_per_year_for_symbol(sym))
    result = run_backtest(df, params=params)
    return {
        "symbol": sym,
        "period": period,
        "periods_per_year": params.periods_per_year,
        **result,
        "disclaimer": BACKTEST_DISCLAIMER,
    }


# --------------------------------------------------------------------------- portföy
BOT_REJECTED = "Kayıt isteği doğrulanamadı. Lütfen sayfayı yenileyip tekrar deneyin."


def _require_human(token: str | None, username: str | None, ip: str | None, svc: PortfolioService, action: str) -> None:
    """RECAPTCHA_SECRET_KEY tanımlıysa Google reCAPTCHA v2 belirtecini doğrular; başarısızsa 400 + denetim kaydı."""
    problem = verify_recaptcha(token, ip)
    if problem:
        svc.log_event("RECAPTCHA_BASARISIZ", ip=ip, username=username, detail=f"{action}: {problem}")
        raise PortfolioError(problem, 400)


@app.post("/api/v1/users", tags=["Portföy"], status_code=201)
def create_user(body: CreateUserRequest, request: Request,
                svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    ip = client_ip(request)
    if body.website:  # gizli alanı yalnızca botlar doldurur
        svc.log_event("BOT_ENGELLENDI", ip=ip, username=body.username, detail="Bal küpü (website) alanı dolu")
        raise PortfolioError(BOT_REJECTED, 400)
    _require_human(body.recaptcha_token, body.username, ip, svc, "Kayıt")
    user = svc.create_user(body.username, body.display_name, body.password)
    message = "Hesabınız oluşturuldu. Sanal cüzdanınıza başlangıç bakiyesi tanımlandı. Hesabınız güçlü şifreyle korunuyor."
    return {"message": message, "user": user, "token": issue_token(svc, user["id"])}


@app.post("/api/v1/auth/login", tags=["Portföy"])
def login(body: LoginRequest, request: Request, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    ip = client_ip(request)
    _require_human(body.recaptcha_token, body.username, ip, svc, "Giriş")
    user = svc.authenticate(body.username, body.password or None, ip=ip)
    message = f"Hoş geldiniz, {user['display_name']}!"
    if user["password_upgrade_required"]:
        message += " Güvenlik gereği işlem yapabilmek için hesabınıza güçlü bir şifre belirleyin."
    return {"message": message, "user": user, "token": issue_token(svc, user["id"]),
            "password_upgrade_required": user["password_upgrade_required"]}


@app.post("/api/v1/users/{user_id}/password", tags=["Portföy"])
def set_password(body: SetPasswordRequest, request: Request, user_id: int = Depends(require_session),
                 svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    user = svc.set_password(user_id, body.password, body.current_password, ip=client_ip(request))
    return {"message": "Şifreniz kaydedildi. Diğer cihazlardaki oturumlar kapatıldı; bundan sonra girişte bu şifre istenecek.",
            "user": user, "token": issue_token(svc, user_id)}


@app.patch("/api/v1/users/{user_id}/profile", tags=["Portföy"])
def update_profile(body: UpdateProfileRequest, user_id: int = Depends(require_owner),
                   svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Yalnızca oturum sahibi kendi görünen adını değiştirir; kullanıcı adı değişmez."""
    user = svc.set_display_name(user_id, body.display_name)
    return {"message": "Görünen adınız güncellendi.", "user": user}


@app.put("/api/v1/users/{user_id}/avatar-image", tags=["Portföy"])
def put_avatar_image(body: AvatarImageRequest, request: Request, user_id: int = Depends(require_owner),
                     svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Yalnızca oturum sahibi kendi profil fotoğrafını yükler; görsel sunucuda doğrulanıp yeniden kodlanır."""
    user = svc.set_avatar_image(user_id, body.image, ip=client_ip(request))
    return {"message": "Profil fotoğrafınız kaydedildi.", "user": user}


@app.delete("/api/v1/users/{user_id}/avatar-image", tags=["Portföy"])
def delete_avatar_image(request: Request, user_id: int = Depends(require_owner),
                        svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    user = svc.clear_avatar_image(user_id, ip=client_ip(request))
    return {"message": "Profil fotoğrafınız kaldırıldı.", "user": user}


@app.get("/api/v1/users/{user_id}/avatar-image", tags=["Portföy"])
def get_avatar_image(user_id: int, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Lig ve profil görünümleri için tek kullanıcının fotoğrafı (üyelik duvarı arkasında; liste yanıtlarını şişirmez)."""
    return {"user_id": user_id, "image": svc.get_avatar_image(user_id)}


@app.get("/api/v1/users", tags=["Portföy"])
def list_users(request: Request, svc: PortfolioService = Depends(get_portfolio_service)) -> list[dict[str, Any]]:
    """Bakiye ve şifre durumu yalnızca oturum sahibinin kendi kaydında döner."""
    return svc.list_users(viewer_id=token_owner(_bearer(request)))


@app.get("/api/v1/users/{user_id}/portfolio", tags=["Portföy"])
def portfolio(user_id: int, request: Request, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Hesap sahibi portföyünün tamamını, diğer üyeler yalnızca kamusal görünümü (ağırlık ve yüzdeler) alır."""
    if token_owner(_bearer(request)) == user_id:
        return svc.get_portfolio(user_id)
    public = svc.get_public_portfolio(user_id)
    for row in public["holdings"]:
        row["name"] = market_data.asset_info(row["symbol"])["name"]
    return public


@app.get("/api/v1/users/{user_id}/transactions", tags=["Portföy"])
def transactions(user_id: int = Depends(require_session), limit: int = Query(default=50, ge=1, le=500),
                 svc: PortfolioService = Depends(get_portfolio_service)) -> list[dict[str, Any]]:
    """İşlem geçmişi yalnızca hesabın sahibine açıktır."""
    return svc.transactions(user_id, limit)


@app.post("/api/v1/users/{user_id}/buy", tags=["Portföy"])
def buy(body: TradeRequest, request: Request, user_id: int = Depends(authorize_user),
        orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    return orders.submit(user_id, market_data.normalize_symbol(body.symbol), "AL", body.quantity, body.amount,
                         ip=client_ip(request))


@app.post("/api/v1/users/{user_id}/sell", tags=["Portföy"])
def sell(body: SellRequest, request: Request, user_id: int = Depends(authorize_user),
         orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    return orders.submit(user_id, market_data.normalize_symbol(body.symbol), "SAT", body.quantity,
                         sell_all=body.sell_all, ip=client_ip(request))


@app.post("/api/v1/users/{user_id}/fx-swap", tags=["Portföy"])
def fx_swap(body: FxSwapRequest, request: Request, user_id: int = Depends(authorize_user),
            svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.fx_swap(user_id, body.from_currency, body.amount, ip=client_ip(request))


@app.post("/api/v1/users/{user_id}/copy", tags=["Portföy"])
def copy_portfolio(request: Request, body: CopyRequest | None = None, user_id: int = Depends(authorize_user),
                   svc: PortfolioService = Depends(get_portfolio_service),
                   orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    ip = client_ip(request)
    orders.guard_bulk(user_id, ip)
    result = svc.copy_portfolio(user_id, body.leader_id if body else None, ip=ip)
    return {**result, "order_id": orders.record_bulk(user_id, result, ip)}


# --------------------------------------------------------------------------- emir altyapısı (broker + risk motoru)
@app.get("/api/v1/users/{user_id}/trading-settings", tags=["Emir"])
def trading_settings(user_id: int = Depends(require_session),
                     orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    svc = orders.portfolio
    level = svc.automation_level(user_id)
    return {
        "trading_mode": settings.trading_mode,
        "broker": orders.broker.name,
        "is_live": orders.broker.is_live,
        "automation_level": level,
        "automation_label": AUTOMATION_LEVELS[level],
        "automation_levels": AUTOMATION_LEVELS,
        "kill_switch": svc.user_kill_switch(user_id),
        "global_kill_switch": svc.global_kill_switch(),
        "limits": orders.limits.as_dict(),
        "daily_realized_pnl_try": float(svc.realized_pnl_since(user_id)),
    }


@app.post("/api/v1/users/{user_id}/automation", tags=["Emir"])
def set_automation(body: AutomationBody, user_id: int = Depends(authorize_user),
                   svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    level = svc.set_automation_level(user_id, body.level)
    return {"message": f"Otomasyon seviyeniz '{AUTOMATION_LEVELS[level]}' olarak güncellendi.", "automation_level": level}


@app.post("/api/v1/users/{user_id}/kill-switch", tags=["Emir"])
def set_kill_switch(body: KillSwitchBody, user_id: int = Depends(require_session),
                    svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Acil durdurma tek istekle açılır; açıkken hesaptan hiçbir emir verilemez."""
    active = svc.set_user_kill_switch(user_id, body.active)
    message = ("Acil durdurma etkinleştirildi; hesabınızdan yeni emir verilmeyecek." if active
               else "Acil durdurma kapatıldı; emirler yeniden risk kontrolüyle kabul ediliyor.")
    return {"message": message, "kill_switch": active}


@app.post("/api/v1/users/{user_id}/orders", tags=["Emir"])
def place_order(body: OrderBody, request: Request, user_id: int = Depends(authorize_user),
                orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    return orders.submit(user_id, market_data.normalize_symbol(body.symbol), body.side, body.quantity, body.amount,
                         body.sell_all, reason=body.reason, ip=client_ip(request))


@app.post("/api/v1/users/{user_id}/ai-order", tags=["Emir"])
def ai_order(body: AiOrderBody, request: Request, user_id: int = Depends(authorize_user),
             orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    """Yapay zekâ kararını otomasyon seviyesine göre öneri, onay bekleyen emir veya (yalnızca sanal broker'da) emir yapar."""
    sym = market_data.normalize_symbol(body.symbol)
    decision = _explain(sym)
    result = orders.ai_order(user_id, sym, decision, body.quantity, body.amount, ip=client_ip(request))
    return {
        **result,
        "symbol": sym,
        "decision_label": decision.get("decision_label"),
        "confidence_pct": decision.get("confidence_pct"),
        "summary": decision.get("summary"),
        "disclaimer": ai_engine.DISCLAIMER,
    }


@app.get("/api/v1/users/{user_id}/orders", tags=["Emir"])
def list_orders(user_id: int = Depends(require_session), limit: int = Query(default=50, ge=1, le=500),
                status: str | None = Query(default=None), svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    if status is not None and status not in ORDER_STATUSES:
        raise PortfolioError(f"Geçersiz emir durumu. İzin verilen değerler: {', '.join(ORDER_STATUSES)}.", 422)
    rows = svc.list_orders(user_id, limit, status)
    return {"count": len(rows), "orders": rows}


@app.get("/api/v1/users/{user_id}/orders/{order_id}", tags=["Emir"])
def get_order(order_id: int, user_id: int = Depends(require_session),
              svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.get_order(user_id, order_id)


@app.post("/api/v1/users/{user_id}/orders/{order_id}/approve", tags=["Emir"])
def approve_order(order_id: int, request: Request, user_id: int = Depends(authorize_user),
                  orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    return orders.approve(user_id, order_id, ip=client_ip(request))


@app.post("/api/v1/users/{user_id}/orders/{order_id}/cancel", tags=["Emir"])
def cancel_order(order_id: int, user_id: int = Depends(authorize_user),
                 orders: OrderService = Depends(get_order_service)) -> dict[str, Any]:
    return orders.cancel(user_id, order_id)


@app.get("/api/v1/model-karnesi", tags=["Yapay Zekâ"])
def model_scorecard() -> dict[str, Any]:
    """Modellerin geçmiş veride ölçülmüş isabeti (dosyadan, süreç içi önbellekli; dış çağrı yok)."""
    try:
        card = load_scorecard(settings.model_scorecard_path)
    except ScorecardError as exc:
        raise PortfolioError(exc.message, exc.status_code) from None
    return {**card, "disclaimer": BACKTEST_DISCLAIMER}


@app.get("/api/v1/leaderboard", tags=["Portföy"])
def leaderboard(limit: int = Query(default=20, ge=1, le=100),
                svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    rows = svc.leaderboard(limit)
    stale_symbols = sorted({sym for row in rows for sym in row["stale_symbols"]})
    return {"title": "Yatırımcı Ligi", "count": len(rows), "rankings": rows, "stale_symbols": stale_symbols}


# --------------------------------------------------------------------------- güvenlik denetim kaydı (yönetici)
def _require_admin(request: Request) -> None:
    """ADMIN_TOKEN tanımsızsa veya `X-Admin-Token` eşleşmiyorsa uç nokta yokmuş gibi 404 döner."""
    supplied = request.headers.get("X-Admin-Token", "")
    if not settings.admin_token or not hmac.compare_digest(supplied.encode(), settings.admin_token.encode()):
        raise StarletteHTTPException(status_code=404)


@app.get("/api/v1/security/logs", tags=["Güvenlik"], include_in_schema=False)
def security_logs(request: Request, limit: int = Query(default=100, ge=1, le=500), event: str | None = None,
                  svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Yalnızca ADMIN_TOKEN tanımlıysa ve `X-Admin-Token` başlığı eşleşirse açılır; aksi hâlde 404 döner."""
    _require_admin(request)
    rows = svc.security_logs(limit, event)
    return {"count": len(rows), "logs": rows}


@app.post("/api/v1/admin/kill-switch", tags=["Güvenlik"], include_in_schema=False)
def admin_kill_switch(body: KillSwitchBody, request: Request,
                      svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Platform geneli acil durdurma. Yalnızca ADMIN_TOKEN tanımlıysa ve `X-Admin-Token` eşleşirse açılır; aksi hâlde 404."""
    _require_admin(request)
    active = svc.set_global_kill_switch(body.active)
    svc.log_event("ACIL_DURDURMA", ip=client_ip(request), detail="Platform acil durdurma " + ("açıldı" if active else "kapatıldı"))
    message = ("Platform genelinde acil durdurma etkinleştirildi; hiçbir emir kabul edilmeyecek." if active
               else "Platform genelinde acil durdurma kapatıldı.")
    return {"message": message, "global_kill_switch": active}


@app.delete("/api/v1/admin/users/{user_id}/avatar-image", tags=["Güvenlik"], include_in_schema=False)
def admin_remove_avatar_image(user_id: int, request: Request,
                              svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    """Uygunsuz profil fotoğrafını kaldırır. Yalnızca ADMIN_TOKEN tanımlıysa ve `X-Admin-Token` eşleşirse açılır."""
    _require_admin(request)
    user = svc.admin_remove_avatar_image(user_id, ip=client_ip(request))
    return {"message": f"{user['username']} kullanıcısının profil fotoğrafı kaldırıldı.", "user_id": user_id,
            "has_avatar_image": user["has_avatar_image"]}
