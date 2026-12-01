"""Çok kullanıcılı sanal portföy servisi (SQLite / PostgreSQL uyumlu, SQLAlchemy 2.0)."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Callable

from sqlalchemy import (
    DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, create_engine, event, inspect, select, text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import normalize_database_url, settings
from backend.core.security import hash_pin, is_valid_pin, verify_pin

MONEY = Decimal("0.01")
QTY = Decimal("0.000001")
PRICE = Decimal("0.000001")
MIN_QTY = Decimal("0.000001")
CURRENCIES = ("TRY", "USD")

PriceProvider = Callable[[str], tuple[float, str]]  # sembol -> (fiyat, para birimi)
FxProvider = Callable[[], float]                   # USD/TRY kuru


class PortfolioError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _d(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _money(value: Decimal) -> Decimal:
    return _d(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def _qty(value: Decimal) -> Decimal:
    return _d(value).quantize(QTY, rounding=ROUND_DOWN)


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
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    try_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    usd_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    holdings: Mapped[list["Holding"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Holding(Base):
    __tablename__ = "holdings"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_holding_user_symbol"),)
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


KIND_LABELS = {"ALIS": "Alış", "SATIS": "Satış", "DOVIZ_TAKASI": "Döviz Takası"}


PIN_RULE = "PIN 4–6 haneli olmalı ve yalnızca rakamlardan oluşmalıdır."
PIN_REQUIRED = "Hesap oluşturmak için 4–6 haneli bir PIN belirlemelisiniz."

# Sonradan eklenen sütunlar: eski veritabanlarına başlangıçta otomatik eklenir (geriye dönük uyumluluk)
_ADDED_COLUMNS = {"users": {"pin_hash": "VARCHAR(255)"}}


def engine_options(url: str) -> dict[str, Any]:
    """Veritabanı türüne göre SQLAlchemy motor ayarları (PostgreSQL için bağlantı havuzu)."""
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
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


# --------------------------------------------------------------------------- servis
class PortfolioService:
    def __init__(self, database_url: str | None, price_provider: PriceProvider, fx_provider: FxProvider):
        url = normalize_database_url(database_url or settings.database_url)
        self.engine = create_engine(url, **engine_options(url))
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _):  # pragma: no cover - sürücü kancası
                dbapi_conn.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self._migrate()
        self.SessionLocal = sessionmaker(self.engine, expire_on_commit=False)
        self.price_provider = price_provider
        self.fx_provider = fx_provider
        self._failed_logins: dict[str, list[float]] = {}
        self._login_lock = threading.Lock()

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

    def _price(self, symbol: str) -> tuple[Decimal, str]:
        price, currency = self.price_provider(symbol)
        currency = currency.upper()
        if currency not in CURRENCIES:
            raise PortfolioError(f"'{symbol}' {currency} cinsinden işlem görüyor; yalnızca TRY veya USD cinsinden varlıklar alınıp satılabilir.")
        price = _d(price).quantize(PRICE)
        if price <= 0:
            raise PortfolioError(f"'{symbol}' için geçerli bir fiyat alınamadı.", 503)
        return price, currency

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
    def _user_dict(user: User) -> dict[str, Any]:
        return {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            "has_pin": bool(user.pin_hash),
            "created_at": user.created_at.isoformat() if user.created_at else None,
        }

    # ---------------------------------------------------------------- kullanıcılar
    def create_user(self, username: str, display_name: str | None = None, pin: str | None = None) -> dict[str, Any]:
        """Yeni hesap açar; güvenlik gereği PIN zorunludur (PBKDF2-SHA256 özeti saklanır)."""
        username = (username or "").strip().lower()
        if not (3 <= len(username) <= 50) or not all(c.isalnum() or c in "._-" for c in username):
            raise PortfolioError("Kullanıcı adı 3-50 karakter olmalı ve yalnızca harf, rakam, nokta, tire veya alt çizgi içermelidir.")
        if not pin:
            raise PortfolioError(PIN_REQUIRED, 422)
        if not is_valid_pin(pin):
            raise PortfolioError(PIN_RULE, 422)
        with self.SessionLocal.begin() as session:
            user = User(
                username=username,
                display_name=(display_name or username).strip()[:100],
                try_balance=_money(settings.initial_try_balance),
                usd_balance=_money(settings.initial_usd_balance),
                pin_hash=hash_pin(pin),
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

    # ---------------------------------------------------------------- kimlik doğrulama (isteğe bağlı PIN)
    def _check_lock(self, username: str) -> None:
        window = settings.pin_lock_minutes * 60
        with self._login_lock:
            attempts = [t for t in self._failed_logins.get(username, []) if time.time() - t < window]
            self._failed_logins[username] = attempts
            if len(attempts) >= settings.pin_max_attempts:
                remaining = max(1, int((window - (time.time() - attempts[0])) // 60) + 1)
                raise PortfolioError(f"Çok sayıda hatalı PIN denemesi yapıldı. Lütfen {remaining} dakika sonra tekrar deneyin.", 429)

    def _record_failure(self, username: str) -> None:
        with self._login_lock:
            self._failed_logins.setdefault(username, []).append(time.time())

    def authenticate(self, username: str, pin: str | None = None) -> dict[str, Any]:
        """PIN tanımlı hesaplarda PIN doğrular; PIN tanımsız (eski) hesaplar yalnızca kullanıcı adıyla giriş yapar."""
        username = (username or "").strip().lower()
        self._check_lock(username)
        with self.SessionLocal() as session:
            user = session.execute(select(User).where(User.username == username)).scalar_one_or_none()
            if user is None:
                raise PortfolioError("Bu kullanıcı adıyla kayıtlı bir hesap bulunamadı.", 404)
            if user.pin_hash:
                if not pin:
                    raise PortfolioError("Bu hesap PIN ile korunuyor. Lütfen PIN kodunuzu girin.", 401)
                if not verify_pin(pin, user.pin_hash):
                    self._record_failure(username)
                    raise PortfolioError("PIN hatalı. Lütfen tekrar deneyin.", 401)
            with self._login_lock:
                self._failed_logins.pop(username, None)
            return self._user_dict(user)

    def set_pin(self, user_id: int, pin: str, current_pin: str | None = None) -> dict[str, Any]:
        if not is_valid_pin(pin):
            raise PortfolioError(PIN_RULE, 422)
        with self.SessionLocal.begin() as session:
            user = self._locked_user(session, user_id)
            if user.pin_hash:
                self._check_lock(user.username)
                if not current_pin or not verify_pin(current_pin, user.pin_hash):
                    self._record_failure(user.username)
                    raise PortfolioError("Mevcut PIN hatalı.", 401)
            user.pin_hash = hash_pin(pin)
            return self._user_dict(user)

    def has_pin(self, user_id: int) -> bool:
        """Kullanıcı yoksa False döner; 'bulunamadı' hatası asıl işlem tarafından üretilir."""
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            return bool(user and user.pin_hash)

    def pin_status(self, user_id: int) -> bool | None:
        """None: kullanıcı yok, False: PIN'siz eski hesap, True: PIN korumalı hesap."""
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            return None if user is None else bool(user.pin_hash)

    def list_users(self) -> list[dict[str, Any]]:
        with self.SessionLocal() as session:
            return [self._user_dict(u) for u in session.scalars(select(User).order_by(User.id))]

    # ---------------------------------------------------------------- döviz takası
    def fx_swap(self, user_id: int, from_currency: str, amount: Any) -> dict[str, Any]:
        from_currency = (from_currency or "").upper()
        if from_currency not in CURRENCIES:
            raise PortfolioError("Kaynak para birimi TRY veya USD olmalıdır.")
        amount = _money(amount)
        if amount <= 0:
            raise PortfolioError("Takas tutarı sıfırdan büyük olmalıdır.")
        rate = self._rate()
        to_currency = "USD" if from_currency == "TRY" else "TRY"
        with self.SessionLocal.begin() as session:
            user = self._locked_user(session, user_id)
            self._fx_swap_locked(session, user, from_currency, amount, rate)
            received = _d(session.info.pop("last_fx_received"))
            return {
                "message": f"{_fmt(amount)} {from_currency} karşılığında {_fmt(received)} {to_currency} hesabınıza aktarıldı.",
                "from_currency": from_currency,
                "to_currency": to_currency,
                "sent": float(amount),
                "received": float(received),
                "rate": float(rate),
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }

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
    def buy(self, user_id: int, symbol: str, quantity: Any = None, amount: Any = None) -> dict[str, Any]:
        price, currency = self._price(symbol)
        qty = self._resolve_quantity(price, quantity, amount)
        with self.SessionLocal.begin() as session:
            user = self._locked_user(session, user_id)
            holding = self._buy_locked(session, user, symbol, qty, price, currency)
            cost = _money(qty * price)
            return {
                "message": f"{symbol} için {_fmt_qty(qty)} lot alım işlemi gerçekleşti. Toplam tutar: {_fmt(cost)} {currency}.",
                "symbol": symbol, "quantity": float(qty), "price": float(price), "total": float(cost), "currency": currency,
                "holding": {"quantity": float(holding.quantity), "avg_cost": float(holding.avg_cost)},
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }

    @staticmethod
    def _resolve_quantity(price: Decimal, quantity: Any, amount: Any) -> Decimal:
        if (quantity is None) == (amount is None):
            raise PortfolioError("Lot miktarı veya tutar alanlarından yalnızca biri girilmelidir.")
        qty = _qty(quantity) if quantity is not None else _qty(_d(amount) / price)
        if qty < MIN_QTY:
            raise PortfolioError("İşlem miktarı en az 0,000001 lot olmalıdır.")
        return qty

    def _buy_locked(self, session: Session, user: User, symbol: str, qty: Decimal, price: Decimal, currency: str,
                    note: str | None = None) -> Holding:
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
                                price=price, amount=cost, note=note))
        session.flush()
        return holding

    def sell(self, user_id: int, symbol: str, quantity: Any = None, sell_all: bool = False) -> dict[str, Any]:
        price, currency = self._price(symbol)
        with self.SessionLocal.begin() as session:
            user = self._locked_user(session, user_id)
            holding = session.execute(
                select(Holding).where(Holding.user_id == user.id, Holding.symbol == symbol).with_for_update()
            ).scalar_one_or_none()
            if holding is None:
                raise PortfolioError(f"Portföyünüzde {symbol} bulunmuyor.")
            qty = holding.quantity if sell_all else (_qty(quantity) if quantity is not None else None)
            if qty is None:
                raise PortfolioError("Satılacak lot miktarı girilmelidir.")
            if qty < MIN_QTY:
                raise PortfolioError("İşlem miktarı en az 0,000001 lot olmalıdır.")
            if qty > holding.quantity:
                raise PortfolioError(f"Yetersiz lot. Portföyünüzde {_fmt_qty(holding.quantity)} lot {symbol} bulunuyor.")
            proceeds = _money(qty * price)
            pnl = _money((price - holding.avg_cost) * qty)
            attr = self._balance_attr(currency)
            setattr(user, attr, _money(getattr(user, attr) + proceeds))
            holding.quantity = _qty(holding.quantity - qty)
            remaining = holding.quantity
            if remaining < MIN_QTY:
                session.delete(holding)
            session.add(Transaction(user_id=user.id, kind="SATIS", symbol=symbol, currency=currency, quantity=qty,
                                    price=price, amount=proceeds, realized_pnl=pnl))
            result = "kâr" if pnl >= 0 else "zarar"
            return {
                "message": f"{symbol} için {_fmt_qty(qty)} lot satış işlemi gerçekleşti. Gerçekleşen {result}: {_fmt(abs(pnl))} {currency}.",
                "symbol": symbol, "quantity": float(qty), "price": float(price), "total": float(proceeds),
                "currency": currency, "realized_pnl": float(pnl), "remaining_quantity": float(max(remaining, Decimal(0))),
                "balances": {"TRY": float(user.try_balance), "USD": float(user.usd_balance)},
            }

    # ---------------------------------------------------------------- değerleme
    def _valuate(self, user: User, holdings: list[Holding], rate: Decimal, price_cache: dict[str, Decimal]) -> dict[str, Any]:
        rows, holdings_try = [], Decimal(0)
        for h in holdings:
            if h.symbol not in price_cache:
                try:
                    price_cache[h.symbol] = self._price(h.symbol)[0]
                except Exception:
                    price_cache[h.symbol] = h.avg_cost  # fiyat alınamazsa maliyetle değerlenir
            price = price_cache[h.symbol]
            value = h.quantity * price
            cost = h.quantity * h.avg_cost
            value_try = value * (rate if h.currency == "USD" else 1)
            holdings_try += value_try
            rows.append({
                "symbol": h.symbol, "currency": h.currency, "quantity": float(h.quantity),
                "avg_cost": float(h.avg_cost), "price": float(price), "market_value": float(_money(value)),
                "market_value_try": float(_money(value_try)), "unrealized_pnl": float(_money(value - cost)),
                "unrealized_pnl_pct": float(((price / h.avg_cost - 1) * 100).quantize(MONEY)) if h.avg_cost else 0.0,
            })
        cash_try = user.try_balance + user.usd_balance * rate
        equity_try = cash_try + holdings_try
        initial_try = settings.initial_try_balance + settings.initial_usd_balance * rate
        for row in rows:
            row["weight_pct"] = float((_d(row["market_value_try"]) / equity_try * 100).quantize(MONEY)) if equity_try else 0.0
        return {
            "user": self._user_dict(user),
            "fx_rate": float(rate),
            "holdings": rows,
            "totals": {
                "cash_try": float(_money(cash_try)),
                "holdings_try": float(_money(holdings_try)),
                "equity_try": float(_money(equity_try)),
                "equity_usd": float(_money(equity_try / rate)),
                "initial_equity_try": float(_money(initial_try)),
                "return_pct": float(((equity_try / initial_try - 1) * 100).quantize(Decimal("0.0001"))) + 0.0 if initial_try else 0.0,
            },
        }

    def get_portfolio(self, user_id: int) -> dict[str, Any]:
        rate = self._rate()
        with self.SessionLocal() as session:
            user = session.get(User, user_id)
            if user is None:
                raise PortfolioError("Kullanıcı bulunamadı.", 404)
            return self._valuate(user, list(user.holdings), rate, {})

    def leaderboard(self, limit: int = 20) -> list[dict[str, Any]]:
        rate = self._rate()
        cache: dict[str, Decimal] = {}
        with self.SessionLocal() as session:
            users = list(session.scalars(select(User)))
            rows = []
            for u in users:
                v = self._valuate(u, list(u.holdings), rate, cache)
                rows.append({
                    "user_id": u.id, "username": u.username, "display_name": u.display_name,
                    "equity_try": v["totals"]["equity_try"], "return_pct": v["totals"]["return_pct"],
                    "holding_count": len(v["holdings"]),
                })
        rows.sort(key=lambda r: (-r["return_pct"], r["user_id"]))
        for i, r in enumerate(rows[:limit], start=1):
            r["rank"] = i
            r["title"] = {1: "Lig Lideri", 2: "İkinci", 3: "Üçüncü"}.get(i, f"{i}. Sıra")
        return rows[:limit]

    # ---------------------------------------------------------------- portföy kopyalama
    def copy_portfolio(self, follower_id: int, leader_id: int | None = None) -> dict[str, Any]:
        """Liderin varlık ağırlıklarını takipçinin nakit gücüyle orantılı olarak kopyalar (tek işlem, atomik)."""
        if leader_id is None:
            board = self.leaderboard(limit=2)
            candidates = [r for r in board if r["user_id"] != follower_id]
            if not candidates:
                raise PortfolioError("Kopyalanabilecek bir lider yatırımcı bulunamadı.", 404)
            leader_id = candidates[0]["user_id"]
        if follower_id == leader_id:
            raise PortfolioError("Kendi portföyünüzü kopyalayamazsınız.")

        rate = self._rate()
        cache: dict[str, Decimal] = {}
        with self.SessionLocal.begin() as session:
            # Kilit sırası sabit (küçük id önce) — kilitlenme (deadlock) önlenir
            for uid in sorted((follower_id, leader_id)):
                self._locked_user(session, uid)
            leader = session.get(User, leader_id)
            follower = session.get(User, follower_id)
            leader_val = self._valuate(leader, list(leader.holdings), rate, cache)
            if not leader_val["holdings"]:
                raise PortfolioError("Lider yatırımcının portföyünde kopyalanacak varlık bulunmuyor.")

            capital_try = follower.try_balance + follower.usd_balance * rate
            if capital_try <= 0:
                raise PortfolioError("Portföy kopyalamak için kullanılabilir nakit bakiyeniz bulunmuyor.")

            executed = []
            for row in leader_val["holdings"]:
                weight = _d(row["weight_pct"]) / 100
                symbol, currency = row["symbol"], row["currency"]
                price = cache[symbol]
                target_try = capital_try * weight
                target_local = target_try / rate if currency == "USD" else target_try
                qty = _qty(target_local / price)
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
                    qty = _qty(getattr(follower, attr) / price)
                    if qty < MIN_QTY:
                        continue
                self._buy_locked(session, follower, symbol, qty, price, currency, note=f"Kopyalama: {leader.username}")
                executed.append({"symbol": symbol, "quantity": float(qty), "price": float(price), "currency": currency,
                                 "weight_pct": row["weight_pct"]})

            if not executed:
                raise PortfolioError("Bakiyeniz kopyalama için yeterli değil; hiçbir işlem gerçekleştirilemedi.")
            return {
                "message": f"{leader.display_name} adlı yatırımcının portföyü başarıyla kopyalandı ({len(executed)} varlık).",
                "leader": {"user_id": leader.id, "username": leader.username, "display_name": leader.display_name},
                "executed": executed,
                "balances": {"TRY": float(follower.try_balance), "USD": float(follower.usd_balance)},
            }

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
            } for t in rows]
