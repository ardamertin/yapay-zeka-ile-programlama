"""FastAPI uygulaması — yüksek hızlı, önbellekli AI & veri servisi."""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Any, Callable, Literal

import pandas as pd
from cachetools import TTLCache
from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.config import APP_NAME, settings
from backend.core.security import create_token, verify_token
from backend.services import ai_engine, market_data, sentiment_engine
from backend.services.ai_engine import AIEngineError
from backend.services.market_data import MarketDataError
from backend.services.portfolio_db import PortfolioError, PortfolioService

logger = logging.getLogger(APP_NAME)


# --------------------------------------------------------------------------- bağımlılıklar
def market_price_provider(symbol: str) -> tuple[float, str]:
    quote = market_data.get_quote(symbol)
    return float(quote["price"]), quote["currency"]


def create_portfolio_service(database_url: str | None = None) -> PortfolioService:
    return PortfolioService(database_url or settings.database_url, market_price_provider, market_data.get_usdtry)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "portfolio"):
        app.state.portfolio = create_portfolio_service()
    if not os.getenv("SECRET_KEY"):
        logger.warning("SECRET_KEY tanımlı değil; geçici anahtar üretildi. Üretimde sabit bir SECRET_KEY verin.")
    yield


def get_portfolio_service(request: Request) -> PortfolioService:
    return request.app.state.portfolio


