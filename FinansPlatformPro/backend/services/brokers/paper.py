"""PaperBroker — gerçek para olmadan, mevcut sanal portföy üzerinde çalışan broker.

Tüm bakiye ve lot hareketleri `PortfolioService.buy/sell` üzerinden, yani yalnızca `_write_tx()` içinde yapılır.
Piyasa emirleri anında gerçekleşir; bekleyen emir tutulmadığı için iptal edilecek bir şey kalmaz.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from backend.services.brokers.base import (
    STATUS_FILLED, Broker, BrokerError, OrderRequest, OrderResult,
)
from backend.services.portfolio_db import PortfolioError, PortfolioService
from backend.services.risk_engine import SIDE_BUY, SIDE_SELL


class PaperBroker(Broker):
    name = "paper"
    is_live = False

    def __init__(self, portfolio: PortfolioService):
        self.portfolio = portfolio
        # Süreç içi gerçekleşme kaydı (tekrar gönderim koruması); kalıcı emir geçmişi order_audit tablosundadır.
        self._fills: dict[str, tuple[int, OrderResult]] = {}

    def account(self, user_id: int) -> dict[str, Any]:
        p = self.portfolio.get_portfolio(user_id)
        return {"broker": self.name, "is_live": self.is_live, "balances": p["user"]["balances"], "totals": p["totals"]}

    def positions(self, user_id: int) -> list[dict[str, Any]]:
        return self.portfolio.get_portfolio(user_id)["holdings"]

    def place_order(self, order: OrderRequest) -> OrderResult:
        order_id = order.client_order_id or f"paper-{order.user_id}-{len(self._fills) + 1}"
        previous = self._fills.get(order_id)
        if previous is not None and previous[0] == order.user_id:  # aynı emir iki kez gönderilirse ikinci kez işlenmez
            return previous[1]
        try:
            if order.side == SIDE_BUY:
                fill = self.portfolio.buy(order.user_id, order.symbol, order.quantity, order.amount, ip=order.ip,
                                          risk_check=order.risk_check)
            elif order.side == SIDE_SELL:
                fill = self.portfolio.sell(order.user_id, order.symbol, order.quantity, order.sell_all, ip=order.ip,
                                           risk_check=order.risk_check)
            else:
                raise BrokerError(f"Geçersiz emir yönü: '{order.side}'. İzin verilen değerler: AL, SAT.", 422)
        except PortfolioError as exc:
            raise BrokerError(exc.message, exc.status_code, exc.retry_after) from None
        result = OrderResult(
            order_id=order_id, status=STATUS_FILLED, symbol=order.symbol, side=order.side,
            filled_quantity=Decimal(str(fill["quantity"])), price=Decimal(str(fill["price"])),
            currency=fill["currency"], message=fill["message"], raw=fill,
        )
        self._fills[order_id] = (order.user_id, result)
        return result

    def cancel_order(self, user_id: int, order_id: str) -> OrderResult:
        result = self.order_status(user_id, order_id)
        raise BrokerError(f"{result.symbol} emri zaten gerçekleşti; gerçekleşmiş emir iptal edilemez.", 409)

    def order_status(self, user_id: int, order_id: str) -> OrderResult:
        entry = self._fills.get(order_id)
        if entry is None or entry[0] != user_id:  # başkasının emri de "bulunamadı" olarak görünür
            raise BrokerError("Emir bulunamadı.", 404)
        return entry[1]
