"""Çok kullanıcılı sanal portföy servisi (SQLite / PostgreSQL uyumlu, SQLAlchemy 2.0)."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Callable, Iterator

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, create_engine, event,
    func, inspect, select, text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import ORDER_PRICE_UNAVAILABLE, normalize_database_url, settings
from backend.services.avatar_image import AvatarImageError, sanitize_avatar_image
from backend.core.security import (
    DISPLAY_NAME_LENGTH_RULE, DISPLAY_NAME_MAX_LENGTH, DISPLAY_NAME_RULE, USERNAME_RULE, hash_ip, hash_password, is_safe_text, is_valid_username, password_problem,
    verify_password,
)

logger = logging.getLogger(__name__)

MONEY = Decimal("0.01")
QTY = Decimal("0.000001")
PRICE = Decimal("0.000001")
MIN_QTY = Decimal("0.000001")
WHOLE_LOT_SUFFIX = ".IS"  # Borsa İstanbul: kesirli lot alınıp satılamaz
WHOLE_LOT_RULE = "BIST hisseleri yalnızca tam lot olarak alınıp satılabilir."
CURRENCIES = ("TRY", "USD")

# sembol -> (fiyat, para birimi) veya (fiyat, para birimi, {"as_of": ISO zaman, "stale": kalıcı yedek mi})
PriceProvider = Callable[[str], tuple]
FxProvider = Callable[[], float]                   # USD/TRY (veya EUR/TRY) kuru
# Yazma kilidinin içinde çağrılan risk kontrolleri; reddederse hata yükseltir ve işlem geri alınır
OrderRiskCheck = Callable[[Session, "User", Decimal, str], None]  # (oturum, kilitli kullanıcı, tutar, para birimi)
BulkRiskCheck = Callable[[Session, "User"], None]

# Soğuk portföy isteğinde kur ve fiyatlar paralel çekilir (dış indirme sınırı market_data içinde ayrıca uygulanır)
_fetch_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="portfoy-fiyat")


class PortfolioError(Exception):
    def __init__(self, message: str, status_code: int = 400, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after  # 503'te `Retry-After` başlığı (sn)


@dataclass(frozen=True)
class PriceInfo:
    price: Decimal
    currency: str
    as_of: datetime | None  # fiyatın sağlayıcıdan alındığı an
    stale: bool = False     # kalıcı yedekten (yalnızca gösterim); emirde asla kullanılmaz

    @property
    def as_of_iso(self) -> str | None:
        return self.as_of.isoformat() if self.as_of else None


@dataclass(frozen=True)
class RiskQuotes:
    """Risk değerlendirmesinin kilitten ÖNCE çekilen kur ve fiyatları (kilit içinde ağ çağrısı yapılmaz)."""
    rate: Decimal
    prices: dict[str, PriceInfo | None]


def _parse_time(value: Any) -> datetime | None:
    if value is None:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


TR_TZ = timezone(timedelta(hours=3))  # Türkiye saati (2016'dan beri yaz saati uygulaması yok)


def start_of_trading_day(now: datetime | None = None) -> datetime:
    """Günlük zarar sınırı için günün başlangıcı: Türkiye saatiyle 00:00 (UTC olarak döner)."""
    local = (now or _now()).astimezone(TR_TZ)
    return datetime.combine(local.date(), dtime.min, tzinfo=TR_TZ).astimezone(timezone.utc)


def _d(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _money(value: Decimal) -> Decimal:
    return _d(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def _qty(value: Decimal) -> Decimal:
    return _d(value).quantize(QTY, rounding=ROUND_DOWN)


def is_whole_lot_symbol(symbol: str) -> bool:
    return symbol.upper().endswith(WHOLE_LOT_SUFFIX)


def _floor_lots(symbol: str, value: Decimal) -> Decimal:
    """Hesaplanan miktarı sembolün lot adımına aşağı yuvarlar (BIST: tam lot, diğerleri: 6 ondalık)."""
    return _d(value).quantize(Decimal(1) if is_whole_lot_symbol(symbol) else QTY, rounding=ROUND_DOWN)


def resolve_buy_quantity(symbol: str, price: Decimal, quantity: Any, amount: Any) -> Decimal:
    """Alış miktarı. BIST'te elle girilen kesirli lot reddedilir, tutardan hesaplanan lot aşağı yuvarlanır."""
    if (quantity is None) == (amount is None):
        raise PortfolioError("Lot miktarı veya tutar alanlarından yalnızca biri girilmelidir.")
    if quantity is not None:
        if is_whole_lot_symbol(symbol) and _d(quantity) % 1 != 0:
            raise PortfolioError(WHOLE_LOT_RULE, 422)
        qty = _qty(quantity)
    else:
        qty = _floor_lots(symbol, _d(amount) / price)
        if qty < 1 and _d(amount) > 0 and is_whole_lot_symbol(symbol):
            raise PortfolioError(f"{WHOLE_LOT_RULE} Girilen tutar 1 lot {symbol} için yeterli değil (1 lot: {_fmt(price)}).", 422)
    if qty < MIN_QTY:
        raise PortfolioError("İşlem miktarı en az 0,000001 lot olmalıdır.")
    return qty


def check_sell_lots(symbol: str, quantity: Any, held: Decimal) -> None:
    """BIST satışında kesirli miktar reddedilir; tek istisna eldeki (eski, kesirli) pozisyonun tamamının satılmasıdır."""
    if is_whole_lot_symbol(symbol) and _d(quantity) % 1 != 0 and _d(quantity) != held:
        raise PortfolioError(WHOLE_LOT_RULE, 422)


def _fmt_qty(value: Decimal) -> str:
    text = f"{_d(value).normalize():f}"
    return text.replace(".", ",")


def _fmt(value: Decimal) -> str:
    text = f"{_money(value):,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


