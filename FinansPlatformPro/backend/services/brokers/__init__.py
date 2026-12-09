"""Broker kaydı ve işlem modu doğrulaması.

Bu sürümde yalnızca sanal PaperBroker vardır. Gerçek bir broker eklendiğinde `LIVE_BROKERS` sözlüğüne
kaydedilir; TRADING_MODE=live yalnızca orada kayıtlı bir broker seçildiğinde kabul edilir.
"""
from __future__ import annotations

from typing import Callable

from backend.services.brokers.base import Broker, BrokerError, OrderRequest, OrderResult
from backend.services.brokers.paper import PaperBroker
from backend.services.portfolio_db import PortfolioService

TRADING_MODES = ("demo", "live")
DEMO_BROKERS: dict[str, Callable[[PortfolioService], Broker]] = {"paper": PaperBroker}
LIVE_BROKERS: dict[str, Callable[[PortfolioService], Broker]] = {}  # gerçek broker'lar burada kaydedilecek


class TradingConfigError(RuntimeError):
    """İşlem modu yapılandırması geçersiz; uygulama açılmaz."""


def validate_trading_config(trading_mode: str, broker: str) -> None:
    if trading_mode not in TRADING_MODES:
        raise TradingConfigError(
            f"Geçersiz TRADING_MODE değeri: '{trading_mode}'. İzin verilen değerler: demo, live."
        )
    if trading_mode == "live":
        if broker not in LIVE_BROKERS:
            raise TradingConfigError(
                "TRADING_MODE=live seçildi ancak yapılandırılmış bir gerçek broker yok "
                f"(BROKER='{broker}'). Gerçek parayla işlem yapılmaması için uygulama başlatılmadı. "
                "Sanal işlem için TRADING_MODE=demo kullanın."
            )
    elif broker not in DEMO_BROKERS:
        raise TradingConfigError(
            f"Demo modunda yalnızca sanal broker kullanılabilir. Geçersiz BROKER değeri: '{broker}'. "
            f"İzin verilen değerler: {', '.join(DEMO_BROKERS)}."
        )


def create_broker(trading_mode: str, broker: str, portfolio: PortfolioService) -> Broker:
    validate_trading_config(trading_mode, broker)
    registry = LIVE_BROKERS if trading_mode == "live" else DEMO_BROKERS
    return registry[broker](portfolio)


__all__ = [
    "Broker", "BrokerError", "OrderRequest", "OrderResult", "PaperBroker", "TradingConfigError", "TRADING_MODES",
    "create_broker", "validate_trading_config",
]
