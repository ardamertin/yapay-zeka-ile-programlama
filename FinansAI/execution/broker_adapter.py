"""
execution/broker_adapter.py
Emir iletim katmanı. Strateji kodu yalnızca `BaseBrokerAdapter` arayüzünü bilir;
sanal (paper) ve gerçek kurum köprüleri birbirinin yerine takılabilir.

- PaperBrokerAdapter   : Emirleri SQLite tabanlı PaperTrader'da anında gerçekleştirir.
- MidasWebhookAdapter  : Yarı-otomatik köprü. Midas'ın herkese açık bir emir API'si
                         olmadığından emirleri ASLA kendiliğinden göndermez; sinyali dış bir
                         webhook'a (Telegram/Discord/Slack/n8n vb.) bildirir ve SQLite emir
                         kuyruğuna `PENDING` olarak yazar. Kullanıcı emri Midas uygulamasında
                         elle girer ve kuyrukta `approve` / `reject` / `mark_executed` ile işaretler.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import urllib.error
import urllib.request
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Iterator

import pandas as pd

from execution.paper_trader import DEFAULT_DB_PATH, PaperTrader

logger = logging.getLogger(__name__)


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(str, Enum):
    PENDING = "PENDING"         # kuyrukta, kullanıcı onayı bekliyor
    APPROVED = "APPROVED"       # kullanıcı onayladı, kurumda girilmesi bekleniyor
    FILLED = "FILLED"           # gerçekleşti
    REJECTED = "REJECTED"       # reddedildi / yetersiz bakiye
    CANCELLED = "CANCELLED"


@dataclass
class Order:
    ticker: str
    side: OrderSide
    quantity: int
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    reason: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def __post_init__(self) -> None:
        self.side = OrderSide(self.side)
        self.order_type = OrderType(self.order_type)
        if self.quantity <= 0:
            raise ValueError("Emir adedi pozitif olmalı.")
        if self.order_type is OrderType.LIMIT and not self.limit_price:
            raise ValueError("Limit emir için limit_price gerekli.")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["side"], d["order_type"] = self.side.value, self.order_type.value
        return d


@dataclass
class OrderResult:
    order_id: str
    status: OrderStatus
    filled_quantity: int = 0
    fill_price: float | None = None
    message: str = ""


# --------------------------------------------------------------------------- #
# Soyut arayüz
# --------------------------------------------------------------------------- #
class BaseBrokerAdapter(ABC):
    """Tüm broker köprülerinin uyması gereken arayüz."""

    name: str = "base"

    @abstractmethod
    def place_order(self, order: Order) -> OrderResult:
        """Emri iletir/gerçekleştirir."""

    @abstractmethod
    def cancel_order(self, order_id: str) -> bool:
        """Bekleyen emri iptal eder."""

    @abstractmethod
    def get_positions(self) -> pd.DataFrame:
        """Açık pozisyonlar."""

    @abstractmethod
    def get_cash(self) -> float:
        """Kullanılabilir nakit (TL)."""

    def publish_signal(
        self, ticker: str, side: str, quantity: int, price: float | None = None, reason: str = ""
    ) -> None:
        """Bilgi amaçlı sinyal bildirimi (varsayılan: yalnızca log)."""
        logger.info("[%s] Sinyal: %s %s x%d @ %s (%s)", self.name, side, ticker, quantity, price, reason)

    def is_live(self) -> bool:
        """Gerçek para ile emir gerçekleştiriyor mu?"""
        return False


# --------------------------------------------------------------------------- #
# Sanal broker
# --------------------------------------------------------------------------- #
class PaperBrokerAdapter(BaseBrokerAdapter):
    """Emirleri PaperTrader üzerinde anında gerçekleştirir."""

    name = "paper"

    def __init__(
        self,
        trader: PaperTrader | None = None,
        price_provider: Callable[[str], float] | None = None,
    ) -> None:
        self.trader = trader or PaperTrader()
        self.price_provider = price_provider

    def _price(self, order: Order) -> float | None:
        if order.order_type is OrderType.LIMIT:
            return order.limit_price
        if order.limit_price:
            return order.limit_price
        return self.price_provider(order.ticker) if self.price_provider else None

    def place_order(self, order: Order) -> OrderResult:
        price = self._price(order)
        if price is None or price <= 0:
            return OrderResult(order.id, OrderStatus.REJECTED, message="Piyasa fiyatı alınamadı.")
        if order.side is OrderSide.BUY:
            t = self.trader.buy(order.ticker, price, quantity=order.quantity, reason=order.reason or "Broker emri")
        else:
            t = self.trader.sell(order.ticker, price, quantity=order.quantity, reason=order.reason or "Broker emri")
        if t is None:
            return OrderResult(order.id, OrderStatus.REJECTED, message="Yetersiz bakiye veya pozisyon.")
        return OrderResult(order.id, OrderStatus.FILLED, t.quantity, t.price, f"İşlem #{t.id}")

    def cancel_order(self, order_id: str) -> bool:
        return False  # sanal emirler anında gerçekleşir

    def get_positions(self) -> pd.DataFrame:
        return self.trader.get_positions()

    def get_cash(self) -> float:
        return self.trader.cash


# --------------------------------------------------------------------------- #
# Midas yarı-otomatik webhook köprüsü
# --------------------------------------------------------------------------- #
QUEUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS order_queue (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    broker TEXT NOT NULL,
    ticker TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    order_type TEXT NOT NULL,
    limit_price REAL,
    stop_loss REAL,
    take_profit REAL,
    reason TEXT,
    status TEXT NOT NULL,
    fill_price REAL,
    webhook_status TEXT,
    note TEXT
);
"""


