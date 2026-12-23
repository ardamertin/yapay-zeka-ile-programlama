"""Broker arayüzü. Sanal (PaperBroker) ve ileride eklenecek gerçek broker'lar aynı sözleşmeyi uygular."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

STATUS_FILLED = "GERCEKLESTI"
STATUS_PENDING = "BEKLIYOR"
STATUS_CANCELLED = "IPTAL"
STATUS_REJECTED = "REDDEDILDI"


class BrokerError(Exception):
    def __init__(self, message: str, status_code: int = 400, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after  # 503'te `Retry-After` başlığı (sn)


@dataclass(frozen=True)
class OrderRequest:
    """Piyasa emri. AL için `quantity` veya `amount` (varlığın para biriminde) girilir; SAT için `quantity` veya `sell_all`."""
    user_id: int
    symbol: str
    side: str                       # AL | SAT
    quantity: Decimal | None = None
    amount: Decimal | None = None
    sell_all: bool = False
    client_order_id: str | None = None  # denetim kaydı numarası; broker tarafında tekrar gönderimi engellemek için
    ip: str | None = None
    # Kesin risk kontrolü: PaperBroker bakiye kilidinin içinde çağırır; reddederse `RiskBlocked` yükselir.
    risk_check: Callable[..., None] | None = None


@dataclass(frozen=True)
class OrderResult:
    order_id: str
    status: str
    symbol: str
    side: str
    filled_quantity: Decimal
    price: Decimal | None
    currency: str | None
    message: str
    raw: dict[str, Any] | None = None


class Broker(ABC):
    """Hesap bilgisi, pozisyonlar, emir verme/iptal/durum sorgulama."""

    name: str = "tanimsiz"
    is_live: bool = False  # gerçek para hareket ettiren broker'lar True döner

    @abstractmethod
    def account(self, user_id: int) -> dict[str, Any]: ...

    @abstractmethod
    def positions(self, user_id: int) -> list[dict[str, Any]]: ...

    @abstractmethod
    def place_order(self, order: OrderRequest) -> OrderResult: ...

    @abstractmethod
    def cancel_order(self, user_id: int, order_id: str) -> OrderResult: ...

    @abstractmethod
    def order_status(self, user_id: int, order_id: str) -> OrderResult: ...