# --------------------------------------------------------------------------- modeller
class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    # Veritabanı seviyesinde son savunma hattı: bakiye hiçbir koşulda eksiye düşemez (yeni kurulumlarda)
    __table_args__ = (
        CheckConstraint("try_balance >= 0", name="ck_users_try_balance_nonnegative"),
        CheckConstraint("usd_balance >= 0", name="ck_users_usd_balance_nonnegative"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    try_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    usd_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    # Sütun adı geriye dönük uyumluluk için korunur: eski kayıtlarda PIN, yenilerinde şifre özeti tutulur.
    pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    credential_kind: Mapped[str | None] = mapped_column(String(10), nullable=True, default=None)  # "password" | NULL (eski)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Otomasyon seviyesi: "oneri" | "onayli" | "otomatik" (NULL → "oneri"); hesap bazlı acil durdurma
    automation_level: Mapped[str | None] = mapped_column(String(10), nullable=True, default=None)
    kill_switch: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    # Profil fotoğrafı: sunucuda yeniden kodlanmış 256x256 WebP data URI'si (en fazla ~40 KB) veya NULL
    avatar_image: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    # Oturum belirteci sürümü (NULL → 0): şifre değişince artar, eski sürümlü belirteçler geçersizleşir
    token_version: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    holdings: Mapped[list["Holding"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Holding(Base):
    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint("user_id", "symbol", name="uq_holding_user_symbol"),
        CheckConstraint("quantity >= 0", name="ck_holdings_quantity_nonnegative"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    currency: Mapped[str] = mapped_column(String(3))
    quantity: Mapped[Decimal] = mapped_column(Numeric(28, 6))
    avg_cost: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    user: Mapped[User] = relationship(back_populates="holdings")


class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # ALIS, SATIS, DOVIZ_TAKASI
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    currency: Mapped[str] = mapped_column(String(3))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(28, 6), nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    price_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # fiyat/kur alınma anı
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class SecurityLog(Base):
    """Güvenlik denetim kaydı. IP adresi açık tutulmaz; anahtarlı özeti saklanır."""
    __tablename__ = "security_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event: Mapped[str] = mapped_column(String(40), index=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str | None] = mapped_column(String(50), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class OrderAudit(Base):
    """Emir denetim kaydı: kim, ne, neden, risk sonucu ve gerçekleşme sonucu. Her emir (öneri dahil) bir satırdır."""
    __tablename__ = "order_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20))            # kullanici | yapay_zeka | kopyalama
    automation_level: Mapped[str] = mapped_column(String(10))
    broker: Mapped[str] = mapped_column(String(20))
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(3))               # AL | SAT
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(28, 6), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    sell_all: Mapped[bool] = mapped_column(Boolean, default=False)
    price: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    value_try: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)          # neden (kullanıcı notu / AI özeti)
    risk_approved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    risk_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    result_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    filled_quantity: Mapped[Decimal | None] = mapped_column(Numeric(28, 6), nullable=True)
    price_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class LastPrice(Base):
    """Sembolün son iyi fiyatı: yeniden başlatmadan sonra canlı veri alınamazsa YALNIZCA gösterim yedeği."""
    __tablename__ = "last_prices"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    price: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    currency: Mapped[str] = mapped_column(String(8))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SystemFlag(Base):
    """Platform geneli anahtarlar (ör. acil durdurma). Yeniden başlatmada kaybolmaması için veritabanında tutulur."""
    __tablename__ = "system_flags"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


KIND_LABELS = {"ALIS": "Alış", "SATIS": "Satış", "DOVIZ_TAKASI": "Döviz Takası"}

AUTOMATION_LEVELS = {"oneri": "Yalnızca öneri", "onayli": "Onaylı emir", "otomatik": "Otomatik emir"}
DEFAULT_AUTOMATION_LEVEL = "oneri"
ORDER_STATUSES = {
    "ONERI": "Öneri (emir verilmedi)",
    "ONAY_BEKLIYOR": "Onay bekliyor",
    "ISLENIYOR": "İşleniyor",
    "REDDEDILDI": "Risk motoru reddetti",
    "GERCEKLESTI": "Gerçekleşti",
    "IPTAL": "İptal edildi",
    "HATA": "Gerçekleşemedi",
}
GLOBAL_KILL_SWITCH = "global_kill_switch"

# Denetim kaydı olay türleri ve görünen etiketleri
PUBLIC_USER_FIELDS = ("id", "username", "display_name", "created_at", "has_avatar_image")
PUBLIC_HOLDING_FIELDS = ("symbol", "currency", "weight_pct", "unrealized_pnl_pct", "price_stale", "price_as_of")

SECURITY_EVENTS = {
    "SIFRE_HATALI": "Hatalı şifre denemesi",
    "PIN_HATALI": "Hatalı PIN denemesi (eski kayıt)",
    "RECAPTCHA_BASARISIZ": "Robot doğrulaması (reCAPTCHA) başarısız",
    "HESAP_KILITLENDI": "Hesap geçici olarak kilitlendi",
    "HIZ_SINIRI_ASILDI": "İstek hız sınırı aşıldı",
    "YUKSEK_TUTARLI_ISLEM": "Yüksek tutarlı işlem",
    "BOT_ENGELLENDI": "Otomatik (bot) kayıt girişimi engellendi",
    "ACIL_DURDURMA": "Platform acil durdurma değişikliği",
    "AVATAR_YUKLENDI": "Profil fotoğrafı yüklendi",
    "AVATAR_SILINDI": "Profil fotoğrafı kullanıcı tarafından silindi",
    "AVATAR_YONETICI_KALDIRDI": "Profil fotoğrafı yönetici tarafından kaldırıldı",
}


PASSWORD_REQUIRED = "Hesap oluşturmak için güçlü bir şifre belirlemelisiniz."
INVALID_CREDENTIALS = "Kullanıcı adı veya şifre hatalı."
_DUMMY_HASH = hash_password("Zamanlama-Esitleme-1", iterations=1000)  # olmayan kullanıcıda süre farkını azaltır

# Sonradan eklenen sütunlar: eski veritabanlarına başlangıçta otomatik eklenir (geriye dönük uyumluluk)
# Yeni tablolar (order_audit, system_flags, last_prices) Base.metadata.create_all ile eski veritabanlarında da oluşturulur.
_ADDED_COLUMNS = {"users": {"pin_hash": "VARCHAR(255)", "credential_kind": "VARCHAR(10)",
                            "automation_level": "VARCHAR(10)", "kill_switch": "BOOLEAN",
                            "avatar_image": "TEXT", "token_version": "INTEGER"},
                  "transactions": {"price_as_of": "TIMESTAMP WITH TIME ZONE"},
                  "order_audit": {"price_as_of": "TIMESTAMP WITH TIME ZONE"}}

# Belirteç sürümü önbelleği (sn): her istekte veritabanına gidilmez. Şifre bu süreçte değişirse önbellek anında
# güncellenir; birden çok süreç/örnek varsa diğerleri eski belirteci en fazla bu süre kadar daha kabul eder.
TOKEN_VERSION_CACHE_SECONDS = 30.0
PASSWORD_CHANGED_CONCURRENTLY = "Şifreniz bu sırada başka bir oturumda değiştirildi. Lütfen yeniden giriş yapın."


def engine_options(url: str) -> dict[str, Any]:
    """Veritabanı türüne göre SQLAlchemy motor ayarları (PostgreSQL için bağlantı havuzu)."""
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if shares_one_connection(url):
            kwargs["poolclass"] = StaticPool
    elif url.startswith("postgresql"):
        kwargs.update(
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_recycle=settings.db_pool_recycle,
            pool_timeout=30,
            # Supabase/PgBouncer işlem kipinde hazırlanmış ifadeler desteklenmez
            connect_args={"prepare_threshold": None, "connect_timeout": 10, "application_name": settings.app_name},
        )
    return kwargs


def shares_one_connection(url: str) -> bool:
    """Bellek içi SQLite tek bir bağlantıyı (StaticPool) tüm iş parçacıklarıyla paylaşır."""
    return url in ("sqlite://", "sqlite:///:memory:")


class SerializedSession(Session):
    """Paylaşılan tek bağlantıyı (StaticPool) oturum açıkken kilitleyen oturum.

    StaticPool'da bir iş parçacığının oturumu kapanırken bağlantıda ROLLBACK çalışır; kilit olmazsa başka bir iş
    parçacığının (ör. arka planda `save_last_price`) yarım kalan işlemini sessizce geri alır ya da sqlite3
    bağlantısını aynı anda iki iş parçacığı kullanır. Kilit yeniden girilebilir: aynı iş parçacığında iç içe oturum
    ve `_write_tx` içindeki okuma kilitlenmez. Kilit, oturumu açan iş parçacığında `close()` ile bırakılır."""

    def __init__(self, *args: Any, connection_lock: threading.RLock, **kwargs: Any):
        connection_lock.acquire()
        self._connection_lock: threading.RLock | None = connection_lock
        try:
            super().__init__(*args, **kwargs)
        except BaseException:
            self._release_connection_lock()
            raise

    def _release_connection_lock(self) -> None:
        lock, self._connection_lock = self._connection_lock, None
        if lock is not None:
            lock.release()

    def close(self) -> None:
        try:
            super().close()
        finally:
            self._release_connection_lock()


def _iso_or_none(value: datetime | None) -> str | None:
    moment = _parse_time(value)
    return moment.isoformat() if moment else None


def _copy_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "stale_symbols": list(r["stale_symbols"])} for r in rows]


# --------------------------------------------------------------------------- servis
class PortfolioService:
    def __init__(self, database_url: str | None, price_provider: PriceProvider, fx_provider: FxProvider,
                 eur_provider: FxProvider | None = None, order_price_provider: PriceProvider | None = None,
                 order_fx_provider: FxProvider | None = None):
        """`price_provider`/`fx_provider`: gösterim (kalıcı yedek fiyat dönebilir). `order_*`: para hareketi için
        taze fiyat/kur (verilmezse gösterim sağlayıcısı kullanılır; yaş ve yedek denetimi yine uygulanır)."""
        url = normalize_database_url(database_url or settings.database_url)
        # SQLite 'SELECT ... FOR UPDATE' desteklemez: tüm para hareketleri süreç içi tek yazma kilidiyle sıralanır.
        # PostgreSQL'de satır kilitleri (FOR UPDATE) eşzamanlılığı korur; ek süreç kilidi gerekmez.
        self._write_lock: threading.RLock | None = threading.RLock() if url.startswith("sqlite") else None
        self.engine = create_engine(url, **engine_options(url))
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _):  # pragma: no cover - sürücü kancası
                dbapi_conn.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self._migrate()
        if shares_one_connection(url):
            self.SessionLocal = sessionmaker(self.engine, class_=SerializedSession, expire_on_commit=False,
                                             connection_lock=self._write_lock)
        else:
            self.SessionLocal = sessionmaker(self.engine, expire_on_commit=False)
        self.price_provider = price_provider
        self.fx_provider = fx_provider
        self.eur_provider = eur_provider
        self.order_price_provider = order_price_provider or price_provider
        self.order_fx_provider = order_fx_provider or fx_provider
        self._board_cache: dict[int, tuple[float, int, list[dict[str, Any]]]] = {}
        self._board_generation = 0
        self._board_lock = threading.Lock()
        self._failed_logins: dict[str, list[float]] = {}
        self._token_versions: dict[int, tuple[int, float]] = {}
        self._login_lock = threading.Lock()

    @contextmanager
    def _write_tx(self, invalidate: bool = True) -> Iterator[Session]:
        """Atomik yazma işlemi: kilit + tek transaction. Bakiye kontrolleri yalnızca bunun içinde yapılır.
        Başarılı yazmadan sonra lig önbelleği geçersizleşir (`invalidate=False`: ligi etkilemeyen kayıtlar)."""
        if self._write_lock is None:
            with self.SessionLocal.begin() as session:
                yield session
        else:
            with self._write_lock:
                with self.SessionLocal.begin() as session:
                    yield session
        if invalidate:
            self._invalidate_leaderboard()

    def _invalidate_leaderboard(self) -> None:
        with self._board_lock:
            self._board_generation += 1
            self._board_cache.clear()

    def _migrate(self) -> None:
        inspector = inspect(self.engine)
        with self.engine.begin() as conn:
            for table, columns in _ADDED_COLUMNS.items():
                existing = {c["name"] for c in inspector.get_columns(table)}
                for name, ddl in columns.items():
                    if name not in existing:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))

    # ---------------------------------------------------------------- yardımcılar
    def _rate(self) -> Decimal:
        rate = _d(self.fx_provider())
        if rate <= 0:
            raise PortfolioError("Geçerli bir USD/TRY kuru alınamadı.", 503)
        return rate

    def _eur_rate(self) -> Decimal | None:
        """EUR/TRY kuru yalnızca gösterim içindir; alınamazsa None döner ve istemci TL gösterimine düşer."""
        if self.eur_provider is None:
            return None
        try:
            rate = _d(self.eur_provider())
        except Exception:
            return None
        return rate if rate > 0 else None

    def _price_info(self, symbol: str, provider: PriceProvider) -> PriceInfo:
        result = provider(symbol)
        price, currency = result[0], str(result[1]).upper()
        meta = result[2] if len(result) > 2 and result[2] else {}
        if currency not in CURRENCIES:
            raise PortfolioError(f"'{symbol}' {currency} cinsinden işlem görüyor; yalnızca TRY veya USD cinsinden varlıklar alınıp satılabilir.")
        price = _d(price).quantize(PRICE)
        if price <= 0:
            raise PortfolioError(f"'{symbol}' için geçerli bir fiyat alınamadı.", 503)
        return PriceInfo(price, currency, _parse_time(meta.get("as_of")), bool(meta.get("stale")))

    def _price(self, symbol: str) -> tuple[Decimal, str]:
        info = self._price_info(symbol, self.price_provider)
        return info.price, info.currency

    @staticmethod
    def _order_price_error(exc: Exception) -> PortfolioError:
        """Sağlayıcı hatası: 4xx (ör. sembol yok) aynen, diğerleri "güncel fiyat alınamadı" (503 + Retry-After)."""
        status = getattr(exc, "status_code", None)
        if isinstance(status, int) and status < 500:
            return PortfolioError(getattr(exc, "message", str(exc)), status)
        retry = getattr(exc, "retry_after", None) or settings.market_error_ttl
        return PortfolioError(ORDER_PRICE_UNAVAILABLE, 503, retry_after=int(retry))

    def _check_order_freshness(self, as_of: datetime | None, stale: bool) -> None:
        """Kalıcı yedek fiyat/kur emirde asla kullanılmaz; yaşı MAX_ORDER_PRICE_AGE'i aşan fiyat reddedilir.
        Zaman bilgisi vermeyen sağlayıcının fiyatı (ör. testlerdeki sabit fiyat) alındığı anda sayılır."""
        too_old = as_of is not None and (_now() - as_of).total_seconds() > settings.max_order_price_age
        if stale or too_old:
            raise PortfolioError(ORDER_PRICE_UNAVAILABLE, 503, retry_after=int(settings.market_error_ttl))

    def _order_price(self, symbol: str) -> PriceInfo:
        """Emir/kopyalama fiyatı: yalnızca taze canlı fiyat."""
        try:
            info = self._price_info(symbol, self.order_price_provider)
        except PortfolioError:
            raise
        except Exception as exc:
            raise self._order_price_error(exc) from None
        self._check_order_freshness(info.as_of, info.stale)
        return info

    def _order_rate(self) -> Decimal:
        """Para hareketinde (döviz takası, kopyalamadaki otomatik takas) kullanılan USD/TRY: taze canlı kur."""
        try:
            raw = self.order_fx_provider()
        except Exception as exc:
            raise self._order_price_error(exc) from None
        if isinstance(raw, tuple):  # (kur, {"as_of", "stale"})
            rate, meta = _d(raw[0]), raw[1] or {}
            self._check_order_freshness(_parse_time(meta.get("as_of")), bool(meta.get("stale")))
        else:
            rate = _d(raw)
        if rate <= 0:
            raise PortfolioError("Geçerli bir USD/TRY kuru alınamadı.", 503)
        return rate

    @staticmethod
    def _locked_user(session: Session, user_id: int) -> User:
        user = session.execute(select(User).where(User.id == user_id).with_for_update()).scalar_one_or_none()
        if user is None:
            raise PortfolioError("Kullanıcı bulunamadı.", 404)
        return user

    @staticmethod
    def _balance_attr(currency: str) -> str:
        return "try_balance" if currency == "TRY" else "usd_balance"

    @staticmethod
    def _user_dict(user: User, include_image: bool = False) -> dict[str, Any]:
        """Liste yanıtlarında yalnızca `has_avatar_image` döner; görselin kendisi yalnızca hesap sahibinin
        kendi profil yanıtlarına (`include_image=True`) veya ayrı görsel ucuna eklenir."""
        has_password = user.credential_kind == "password" and bool(user.pin_hash)
        data = {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            "has_password": has_password,
            "password_upgrade_required": not has_password,  # eski PIN'li / kimlik bilgisiz hesaplar
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "has_avatar_image": bool(user.avatar_image),
        }
        if include_image:
            data["avatar_image"] = user.avatar_image
        return data

    # ---------------------------------------------------------------- kullanıcılar
    def create_user(self, username: str, display_name: str | None = None, password: str | None = None) -> dict[str, Any]:
        """Yeni hesap açar; güçlü şifre zorunludur (PBKDF2-SHA256, yüksek iterasyon)."""
        username = (username or "").strip()
        if not is_valid_username(username):
            raise PortfolioError(USERNAME_RULE, 422)
        username = username.lower()
        display_name = (display_name or "").strip() or username
        if len(display_name) > DISPLAY_NAME_MAX_LENGTH or not is_safe_text(display_name):
            raise PortfolioError(DISPLAY_NAME_RULE, 422)
        if not password:
            raise PortfolioError(PASSWORD_REQUIRED, 422)
        problem = password_problem(password, username)
        if problem:
            raise PortfolioError(problem, 422)
        password_hash = hash_password(password)
        with self._write_tx() as session:
            user = User(
                username=username,
                display_name=display_name,
                try_balance=_money(settings.initial_try_balance),
                usd_balance=_money(settings.initial_usd_balance),
                pin_hash=password_hash,
                credential_kind="password",
            )
            session.add(user)
            try:
                session.flush()
            except IntegrityError:
                raise PortfolioError("Bu kullanıcı adı zaten kullanımda.", 409) from None
            return self._user_dict(user)

    def get_user(self, user_id: int) -> dict[str, Any]:
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            if user is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            return self._user_dict(user)

    # ---------------------------------------------------------------- kimlik doğrulama
    def _check_lock(self, username: str) -> None:
        window = settings.login_lock_minutes * 60
        with self._login_lock:
            attempts = [t for t in self._failed_logins.get(username, []) if time.time() - t < window]
            self._failed_logins[username] = attempts
            if len(attempts) >= settings.login_max_attempts:
                remaining = max(1, int((window - (time.time() - attempts[0])) // 60) + 1)
                raise PortfolioError(f"Çok sayıda hatalı giriş denemesi yapıldı. Lütfen {remaining} dakika sonra tekrar deneyin.", 429)

    def _record_failure(self, username: str, ip: str | None = None, user_id: int | None = None) -> None:
        window = settings.login_lock_minutes * 60
        with self._login_lock:
            attempts = [t for t in self._failed_logins.get(username, []) if time.time() - t < window] + [time.time()]
            self._failed_logins[username] = attempts
            locked = len(attempts) == settings.login_max_attempts
        self.log_event("SIFRE_HATALI", ip=ip, user_id=user_id, username=username, detail=f"{len(attempts)}. hatalı deneme")
        if locked:
            self.log_event("HESAP_KILITLENDI", ip=ip, user_id=user_id, username=username,
                           detail=f"{settings.login_max_attempts} hatalı deneme sonrası {settings.login_lock_minutes} dk kilit")

    def authenticate(self, username: str, password: str | None = None, ip: str | None = None) -> dict[str, Any]:
        """Şifre (veya eski hesaplarda PIN) doğrular. Kullanıcı yoksa da aynı genel hata döner (hesap keşfi engellenir).
        Kimlik bilgisi hiç tanımlanmamış eski hesaplar giriş yapıp hemen şifre belirlemelidir."""
        username = (username or "").strip().lower()[:50]
        self._check_lock(username)
        with self.SessionLocal() as session:
            user = session.execute(select(User).where(User.username == username)).scalar_one_or_none()
            if user is None:
                verify_password(password or "", _DUMMY_HASH)
                self._record_failure(username, ip)
                raise PortfolioError(INVALID_CREDENTIALS, 401)
            if user.pin_hash and not (password and verify_password(password, user.pin_hash)):
                self._record_failure(username, ip, user.id)
                raise PortfolioError(INVALID_CREDENTIALS, 401)
            with self._login_lock:
                self._failed_logins.pop(username, None)
            return self._user_dict(user, include_image=True)

    def set_password(self, user_id: int, password: str, current_password: str | None = None,
                     ip: str | None = None) -> dict[str, Any]:
        """Şifre belirler/değiştirir. Mevcut bir kimlik bilgisi (şifre veya eski PIN) varsa önce o doğrulanır.
        Maliyet sırası: ucuz denetimler → hesap kilidi → mevcut şifre (tek PBKDF2) → yeni özet. Hatalı denemede yeni
        özet hiç hesaplanmaz ve yazma kilidi tutulmaz. Başarıda belirteç sürümü artar; eski oturumlar geçersizleşir."""
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            if user is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            username, verified_hash = user.username, user.pin_hash
        problem = password_problem(password, username)
        if problem:
            raise PortfolioError(problem, 422)
        if verified_hash:
            self._check_lock(username)
            if not current_password or not verify_password(current_password, verified_hash):
                self._record_failure(username, ip, user_id)
                raise PortfolioError("Mevcut şifre (veya eski PIN) hatalı.", 401)
        new_hash = hash_password(password)
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            if user.pin_hash != verified_hash:  # doğrulama ile yazma arasında başka bir istek şifreyi değiştirdi
                raise PortfolioError(PASSWORD_CHANGED_CONCURRENTLY, 409)
            user.pin_hash = new_hash
            user.credential_kind = "password"
            user.token_version = (user.token_version or 0) + 1
            version = user.token_version
            data = self._user_dict(user, include_image=True)
        with self._login_lock:
            self._failed_logins.pop(username, None)
            self._token_versions[user_id] = (version, time.monotonic())
        return data

    def token_version(self, user_id: int) -> int | None:
        """Kullanıcının geçerli belirteç sürümü (kullanıcı yoksa None). Kısa süreli bellek önbelleğiyle okunur."""
        now = time.monotonic()
        with self._login_lock:
            cached = self._token_versions.get(user_id)
        if cached and now - cached[1] < TOKEN_VERSION_CACHE_SECONDS:
            return cached[0]
        with self.SessionLocal() as session:
            row = session.execute(select(User.token_version).where(User.id == user_id)).first()
        if row is None:
            return None
        version = row[0] or 0
        with self._login_lock:
            if len(self._token_versions) > 50_000:
                self._token_versions.clear()
            self._token_versions[user_id] = (version, now)
        return version

    def credential_status(self, user_id: int) -> str | None:
        """None: kullanıcı yok, "password": güçlü şifreli hesap, "legacy": eski PIN'li veya kimlik bilgisiz hesap."""
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            return "password" if user.credential_kind == "password" and user.pin_hash else "legacy"

    # ---------------------------------------------------------------- görünen ad
    def set_display_name(self, user_id: int, display_name: object) -> dict[str, Any]:
        """Yalnızca görünen adı değiştirir; kullanıcı adı hiçbir zaman değişmez."""
        clean = display_name.strip() if isinstance(display_name, str) else ""
        if not clean or len(clean) > DISPLAY_NAME_MAX_LENGTH:
            raise PortfolioError(DISPLAY_NAME_LENGTH_RULE, 422)
        if not is_safe_text(clean):
            raise PortfolioError(DISPLAY_NAME_RULE, 422)
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            user.display_name = clean
            return self._user_dict(user)

    # ---------------------------------------------------------------- profil fotoğrafı
    def set_avatar_image(self, user_id: int, data_uri: object, ip: str | None = None) -> dict[str, Any]:
        """Görseli doğrulayıp yeniden kodlar ve kaydeder; ham yükleme hiçbir zaman saklanmaz."""
        try:
            clean = sanitize_avatar_image(data_uri)
        except AvatarImageError as exc:
            raise PortfolioError(exc.message, 422) from None
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            user.avatar_image = clean
            result = self._user_dict(user, include_image=True)
        self.log_event("AVATAR_YUKLENDI", ip=ip, user_id=user_id, username=result["username"])
        return result

    def clear_avatar_image(self, user_id: int, ip: str | None = None) -> dict[str, Any]:
        result, removed = self._remove_avatar(user_id)
        if removed:
            self.log_event("AVATAR_SILINDI", ip=ip, user_id=user_id, username=result["username"])
        return result

    def admin_remove_avatar_image(self, user_id: int, ip: str | None = None) -> dict[str, Any]:
        """Yönetici denetimi: uygunsuz fotoğrafı kaldırır. Kayıttaki `user_id` fotoğrafı kaldırılan hesaptır."""
        result, removed = self._remove_avatar(user_id)
        if not removed:
            raise PortfolioError("Bu kullanıcının yüklenmiş profil fotoğrafı bulunmuyor.", 404)
        self.log_event("AVATAR_YONETICI_KALDIRDI", ip=ip, user_id=user_id, username=result["username"])
        return result

    def _remove_avatar(self, user_id: int) -> tuple[dict[str, Any], bool]:
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            removed = bool(user.avatar_image)
            user.avatar_image = None
            return self._user_dict(user, include_image=True), removed

    def get_avatar_image(self, user_id: int) -> str | None:
        with self.SessionLocal() as session:
            image = session.execute(select(User.avatar_image).where(User.id == user_id)).one_or_none()
            if image is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            return image[0]

    def list_users(self, viewer_id: int | None = None) -> list[dict[str, Any]]:
        """Bakiye ve şifre durumu yalnızca isteği yapan kullanıcının (`viewer_id`) kendi kaydında yer alır; diğer
        kayıtlar izin listesiyle (`PUBLIC_USER_FIELDS`) kurulur."""
        with self.SessionLocal() as session:
            rows = [self._user_dict(u) for u in session.scalars(select(User).order_by(User.id))]
        return [row if row["id"] == viewer_id else {key: row[key] for key in PUBLIC_USER_FIELDS} for row in rows]

    # ---------------------------------------------------------------- döviz takası
    def fx_swap(self, user_id: int, from_currency: str, amount: Any, ip: str | None = None) -> dict[str, Any]:
        from_currency = (from_currency or "").upper()
        if from_currency not in CURRENCIES:
            raise PortfolioError("Kaynak para birimi TRY veya USD olmalıdır.")
        amount = _money(amount)
        if amount <= 0:
            raise PortfolioError("Takas tutarı sıfırdan büyük olmalıdır.")
        rate = self._order_rate()
        to_currency = "USD" if from_currency == "TRY" else "TRY"
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            self._fx_swap_locked(session, user, from_currency, amount, rate)
            received = _d(session.info.pop("last_fx_received"))
            result = {
                "message": f"{_fmt(amount)} {from_currency} karşılığında {_fmt(received)} {to_currency} hesabınıza aktarıldı.",
                "from_currency": from_currency,
                "to_currency": to_currency,
                "sent": float(amount),
                "received": float(received),
                "rate": float(rate),
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }
        self._audit_value(user_id, "Döviz takası", amount, from_currency, rate, ip)
        return result

    def _fx_swap_locked(self, session: Session, user: User, from_currency: str, amount: Decimal, rate: Decimal) -> Decimal:
        spread = settings.fx_spread
        if from_currency == "TRY":
            if user.try_balance < amount:
                raise PortfolioError(f"Yetersiz TRY bakiyesi. Kullanılabilir: {_fmt(user.try_balance)} TRY.")
            received = _money(amount / (rate * (1 + spread)))
            user.try_balance = _money(user.try_balance - amount)
            user.usd_balance = _money(user.usd_balance + received)
        else:
            if user.usd_balance < amount:
                raise PortfolioError(f"Yetersiz USD bakiyesi. Kullanılabilir: {_fmt(user.usd_balance)} USD.")
            received = _money(amount * rate * (1 - spread))
            user.usd_balance = _money(user.usd_balance - amount)
            user.try_balance = _money(user.try_balance + received)
        session.add(Transaction(user_id=user.id, kind="DOVIZ_TAKASI", currency=from_currency, amount=amount,
                                fx_rate=rate, note=f"{_fmt(received)} {'USD' if from_currency == 'TRY' else 'TRY'} alındı"))
        session.info["last_fx_received"] = received
        return received

    # ---------------------------------------------------------------- alım / satım
    def buy(self, user_id: int, symbol: str, quantity: Any = None, amount: Any = None, ip: str | None = None,
            risk_check: OrderRiskCheck | None = None) -> dict[str, Any]:
        """`risk_check` kullanıcı satırı kilitliyken, para hareketinden hemen önce çağrılır."""
        info = self._order_price(symbol)
        price, currency, as_of = info.price, info.currency, info.as_of or _now()
        qty = resolve_buy_quantity(symbol, price, quantity, amount)
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            if risk_check is not None:
                risk_check(session, user, qty * price, currency)
            holding = self._buy_locked(session, user, symbol, qty, price, currency, price_as_of=as_of)
            cost = _money(qty * price)
            result = {
                "message": f"{symbol} için {_fmt_qty(qty)} lot alım işlemi gerçekleşti. Toplam tutar: {_fmt(cost)} {currency}.",
                "symbol": symbol, "quantity": float(qty), "price": float(price), "total": float(cost), "currency": currency,
                "price_as_of": as_of.isoformat(),
                "holding": {"quantity": float(holding.quantity), "avg_cost": float(holding.avg_cost)},
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }
        self._audit_value(user_id, f"{symbol} alımı", cost, currency, None, ip)
        return result

    def _buy_locked(self, session: Session, user: User, symbol: str, qty: Decimal, price: Decimal, currency: str,
                    note: str | None = None, price_as_of: datetime | None = None) -> Holding:
        cost = _money(qty * price)
        attr = self._balance_attr(currency)
        balance = getattr(user, attr)
        if balance < cost:
            raise PortfolioError(f"Yetersiz {currency} bakiyesi. Gerekli: {_fmt(cost)} {currency}, kullanılabilir: {_fmt(balance)} {currency}.")
        setattr(user, attr, _money(balance - cost))
        holding = session.execute(
            select(Holding).where(Holding.user_id == user.id, Holding.symbol == symbol).with_for_update()
        ).scalar_one_or_none()
        if holding is None:
            holding = Holding(user_id=user.id, symbol=symbol, currency=currency, quantity=qty, avg_cost=price)
            session.add(holding)
        else:
            new_qty = holding.quantity + qty
            holding.avg_cost = ((holding.quantity * holding.avg_cost + qty * price) / new_qty).quantize(PRICE)
            holding.quantity = _qty(new_qty)
        session.add(Transaction(user_id=user.id, kind="ALIS", symbol=symbol, currency=currency, quantity=qty,
                                price=price, amount=cost, note=note, price_as_of=price_as_of))
        session.flush()
        return holding

    def sell(self, user_id: int, symbol: str, quantity: Any = None, sell_all: bool = False, ip: str | None = None,
             risk_check: OrderRiskCheck | None = None) -> dict[str, Any]:
        """`risk_check` kullanıcı satırı kilitliyken, para hareketinden hemen önce çağrılır."""
        info = self._order_price(symbol)
        price, currency, as_of = info.price, info.currency, info.as_of or _now()
        with self._write_tx() as session:
            user = self._locked_user(session, user_id)
            holding = session.execute(
                select(Holding).where(Holding.user_id == user.id, Holding.symbol == symbol).with_for_update()
            ).scalar_one_or_none()
            if holding is None:
                raise PortfolioError(f"Portföyünüzde {symbol} bulunmuyor.")
            qty = holding.quantity if sell_all else (_qty(quantity) if quantity is not None else None)
            if qty is None:
                raise PortfolioError("Satılacak lot miktarı girilmelidir.")
            if not sell_all:
                check_sell_lots(symbol, quantity, holding.quantity)
            if qty < MIN_QTY:
                raise PortfolioError("İşlem miktarı en az 0,000001 lot olmalıdır.")
            if qty > holding.quantity:
                raise PortfolioError(f"Yetersiz lot. Portföyünüzde {_fmt_qty(holding.quantity)} lot {symbol} bulunuyor.")
            if risk_check is not None:
                risk_check(session, user, qty * price, currency)
            proceeds = _money(qty * price)
            pnl = _money((price - holding.avg_cost) * qty)
            attr = self._balance_attr(currency)
            setattr(user, attr, _money(getattr(user, attr) + proceeds))
            holding.quantity = _qty(holding.quantity - qty)
            remaining = holding.quantity
            if remaining < MIN_QTY:
                session.delete(holding)
            session.add(Transaction(user_id=user.id, kind="SATIS", symbol=symbol, currency=currency, quantity=qty,
                                    price=price, amount=proceeds, realized_pnl=pnl, price_as_of=as_of))
            outcome = "kâr" if pnl >= 0 else "zarar"
            result = {
                "message": f"{symbol} için {_fmt_qty(qty)} lot satış işlemi gerçekleşti. Gerçekleşen {outcome}: {_fmt(abs(pnl))} {currency}.",
                "symbol": symbol, "quantity": float(qty), "price": float(price), "total": float(proceeds),
                "currency": currency, "realized_pnl": float(pnl), "remaining_quantity": float(max(remaining, Decimal(0))),
                "price_as_of": as_of.isoformat(),
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }
        self._audit_value(user_id, f"{symbol} satışı", proceeds, currency, None, ip)
        return result

    # ---------------------------------------------------------------- değerleme
    def _display_price(self, symbol: str) -> PriceInfo | None:
        """Gösterim fiyatı; alınamazsa None (çağıran maliyetle değerler ve `price_stale` işaretler)."""
        try:
            return self._price_info(symbol, self.price_provider)
        except Exception:
            return None

    def _valuate(self, user: User, holdings: list[Holding], rate: Decimal, prices: dict[str, PriceInfo | None],
                 eur_rate: Decimal | None = None,
                 lookup: Callable[[str], PriceInfo | None] | None = None) -> dict[str, Any]:
        """`prices`: paylaşılabilir fiyat önbelleği. Fiyatı alınamayan sembol None olarak tutulur; böyle bir sembol
        her kullanıcıda KENDİ maliyetiyle değerlenir (önbelleğe maliyet yazılmaz) ve `price_stale` işaretlenir."""
        lookup = lookup or self._display_price
        rows, holdings_try = [], Decimal(0)
        for h in holdings:
            if h.symbol not in prices:
                prices[h.symbol] = lookup(h.symbol)
            info = prices[h.symbol]
            price = info.price if info is not None else h.avg_cost
            stale = info is None or info.stale
            value = h.quantity * price
            cost = h.quantity * h.avg_cost
            value_try = value * (rate if h.currency == "USD" else 1)
            holdings_try += value_try
            rows.append({
                "symbol": h.symbol, "currency": h.currency, "quantity": float(h.quantity),
                "avg_cost": float(h.avg_cost), "price": float(price), "market_value": float(_money(value)),
                "market_value_try": float(_money(value_try)), "unrealized_pnl": float(_money(value - cost)),
                "unrealized_pnl_pct": float(((price / h.avg_cost - 1) * 100).quantize(MONEY)) if h.avg_cost else 0.0,
                "price_stale": stale,
                "price_as_of": info.as_of_iso if info is not None else None,
            })
        cash_try = user.try_balance + user.usd_balance * rate
        equity_try = cash_try + holdings_try
        initial_try = settings.initial_try_balance + settings.initial_usd_balance * rate
        for row in rows:
            row["weight_pct"] = float((_d(row["market_value_try"]) / equity_try * 100).quantize(MONEY)) if equity_try else 0.0
        return {
            "user": self._user_dict(user),
            "fx_rate": float(rate),
            "eur_rate": float(eur_rate) if eur_rate is not None else None,
            "holdings": rows,
            "stale_symbols": sorted({row["symbol"] for row in rows if row["price_stale"]}),
            "totals": {
                "cash_try": float(_money(cash_try)),
                "holdings_try": float(_money(holdings_try)),
                "equity_try": float(_money(equity_try)),
                "equity_usd": float(_money(equity_try / rate)),
                "equity_eur": float(_money(equity_try / eur_rate)) if eur_rate is not None else None,
                "initial_equity_try": float(_money(initial_try)),
                "return_pct": float(((equity_try / initial_try - 1) * 100).quantize(Decimal("0.0001"))) + 0.0 if initial_try else 0.0,
            },
        }

    def get_portfolio(self, user_id: int) -> dict[str, Any]:
        """Soğuk önbellekte USD/TRY, EUR/TRY ve varlık fiyatları sıralı değil paralel çekilir."""
        with self.SessionLocal() as session:
            symbols = list(session.scalars(select(Holding.symbol).where(Holding.user_id == user_id)))
        eur_future = _fetch_pool.submit(self._eur_rate)
        price_futures = {sym: _fetch_pool.submit(self._display_price, sym) for sym in symbols}
        rate = self._rate()
        eur_rate = eur_future.result()
        prices = {sym: future.result() for sym, future in price_futures.items()}
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            if user is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            return self._valuate(user, list(user.holdings), rate, prices, eur_rate)

    def get_public_portfolio(self, user_id: int) -> dict[str, Any]:
        """Sahibi dışındakilere açık görünüm: yalnızca ağırlık ve yüzdeler. İzin listesiyle kurulur; portföye
        sonradan eklenen bir alan kendiliğinden dışarı açılmaz."""
        full = self.get_portfolio(user_id)
        return {
            "holdings": [{key: row[key] for key in PUBLIC_HOLDING_FIELDS} for row in full["holdings"]],
            "totals": {"return_pct": full["totals"]["return_pct"]},
        }

    def leaderboard(self, limit: int = 20) -> list[dict[str, Any]]:
        """Sonuç LEADERBOARD_CACHE_TTL saniye (aynı `limit` için) bellekte tutulur; para hareketi önbelleği siler."""
        ttl = settings.leaderboard_cache_ttl
        now = time.monotonic()
        with self._board_lock:
            generation = self._board_generation
            cached = self._board_cache.get(limit)
        if ttl > 0 and cached is not None and now - cached[0] < ttl and cached[1] == generation:
            return _copy_rows(cached[2])
        rows = self._compute_leaderboard(limit)
        with self._board_lock:
            if ttl > 0 and self._board_generation == generation:  # hesap sürerken yazma olduysa önbelleğe alınmaz
                self._board_cache[limit] = (now, generation, rows)
        return _copy_rows(rows)

    def _compute_leaderboard(self, limit: int) -> list[dict[str, Any]]:
        rate = self._rate()
        prices: dict[str, PriceInfo | None] = {}
        with self.SessionLocal() as session:
            users = list(session.scalars(select(User)))
            rows = []
            for u in users:
                v = self._valuate(u, list(u.holdings), rate, prices)
                rows.append({
                    "user_id": u.id, "username": u.username, "display_name": u.display_name,
                    "equity_try": v["totals"]["equity_try"], "return_pct": v["totals"]["return_pct"],
                    "holding_count": len(v["holdings"]),
                    "has_avatar_image": bool(u.avatar_image),
                    "price_stale": bool(v["stale_symbols"]),
                    "stale_symbols": v["stale_symbols"],
                })
        rows.sort(key=lambda r: (-r["return_pct"], r["user_id"]))
        for i, r in enumerate(rows[:limit], start=1):
            r["rank"] = i
            r["title"] = {1: "Lig Lideri", 2: "İkinci", 3: "Üçüncü"}.get(i, f"{i}. Sıra")
            if i == 1 and r["return_pct"] <= 0:  # getirisi pozitif olmayan birinci lider sayılmaz
                r["title"] = "1. Sıra"
        return rows[:limit]

    # ---------------------------------------------------------------- portföy kopyalama
    def copy_portfolio(self, follower_id: int, leader_id: int | None = None, ip: str | None = None,
                       risk_check: BulkRiskCheck | None = None) -> dict[str, Any]:
        """Liderin varlık ağırlıklarını takipçinin nakit gücüyle orantılı olarak kopyalar (tek işlem, atomik).
        Fiyatlar ve kur yazma kilidinden ÖNCE ve yalnızca taze canlı kaynaktan alınır; biri alınamazsa hiçbir bacak
        gerçekleşmez (503)."""
        if leader_id is None:
            board = self.leaderboard(limit=2)
            candidates = [r for r in board if r["user_id"] != follower_id and r["return_pct"] > 0]
            if not candidates:
                raise PortfolioError("Kopyalanabilecek, getirisi pozitif bir lider yatırımcı bulunamadı.", 404)
            leader_id = candidates[0]["user_id"]
        if follower_id == leader_id:
            raise PortfolioError("Kendi portföyünüzü kopyalayamazsınız.")

        with self.SessionLocal() as session:
            leader_symbols = list(session.scalars(select(Holding.symbol).where(Holding.user_id == leader_id)))
        rate = self._order_rate()
        prices: dict[str, PriceInfo | None] = {sym: self._order_price(sym) for sym in leader_symbols}
        with self._write_tx() as session:
            # Kilit sırası sabit (küçük id önce) — kilitlenme (deadlock) önlenir
            for uid in sorted((follower_id, leader_id)):
                self._locked_user(session, uid)
            leader = session.get(User, leader_id)
            follower = session.get(User, follower_id)
            if risk_check is not None:
                risk_check(session, follower)
            # Bu arada lidere yeni sembol eklendiyse o da yalnızca emir fiyatıyla değerlenir
            leader_val = self._valuate(leader, list(leader.holdings), rate, prices, lookup=self._order_price)
            if not leader_val["holdings"]:
                raise PortfolioError("Lider yatırımcının portföyünde kopyalanacak varlık bulunmuyor.")

            capital_try = follower.try_balance + follower.usd_balance * rate
            if capital_try <= 0:
                raise PortfolioError("Portföy kopyalamak için kullanılabilir nakit bakiyeniz bulunmuyor.")

            executed = []
            for row in leader_val["holdings"]:
                weight = _d(row["weight_pct"]) / 100
                symbol, currency = row["symbol"], row["currency"]
                info = prices[symbol]
                price, as_of = info.price, info.as_of or _now()
                target_try = capital_try * weight
                target_local = target_try / rate if currency == "USD" else target_try
                qty = _floor_lots(symbol, target_local / price)
                if qty < MIN_QTY:
                    continue
                cost = _money(qty * price)
                attr = self._balance_attr(currency)
                shortfall = cost - getattr(follower, attr)
                if shortfall > 0:  # eksik kısım diğer cüzdandan otomatik FX swap ile karşılanır
                    other = "USD" if currency == "TRY" else "TRY"
                    spread = settings.fx_spread
                    need = shortfall * rate * (1 + spread) if other == "TRY" else shortfall / (rate * (1 - spread))
                    need = min(_money(need) + MONEY * 2, getattr(follower, self._balance_attr(other)))
                    if need > 0:
                        self._fx_swap_locked(session, follower, other, need, rate)
                        session.info.pop("last_fx_received", None)
                if getattr(follower, attr) < cost:
                    qty = _floor_lots(symbol, getattr(follower, attr) / price)
                    if qty < MIN_QTY:
                        continue
                self._buy_locked(session, follower, symbol, qty, price, currency, note=f"Kopyalama: {leader.username}",
                                 price_as_of=as_of)
                executed.append({"symbol": symbol, "quantity": float(qty), "price": float(price), "currency": currency,
                                 "weight_pct": row["weight_pct"], "price_as_of": as_of.isoformat()})

            if not executed:
                raise PortfolioError("Bakiyeniz kopyalama için yeterli değil; hiçbir işlem gerçekleştirilemedi.")
            result = {
                "message": f"{leader.display_name} adlı yatırımcının portföyü başarıyla kopyalandı ({len(executed)} varlık).",
                "leader": {"user_id": leader.id, "username": leader.username, "display_name": leader.display_name},
                "executed": executed,
                "price_as_of": min(e["price_as_of"] for e in executed),
                "balances": {"TRY": float(follower.try_balance), "USD": float(follower.usd_balance)},
            }
        total_try = sum(_d(e["quantity"]) * _d(e["price"]) * (rate if e["currency"] == "USD" else 1) for e in executed)
        self._audit_value(follower_id, "Portföy kopyalama", total_try, "TRY", rate, ip)
        return result

    # ---------------------------------------------------------------- son iyi fiyat (yalnızca gösterim yedeği)
    def save_last_price(self, symbol: str, price: float, currency: str, fetched_at: datetime) -> None:
        """Sembolün son iyi fiyatını yazar; kayıttaki daha yeni bir fiyatın üzerine yazmaz. Hata isteği bozmaz."""
        fetched_at = _parse_time(fetched_at)
        try:
            with self._write_tx(invalidate=False) as session:
                row = session.get(LastPrice, symbol)
                if row is None:
                    session.add(LastPrice(symbol=symbol, price=_d(price).quantize(PRICE), currency=currency[:8],
                                          fetched_at=fetched_at))
                elif _parse_time(row.fetched_at) <= fetched_at:
                    row.price, row.currency, row.fetched_at = _d(price).quantize(PRICE), currency[:8], fetched_at
        except Exception as exc:  # eşzamanlı ilk yazma (IntegrityError) veya altyapı hatası
            logger.info("Son fiyat yazılamadı %s: %s", symbol, exc)

    def ping(self) -> None:
        """Sağlık kontrolü: veritabanına basit bir sorgu gönderir (hata yukarı iletilir)."""
        with self.SessionLocal() as session:
            session.execute(text("SELECT 1"))

    def load_last_price(self, symbol: str) -> dict[str, Any] | None:
        with self.SessionLocal() as session:
            row = session.get(LastPrice, symbol)
            if row is None:
                return None
            return {"symbol": row.symbol, "price": float(row.price), "currency": row.currency,
                    "fetched_at": _parse_time(row.fetched_at)}

    # ---------------------------------------------------------------- güvenlik denetim kaydı
    def log_event(self, event: str, ip: str | None = None, user_id: int | None = None, username: str | None = None,
                  detail: str | None = None) -> None:
        """Denetim kaydı yazar; kayıt hatası asıl isteği asla bozmaz."""
        ip_hash = hash_ip(ip)
        logger.warning("GÜVENLİK %s ip=%s kullanıcı=%s %s", event, ip_hash, username or user_id or "-", detail or "")
        try:
            with self._write_tx(invalidate=False) as session:
                session.add(SecurityLog(event=event, ip_hash=ip_hash, user_id=user_id,
                                        username=(username or None) and username[:50], detail=(detail or None) and detail[:255]))
        except Exception as exc:  # pragma: no cover - altyapı hatası
            logger.error("Güvenlik kaydı yazılamadı: %s", exc)

    def _audit_value(self, user_id: int, what: str, amount: Decimal, currency: str, rate: Decimal | None, ip: str | None) -> None:
        try:
            value_try = _d(amount) if currency == "TRY" else _d(amount) * (rate or self._rate())
        except PortfolioError:
            return
        if value_try >= settings.audit_high_value_try:
            self.log_event("YUKSEK_TUTARLI_ISLEM", ip=ip, user_id=user_id,
                           detail=f"{what}: {_fmt(_d(amount))} {currency} (≈ {_fmt(value_try)} TRY)")

    def security_logs(self, limit: int = 100, event: str | None = None) -> list[dict[str, Any]]:
        with self.SessionLocal() as session:
            query = select(SecurityLog).order_by(SecurityLog.created_at.desc(), SecurityLog.id.desc()).limit(limit)
            if event:
                query = query.where(SecurityLog.event == event)
            return [{
                "id": r.id, "event": r.event, "event_label": SECURITY_EVENTS.get(r.event, r.event), "ip_hash": r.ip_hash,
                "user_id": r.user_id, "username": r.username, "detail": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            } for r in session.scalars(query)]

    # ---------------------------------------------------------------- işlem geçmişi
    def transactions(self, user_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with self.SessionLocal() as session:
            if session.get(User, user_id) is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            rows = session.scalars(
                select(Transaction).where(Transaction.user_id == user_id)
                .order_by(Transaction.created_at.desc(), Transaction.id.desc()).limit(limit)
            )
            return [{
                "id": t.id, "kind": t.kind, "kind_label": KIND_LABELS.get(t.kind, t.kind), "symbol": t.symbol,
                "currency": t.currency, "quantity": float(t.quantity) if t.quantity is not None else None,
                "price": float(t.price) if t.price is not None else None, "amount": float(t.amount),
                "fx_rate": float(t.fx_rate) if t.fx_rate is not None else None,
                "realized_pnl": float(t.realized_pnl) if t.realized_pnl is not None else None,
                "note": t.note, "created_at": t.created_at.isoformat() if t.created_at else None,
                "price_as_of": _iso_or_none(t.price_as_of),
            } for t in rows]

    # ---------------------------------------------------------------- emir altyapısı (broker / risk motoru)
    def quote(self, symbol: str) -> tuple[Decimal, str]:
        """Emir öncesi fiyat ve para birimi (yalnızca TRY/USD varlıklar; yalnızca taze canlı fiyat)."""
        info = self._order_price(symbol)
        return info.price, info.currency

    def quote_info(self, symbol: str) -> PriceInfo:
        """Emir öncesi fiyat, para birimi ve fiyatın alındığı an (yalnızca taze canlı fiyat)."""
        return self._order_price(symbol)

    def usdtry(self) -> Decimal:
        return self._rate()

    def holding_quantity(self, user_id: int, symbol: str) -> Decimal:
        with self.SessionLocal() as session:
            holding = session.execute(
                select(Holding).where(Holding.user_id == user_id, Holding.symbol == symbol)
            ).scalar_one_or_none()
            return holding.quantity if holding else Decimal(0)

    def _user_or_error(self, session: Session, user_id: int) -> User:
        user = session.get(User, user_id)
        if user is None:
            raise PortfolioError("Kullanıcı bulunamadı.", 404)
        return user

    def automation_level(self, user_id: int) -> str:
        with self.SessionLocal() as session:
            return self._user_or_error(session, user_id).automation_level or DEFAULT_AUTOMATION_LEVEL

    def set_automation_level(self, user_id: int, level: str) -> str:
        if level not in AUTOMATION_LEVELS:
            raise PortfolioError(f"Geçersiz otomasyon seviyesi. İzin verilen değerler: {', '.join(AUTOMATION_LEVELS)}.", 422)
        with self._write_tx() as session:
            self._locked_user(session, user_id).automation_level = level
        return level

    def user_kill_switch(self, user_id: int) -> bool:
        with self.SessionLocal() as session:
            return bool(self._user_or_error(session, user_id).kill_switch)

    def set_user_kill_switch(self, user_id: int, active: bool) -> bool:
        with self._write_tx() as session:
            self._locked_user(session, user_id).kill_switch = bool(active)
        return bool(active)

    def global_kill_switch(self) -> bool:
        with self.SessionLocal() as session:
            return self._global_kill_switch(session)

    @staticmethod
    def _global_kill_switch(session: Session) -> bool:
        flag = session.get(SystemFlag, GLOBAL_KILL_SWITCH)
        return flag is not None and flag.value == "1"

    def set_global_kill_switch(self, active: bool) -> bool:
        with self._write_tx() as session:
            flag = session.get(SystemFlag, GLOBAL_KILL_SWITCH)
            if flag is None:
                session.add(SystemFlag(key=GLOBAL_KILL_SWITCH, value="1" if active else "0"))
            else:
                flag.value = "1" if active else "0"
        return bool(active)

    def realized_pnl_since(self, user_id: int, since: datetime | None = None) -> Decimal:
        """Verilen andan (varsayılan: bugün 00:00 Türkiye saati) bu yana gerçekleşen kâr/zararın TL karşılığı (USD güncel kurla)."""
        with self.SessionLocal() as session:
            pnl = self._realized_pnl(session, user_id, since)
        return _money(pnl.get("TRY", Decimal(0)) + (pnl["USD"] * self._rate() if pnl.get("USD") else 0))

    @staticmethod
    def _realized_pnl(session: Session, user_id: int, since: datetime | None = None) -> dict[str, Decimal]:
        """Para birimi başına gerçekleşen kâr/zarar."""
        rows = session.execute(
            select(Transaction.currency, func.coalesce(func.sum(Transaction.realized_pnl), 0))
            .where(Transaction.user_id == user_id, Transaction.kind == "SATIS",
                   Transaction.created_at >= (since or start_of_trading_day()))
            .group_by(Transaction.currency)
        ).all()
        return {currency: _d(pnl) for currency, pnl in rows}

    def risk_quotes(self, user_id: int, symbol: str) -> RiskQuotes:
        """Portföydeki varlıkların ve emir sembolünün gösterim fiyatları ile kur; kilit dışında çağrılır."""
        with self.SessionLocal() as session:
            symbols = set(session.scalars(select(Holding.symbol).where(Holding.user_id == user_id))) | {symbol}
        futures = {sym: _fetch_pool.submit(self._display_price, sym) for sym in symbols}
        rate = self._rate()
        return RiskQuotes(rate, {sym: future.result() for sym, future in futures.items()})

    def risk_state(self, user_id: int, symbol: str | None, quotes: RiskQuotes, session: Session | None = None) -> dict[str, Any]:
        """Risk motorunun girdileri. `session` yazma kilidini tutan oturumsa değerler kesindir. Fiyatlar çekildikten
        sonra eklenen bir sembol ağa çıkmadan maliyetiyle değerlenir. `symbol` None ise yalnızca kapı girdileri dolar."""
        if session is None:
            with self.SessionLocal() as own:
                return self.risk_state(user_id, symbol, quotes, own)
        user = self._user_or_error(session, user_id)
        pnl = self._realized_pnl(session, user_id)
        equity = position = Decimal(0)
        if symbol is not None:
            holdings = list(session.scalars(select(Holding).where(Holding.user_id == user_id)))
            value = self._valuate(user, holdings, quotes.rate, dict(quotes.prices), lookup=lambda _: None)
            equity = _d(value["totals"]["equity_try"])
            position = sum((_d(h["market_value_try"]) for h in value["holdings"] if h["symbol"] == symbol), Decimal(0))
        return {
            "equity_try": equity, "position_value_try": position,
            "daily_realized_pnl_try": _money(pnl.get("TRY", Decimal(0)) + pnl.get("USD", Decimal(0)) * quotes.rate),
            "user_kill_switch": bool(user.kill_switch),
            "global_kill_switch": self._global_kill_switch(session),
        }

    def record_order(self, **fields: Any) -> int:
        """Denetim kaydı açar; `ip` verilirse yalnızca özeti saklanır."""
        ip = fields.pop("ip", None)
        with self._write_tx(invalidate=False) as session:
            row = OrderAudit(ip_hash=hash_ip(ip) if ip else None, **fields)
            session.add(row)
            session.flush()
            return row.id

    def update_order(self, order_id: int, **fields: Any) -> None:
        with self._write_tx(invalidate=False) as session:
            row = session.get(OrderAudit, order_id)
            if row is None:
                raise PortfolioError("Emir kaydı bulunamadı.", 404)
            for key, value in fields.items():
                setattr(row, key, value)

    @staticmethod
    def _order_dict(o: OrderAudit) -> dict[str, Any]:
        num = lambda v: float(v) if v is not None else None  # noqa: E731
        return {
            "id": o.id, "user_id": o.user_id, "source": o.source, "automation_level": o.automation_level,
            "broker": o.broker, "symbol": o.symbol, "side": o.side, "quantity": num(o.quantity), "amount": num(o.amount),
            "sell_all": bool(o.sell_all), "price": num(o.price), "currency": o.currency, "value_try": num(o.value_try),
            "reason": o.reason, "risk_approved": o.risk_approved, "risk_summary": o.risk_summary,
            "status": o.status, "status_label": ORDER_STATUSES.get(o.status, o.status), "result_message": o.result_message,
            "filled_quantity": num(o.filled_quantity),
            "price_as_of": _iso_or_none(o.price_as_of),
            "created_at": o.created_at.isoformat() if o.created_at else None,
            "updated_at": o.updated_at.isoformat() if o.updated_at else None,
        }

    def get_order(self, user_id: int, order_id: int) -> dict[str, Any]:
        """Emir kaydı yalnızca sahibine döner; başkasının emri 'bulunamadı' olarak görünür."""
        with self.SessionLocal() as session:
            row = session.get(OrderAudit, order_id)
            if row is None or row.user_id != user_id:
                raise PortfolioError("Emir kaydı bulunamadı.", 404)
            return self._order_dict(row)

    def list_orders(self, user_id: int, limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
        with self.SessionLocal() as session:
            query = (select(OrderAudit).where(OrderAudit.user_id == user_id)
                     .order_by(OrderAudit.created_at.desc(), OrderAudit.id.desc()).limit(limit))
            if status:
                query = query.where(OrderAudit.status == status)
            return [self._order_dict(o) for o in session.scalars(query)]