class MidasWebhookAdapter(BaseBrokerAdapter):
    """
    Anlık al-sat sinyallerini dış webhook'a bildiren ve yarı-otomatik emir kuyruğuna aktaran köprü.

    webhook_url: verilmezse `MIDAS_WEBHOOK_URL` ortam değişkeni; o da yoksa yalnızca kuyruğa yazılır.
    Payload (JSON): {"event", "broker", "order": {...}, "message"}  — Slack/Discord uyumlu
    `text`/`content` alanları da eklenir.
    """

    name = "midas"

    def __init__(
        self,
        webhook_url: str | None = None,
        db_path: str | Path = DEFAULT_DB_PATH,
        timeout: float = 5.0,
        notify_signals: bool = True,
    ) -> None:
        self.webhook_url = webhook_url if webhook_url is not None else os.getenv("MIDAS_WEBHOOK_URL")
        self.db_path = Path(db_path)
        self.timeout = timeout
        self.notify_signals = notify_signals
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(QUEUE_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    # ------------------------------------------------------------------ #
    @staticmethod
    def _format_message(event: str, ticker: str, side: str, quantity: int, price, reason: str) -> str:
        icon = "🟢" if side == "BUY" else "🔴"
        verb = "AL" if side == "BUY" else "SAT"
        px = f" @ {price:.2f} TL" if price else ""
        return f"{icon} [{event}] {ticker} {verb} x{quantity}{px} — {reason}".strip()

    def _post(self, payload: dict) -> str:
        """Webhook'a JSON gönderir; durum etiketini döner (hata fırlatmaz)."""
        if not self.webhook_url:
            return "skipped (url yok)"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.webhook_url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return f"ok ({resp.status})"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            logger.warning("Webhook gönderimi başarısız: %s", exc)
            return f"error ({exc})"

    def _set_status(self, order_id: str, status: OrderStatus, note: str | None = None, fill_price=None) -> bool:
        with self._connect() as con:
            cur = con.execute(
                "UPDATE order_queue SET status = ?, updated_at = ?, note = COALESCE(?, note), "
                "fill_price = COALESCE(?, fill_price) WHERE id = ?",
                (status.value, datetime.now().isoformat(timespec="seconds"), note, fill_price, order_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------ #
    def place_order(self, order: Order) -> OrderResult:
        """Emri kuyruğa PENDING olarak yazar ve webhook'a bildirir (gerçek emir iletmez)."""
        msg = self._format_message("EMİR ONAYI BEKLİYOR", order.ticker, order.side.value,
                                   order.quantity, order.limit_price, order.reason)
        payload = {"event": "order_pending", "broker": self.name, "order": order.to_dict(),
                   "message": msg, "text": msg, "content": msg}
        webhook_status = self._post(payload)
        with self._connect() as con:
            con.execute(
                "INSERT INTO order_queue VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (order.id, order.created_at, order.created_at, self.name, order.ticker, order.side.value,
                 order.quantity, order.order_type.value, order.limit_price, order.stop_loss,
                 order.take_profit, order.reason, OrderStatus.PENDING.value, None, webhook_status, None),
            )
        return OrderResult(order.id, OrderStatus.PENDING, message=f"Kuyruğa alındı · webhook: {webhook_status}")

    def publish_signal(self, ticker: str, side: str, quantity: int, price: float | None = None, reason: str = "") -> None:
        """PaperTrader işlemlerini anlık bildirim olarak iletir (kuyruğa yazmaz)."""
        if not self.notify_signals:
            return
        msg = self._format_message("SİNYAL", ticker, side, quantity, price, reason)
        self._post({"event": "signal", "broker": self.name,
                    "signal": {"ticker": ticker, "side": side, "quantity": quantity, "price": price, "reason": reason},
                    "message": msg, "text": msg, "content": msg})

    def cancel_order(self, order_id: str) -> bool:
        return self._set_status(order_id, OrderStatus.CANCELLED, "Kullanıcı iptali")

    def approve(self, order_id: str, note: str | None = None) -> bool:
        return self._set_status(order_id, OrderStatus.APPROVED, note)

    def reject(self, order_id: str, note: str | None = None) -> bool:
        return self._set_status(order_id, OrderStatus.REJECTED, note)

    def mark_executed(self, order_id: str, fill_price: float, note: str | None = None) -> bool:
        """Kullanıcı emri Midas'ta gerçekleştirdikten sonra kuyruğu günceller."""
        return self._set_status(order_id, OrderStatus.FILLED, note, fill_price)

    def get_queue(self, status: OrderStatus | str | None = None) -> pd.DataFrame:
        q, args = "SELECT * FROM order_queue WHERE broker = ?", [self.name]
        if status is not None:
            q += " AND status = ?"
            args.append(OrderStatus(status).value)
        with self._connect() as con:
            return pd.read_sql_query(q + " ORDER BY created_at", con, params=args)

    def pending_orders(self) -> pd.DataFrame:
        return self.get_queue(OrderStatus.PENDING)

    def get_positions(self) -> pd.DataFrame:
        """Gerçekleşmiş (FILLED) kuyruk kayıtlarından türetilen net pozisyonlar."""
        filled = self.get_queue(OrderStatus.FILLED)
        if filled.empty:
            return pd.DataFrame(columns=["ticker", "quantity"])
        signed = filled["quantity"].where(filled["side"] == "BUY", -filled["quantity"])
        net = signed.groupby(filled["ticker"]).sum()
        return net[net != 0].rename("quantity").reset_index()

    def get_cash(self) -> float:
        raise NotImplementedError("Midas bakiye bilgisi API ile alınamıyor; uygulamadan kontrol edin.")