def _bearer(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


def authorize_user(request: Request, user_id: int = Path(...),
                   svc: PortfolioService = Depends(get_portfolio_service)) -> int:
    """PIN korumalı hesaplarda işlem yapmak için geçerli oturum belirteci gerekir; PIN'siz eski hesaplar serbesttir."""
    if svc.has_pin(user_id) and not verify_token(_bearer(request), user_id):
        raise PortfolioError("Oturumunuzun süresi doldu veya geçersiz. Lütfen PIN kodunuzla yeniden giriş yapın.", 401)
    return user_id


_ai_cache: TTLCache = TTLCache(maxsize=512, ttl=settings.ai_cache_ttl)
_ai_lock = threading.Lock()


def cached_ai(key: tuple, compute: Callable[[], Any]) -> Any:
    with _ai_lock:
        if key in _ai_cache:
            return _ai_cache[key]
    value = compute()
    with _ai_lock:
        _ai_cache[key] = value
    return value


# --------------------------------------------------------------------------- uygulama
app = FastAPI(
    title=f"{APP_NAME} API",
    version=settings.app_version,
    description=f"{APP_NAME} yapay zekâ destekli finans platformu — piyasa verisi, tahmin, risk ve sanal portföy servisleri.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials="*" not in settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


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
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(Exception)
async def unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Beklenmeyen hata: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Beklenmeyen bir sunucu hatası oluştu. Lütfen daha sonra tekrar deneyin."})


# --------------------------------------------------------------------------- şemalar
RiskProfile = Literal["dusuk", "orta", "yuksek"]


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    display_name: str | None = Field(default=None, max_length=100)
    pin: str | None = Field(default=None, max_length=6)


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    pin: str | None = Field(default=None, max_length=6)


class SetPinRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=6)
    current_pin: str | None = Field(default=None, max_length=6)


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


# --------------------------------------------------------------------------- genel
@app.get("/", tags=["Genel"])
def root() -> dict[str, Any]:
    return {"app": APP_NAME, "status": "çalışıyor", "message": f"{APP_NAME} API hizmetinize hazır.", "docs": "/docs"}


@app.get("/api/v1/health", tags=["Genel"])
def health(request: Request) -> JSONResponse:
    database = "bağlı"
    svc = getattr(request.app.state, "portfolio", None)
    try:
        if svc is not None:
            with svc.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - altyapı hatası
        logger.error("Veritabanı sağlık kontrolü başarısız: %s", exc)
        database = "ulaşılamıyor"
    healthy = database == "bağlı"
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
        "risk_profiles": {k: v["label"] for k, v in ai_engine.RISK_PROFILES.items()},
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


def _safe_sentiment(sym: str) -> dict[str, Any] | None:
    try:
        return sentiment_engine.get_sentiment(sym, market_data.asset_info(sym)["name"])
    except Exception as exc:  # haber kaynağı hatası teknik kararı engellemez
        logger.info("Duygu analizi atlandı %s: %s", sym, exc)
        return None


@app.get("/api/v1/ai/explain/{symbol}", tags=["Yapay Zekâ"])
def ai_explain(symbol: str, period: str = "1y", include_sentiment: bool = True) -> dict[str, Any]:
    sym = market_data.normalize_symbol(symbol)

    def compute() -> dict[str, Any]:
        df = market_data.get_history(sym, period, "1d")
        currency = market_data.resolve_currency(sym, df)
        usdtry = _usdtry_close(period) if currency == "TRY" else None
        sentiment = _safe_sentiment(sym) if include_sentiment else None
        result = ai_engine.explain_decision(df, currency, usdtry, sentiment)
        if sentiment is not None:
            result["sentiment"] = {k: sentiment[k] for k in ("score", "label", "article_count")}
        return {"symbol": sym, "name": market_data.asset_info(sym)["name"], "currency": currency, **result}

    return cached_ai(("explain", sym, period, include_sentiment), compute)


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


# --------------------------------------------------------------------------- portföy
@app.post("/api/v1/users", tags=["Portföy"], status_code=201)
def create_user(body: CreateUserRequest, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    user = svc.create_user(body.username, body.display_name, body.pin or None)
    message = "Hesabınız oluşturuldu. Sanal cüzdanınıza başlangıç bakiyesi tanımlandı."
    if user["has_pin"]:
        message += " Hesabınız PIN ile korunuyor."
    return {"message": message, "user": user, "token": create_token(user["id"])}


@app.post("/api/v1/auth/login", tags=["Portföy"])
def login(body: LoginRequest, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    user = svc.authenticate(body.username, body.pin or None)
    return {"message": f"Hoş geldiniz, {user['display_name']}!", "user": user, "token": create_token(user["id"])}


@app.post("/api/v1/users/{user_id}/pin", tags=["Portföy"])
def set_pin(body: SetPinRequest, user_id: int = Depends(authorize_user),
            svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    user = svc.set_pin(user_id, body.pin, body.current_pin)
    return {"message": "PIN kodunuz kaydedildi. Bundan sonra girişte PIN istenecek.", "user": user, "token": create_token(user_id)}


@app.get("/api/v1/users", tags=["Portföy"])
def list_users(svc: PortfolioService = Depends(get_portfolio_service)) -> list[dict[str, Any]]:
    return svc.list_users()


@app.get("/api/v1/users/{user_id}/portfolio", tags=["Portföy"])
def portfolio(user_id: int, svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.get_portfolio(user_id)


@app.get("/api/v1/users/{user_id}/transactions", tags=["Portföy"])
def transactions(user_id: int, limit: int = Query(default=50, ge=1, le=500),
                 svc: PortfolioService = Depends(get_portfolio_service)) -> list[dict[str, Any]]:
    return svc.transactions(user_id, limit)


@app.post("/api/v1/users/{user_id}/buy", tags=["Portföy"])
def buy(body: TradeRequest, user_id: int = Depends(authorize_user), svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.buy(user_id, market_data.normalize_symbol(body.symbol), body.quantity, body.amount)


@app.post("/api/v1/users/{user_id}/sell", tags=["Portföy"])
def sell(body: SellRequest, user_id: int = Depends(authorize_user), svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.sell(user_id, market_data.normalize_symbol(body.symbol), body.quantity, body.sell_all)


@app.post("/api/v1/users/{user_id}/fx-swap", tags=["Portföy"])
def fx_swap(body: FxSwapRequest, user_id: int = Depends(authorize_user), svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.fx_swap(user_id, body.from_currency, body.amount)


@app.post("/api/v1/users/{user_id}/copy", tags=["Portföy"])
def copy_portfolio(body: CopyRequest | None = None, user_id: int = Depends(authorize_user),
                   svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    return svc.copy_portfolio(user_id, body.leader_id if body else None)


@app.get("/api/v1/leaderboard", tags=["Portföy"])
def leaderboard(limit: int = Query(default=20, ge=1, le=100),
                svc: PortfolioService = Depends(get_portfolio_service)) -> dict[str, Any]:
    rows = svc.leaderboard(limit)
    return {"title": "Yatırımcı Ligi", "count": len(rows), "rankings": rows}
