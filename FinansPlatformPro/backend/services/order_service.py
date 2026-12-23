"""Emir akışı: niyet → risk motoru → denetim kaydı → broker.

Her emir (kullanıcının elle verdiği, yapay zekânın önerdiği veya otomatik verilen) önce `risk_engine.evaluate`
ile değerlendirilir ve sonucu ne olursa olsun `order_audit` tablosuna yazılır. Para hareketi yalnızca
broker üzerinden (PaperBroker → PortfolioService._write_tx) yapılır. Kesin risk kontrolü `_write_tx` kilidinin içindedir;
kilit dışındaki ilk değerlendirme yalnızca erken ret, öneri ve onay bekleyen emirler içindir.

Otomasyon seviyeleri yalnızca yapay zekâ kaynaklı emirleri etkiler; kullanıcının kendi verdiği emirler
(kararı kullanıcı verdiği için) doğrudan risk motorundan geçirilip broker'a iletilir.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from backend.services.brokers.base import Broker, BrokerError, OrderRequest
from backend.services.portfolio_db import (
    AUTOMATION_LEVELS, MONEY, PortfolioError, PortfolioService, RiskQuotes, User, check_sell_lots, is_whole_lot_symbol,
    resolve_buy_quantity,
)
from backend.services.risk_engine import (
    SIDE_BUY, SIDE_SELL, SIDES, OrderIntent, RiskBlocked, RiskContext, RiskLimits, RiskResult, evaluate, evaluate_gate,
)

SOURCE_USER = "kullanici"
SOURCE_AI = "yapay_zeka"
SOURCE_COPY = "kopyalama"
APPROVAL_REJECTION = "Emir onay anındaki risk kontrolünden geçemedi."
NO_ORDER_ON_HOLD = "Model TUT sinyali verdi; emir önerilmedi."


class OrderRejected(PortfolioError):
    """Risk motoru emri reddetti (denetim kaydı yazılmıştır)."""

    def __init__(self, message: str, order_id: int, risk: RiskResult):
        super().__init__(message, 422)
        self.order_id = order_id
        self.risk = risk


@dataclass(frozen=True)
class PricedOrder:
    symbol: str
    side: str
    quantity: Decimal | None
    amount: Decimal | None
    sell_all: bool
    price: Decimal
    currency: str
    value_try: Decimal
    price_as_of: datetime | None = None  # fiyatın sağlayıcıdan alındığı an


def _parse_time(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) and value else None


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


class OrderService:
    def __init__(self, portfolio: PortfolioService, broker: Broker, limits: RiskLimits | None = None):
        self.portfolio = portfolio
        self.broker = broker
        self.limits = limits or RiskLimits.from_settings()

    # ---------------------------------------------------------------- değerlendirme
    def price_order(self, user_id: int, symbol: str, side: str, quantity: Any = None, amount: Any = None,
                    sell_all: bool = False) -> PricedOrder:
        """Emrin güncel fiyatla TL karşılığını hesaplar ve girdi tutarlılığını denetler."""
        if side not in SIDES:
            raise PortfolioError(f"Geçersiz emir yönü: '{side}'. İzin verilen değerler: AL, SAT.", 422)
        qty, amt = _dec(quantity), _dec(amount)
        info = self.portfolio.quote_info(symbol)  # yalnızca taze canlı fiyat; değilse 503
        price, currency = info.price, info.currency
        if side == SIDE_BUY:
            if sell_all:
                raise PortfolioError("'Tamamını sat' seçeneği yalnızca satış emirlerinde kullanılabilir.", 422)
            if (qty is None) == (amt is None):
                raise PortfolioError("Alış emri için lot miktarı veya tutar alanlarından yalnızca biri girilmelidir.", 422)
            if is_whole_lot_symbol(symbol):  # risk, gerçekten alınacak tam lotun tutarıyla ölçülür
                value_local = resolve_buy_quantity(symbol, price, qty, amt) * price
            else:
                value_local = qty * price if qty is not None else amt
        else:
            if amt is not None:
                raise PortfolioError("Satış emri tutarla değil, lot miktarı veya 'tamamını sat' ile verilir.", 422)
            held = self.portfolio.holding_quantity(user_id, symbol)
            if held <= 0:
                raise PortfolioError(f"Portföyünüzde {symbol} bulunmuyor.", 400)
            if sell_all:
                qty = held
            if qty is None:
                raise PortfolioError("Satılacak lot miktarı girilmelidir.", 422)
            check_sell_lots(symbol, qty, held)
            value_local = qty * price
        if value_local is None or value_local <= 0:
            raise PortfolioError("Emir tutarı sıfırdan büyük olmalıdır.", 422)
        rate = self.portfolio.usdtry() if currency == "USD" else Decimal(1)
        return PricedOrder(symbol, side, qty, amt, sell_all, price, currency, (value_local * rate).quantize(MONEY),
                           info.as_of)

    def assess(self, user_id: int, order: PricedOrder) -> RiskResult:
        """Ön değerlendirme (kilit dışında): erken ret ve öneriler için. Kesin karar `_execute` içinde kilit altındadır."""
        return self._evaluate(user_id, order.symbol, order.side, order.value_try,
                              self.portfolio.risk_quotes(user_id, order.symbol))

    def _evaluate(self, user_id: int, symbol: str, side: str, value_try: Decimal, quotes: RiskQuotes,
                  session: Session | None = None) -> RiskResult:
        context = RiskContext(**self.portfolio.risk_state(user_id, symbol, quotes, session))
        return evaluate(OrderIntent(symbol, side, value_try), context, self.limits)

    # ---------------------------------------------------------------- kayıt ve gerçekleştirme
    def _record(self, user_id: int, order: PricedOrder | None, *, symbol: str, side: str, source: str, level: str,
                reason: str | None, risk: RiskResult | None, status: str, message: str | None, ip: str | None) -> int:
        return self.portfolio.record_order(
            user_id=user_id, source=source, automation_level=level, broker=self.broker.name,
            symbol=symbol, side=side,
            quantity=order.quantity if order else None, amount=order.amount if order else None,
            sell_all=order.sell_all if order else False, price=order.price if order else None,
            currency=order.currency if order else None, value_try=order.value_try if order else None,
            reason=(reason or None) and reason[:2000], risk_approved=None if risk is None else risk.approved,
            risk_summary=None if risk is None else risk.summary, status=status, result_message=message, ip=ip,
            price_as_of=order.price_as_of if order else None,
        )

    def _execute(self, user_id: int, order_id: int, order: PricedOrder, risk: RiskResult, ip: str | None,
                 rejection: str = "Emir risk kontrolünden geçemedi.") -> tuple[dict[str, Any], RiskResult]:
        """Emri broker'a iletir. Risk, bakiye kilidinin içinde güncel pozisyon ve gerçekleşme fiyatıyla yeniden
        ölçülür: aynı anda gelen emirler limitleri birlikte aşamaz. Dönen risk sonucu bu kesin değerlendirmedir
        (broker aynı emri ikinci kez işlemediyse ön değerlendirme `risk`)."""
        decided = [risk]

        def check(session: Session, user: User, value: Decimal, currency: str) -> None:
            value_try = (value * (quotes.rate if currency == "USD" else 1)).quantize(MONEY)
            result = self._evaluate(user.id, order.symbol, order.side, value_try, quotes, session)
            if not result.approved:
                raise RiskBlocked(result)
            decided.append(result)

        try:
            quotes = self.portfolio.risk_quotes(user_id, order.symbol)
            fill = self.broker.place_order(OrderRequest(
                user_id=user_id, symbol=order.symbol, side=order.side, quantity=order.quantity, amount=order.amount,
                sell_all=order.sell_all, client_order_id=f"emir-{order_id}", ip=ip, risk_check=check,
            ))
        except RiskBlocked as exc:
            risk = exc.result
            self.portfolio.update_order(order_id, status="REDDEDILDI", risk_approved=False, risk_summary=risk.summary,
                                        result_message=risk.summary)
            raise OrderRejected(f"{rejection} {risk.summary}", order_id, risk) from None
        except (BrokerError, PortfolioError) as exc:
            self.portfolio.update_order(order_id, status="HATA", result_message=exc.message)
            raise PortfolioError(exc.message, exc.status_code, exc.retry_after) from None
        self.portfolio.update_order(order_id, status="GERCEKLESTI", result_message=fill.message,
                                    price=fill.price, filled_quantity=fill.filled_quantity,
                                    price_as_of=_parse_time((fill.raw or {}).get("price_as_of")) or order.price_as_of)
        return fill.raw or {"message": fill.message}, decided[-1]

    def submit(self, user_id: int, symbol: str, side: str, quantity: Any = None, amount: Any = None,
               sell_all: bool = False, *, source: str = SOURCE_USER, reason: str | None = None,
               ip: str | None = None) -> dict[str, Any]:
        """Kullanıcının kendi emri: risk motorundan geçerse broker'a iletilir, geçmezse kayıt yazılıp reddedilir."""
        level = self.portfolio.automation_level(user_id)
        try:
            order = self.price_order(user_id, symbol, side, quantity, amount, sell_all)
        except PortfolioError as exc:
            self._record(user_id, None, symbol=symbol, side=side, source=source, level=level, reason=reason,
                         risk=None, status="HATA", message=exc.message, ip=ip)
            raise
        risk = self.assess(user_id, order)
        if not risk.approved:
            order_id = self._record(user_id, order, symbol=symbol, side=side, source=source, level=level, reason=reason,
                                    risk=risk, status="REDDEDILDI", message=risk.summary, ip=ip)
            raise OrderRejected(f"Emir risk kontrolünden geçemedi. {risk.summary}", order_id, risk)
        order_id = self._record(user_id, order, symbol=symbol, side=side, source=source, level=level, reason=reason,
                                risk=risk, status="ISLENIYOR", message=None, ip=ip)
        fill, risk = self._execute(user_id, order_id, order, risk, ip)
        return {**fill, "order_id": order_id, "risk": risk.as_dict()}

    # ---------------------------------------------------------------- yapay zekâ kaynaklı emirler
    def ai_order(self, user_id: int, symbol: str, decision: dict[str, Any], quantity: Any = None, amount: Any = None,
                 ip: str | None = None) -> dict[str, Any]:
        """Yapay zekâ kararını kullanıcının otomasyon seviyesine göre işler.

        oneri    → yalnızca öneri ve risk ön değerlendirmesi kaydedilir, emir verilmez.
        onayli   → risk kontrolünden geçen emir 'onay bekliyor' durumunda hazırlanır.
        otomatik → risk kontrolünden geçen emir doğrudan verilir (yalnızca sanal broker ile).
        """
        level = self.portfolio.automation_level(user_id)
        side = decision.get("decision")
        reason = decision.get("summary")
        base = {"automation_level": level, "automation_label": AUTOMATION_LEVELS[level], "decision": side}

        if side not in SIDES:
            order_id = self._record(user_id, None, symbol=symbol, side="TUT", source=SOURCE_AI, level=level, reason=reason,
                                    risk=None, status="ONERI", message=NO_ORDER_ON_HOLD, ip=ip)
            return {**base, "status": "ONERI", "order_id": order_id, "message": NO_ORDER_ON_HOLD}

        if level == "otomatik" and (self.broker.is_live or self.broker.name != "paper"):
            raise PortfolioError("Otomatik emir seviyesi şimdilik yalnızca sanal broker (PaperBroker) ile kullanılabilir.", 409)

        sell_all = side == SIDE_SELL and quantity is None
        try:
            order = self.price_order(user_id, symbol, side, quantity, amount if side == SIDE_BUY else None, sell_all)
        except PortfolioError as exc:
            order_id = self._record(user_id, None, symbol=symbol, side=side, source=SOURCE_AI, level=level, reason=reason,
                                    risk=None, status="HATA", message=exc.message, ip=ip)
            return {**base, "status": "HATA", "order_id": order_id, "message": exc.message}

        risk = self.assess(user_id, order)
        common = dict(symbol=symbol, side=side, source=SOURCE_AI, level=level, reason=reason, risk=risk, ip=ip)
        if level == "oneri":
            message = f"Öneri: {symbol} için {side}. Otomasyon seviyeniz 'Yalnızca öneri' olduğu için emir verilmedi."
            order_id = self._record(user_id, order, status="ONERI", message=message, **common)
            return {**base, "status": "ONERI", "order_id": order_id, "message": message, "risk": risk.as_dict()}
        if not risk.approved:
            order_id = self._record(user_id, order, status="REDDEDILDI", message=risk.summary, **common)
            return {**base, "status": "REDDEDILDI", "order_id": order_id, "message": risk.summary, "risk": risk.as_dict()}
        if level == "onayli":
            message = f"{symbol} için {side} emri hazırlandı ve onayınızı bekliyor."
            order_id = self._record(user_id, order, status="ONAY_BEKLIYOR", message=message, **common)
            return {**base, "status": "ONAY_BEKLIYOR", "order_id": order_id, "message": message, "risk": risk.as_dict()}
        order_id = self._record(user_id, order, status="ISLENIYOR", message=None, **common)
        try:
            fill, risk = self._execute(user_id, order_id, order, risk, ip)
        except OrderRejected as exc:
            return {**base, "status": "REDDEDILDI", "order_id": order_id, "message": exc.risk.summary, "risk": exc.risk.as_dict()}
        except PortfolioError as exc:
            return {**base, "status": "HATA", "order_id": order_id, "message": exc.message, "risk": risk.as_dict()}
        return {**base, "status": "GERCEKLESTI", "order_id": order_id, "message": fill.get("message"),
                "risk": risk.as_dict(), "fill": fill}

    def approve(self, user_id: int, order_id: int, ip: str | None = None) -> dict[str, Any]:
        """Onay bekleyen emri güncel fiyat ve güncel risk durumuyla yeniden değerlendirip verir."""
        record = self.portfolio.get_order(user_id, order_id)
        if record["status"] != "ONAY_BEKLIYOR":
            raise PortfolioError(f"Yalnızca onay bekleyen emirler onaylanabilir (mevcut durum: {record['status_label']}).", 409)
        try:
            order = self.price_order(user_id, record["symbol"], record["side"], record["quantity"] if not record["sell_all"] else None,
                                     record["amount"], record["sell_all"])
        except PortfolioError as exc:
            self.portfolio.update_order(order_id, status="HATA", result_message=exc.message)
            raise
        risk = self.assess(user_id, order)
        if not risk.approved:
            self.portfolio.update_order(order_id, status="REDDEDILDI", risk_approved=False, risk_summary=risk.summary,
                                        result_message=risk.summary)
            raise OrderRejected(f"{APPROVAL_REJECTION} {risk.summary}", order_id, risk)
        self.portfolio.update_order(order_id, status="ISLENIYOR", risk_approved=True, risk_summary=risk.summary,
                                    price=order.price, value_try=order.value_try, price_as_of=order.price_as_of)
        fill, risk = self._execute(user_id, order_id, order, risk, ip, APPROVAL_REJECTION)
        return {**fill, "order_id": order_id, "risk": risk.as_dict()}

    def cancel(self, user_id: int, order_id: int) -> dict[str, Any]:
        record = self.portfolio.get_order(user_id, order_id)
        if record["status"] == "ONAY_BEKLIYOR":
            self.portfolio.update_order(order_id, status="IPTAL", result_message="Emir kullanıcı tarafından iptal edildi.")
            return {"message": f"{record['symbol']} emri iptal edildi.", "order": self.portfolio.get_order(user_id, order_id)}
        if record["status"] == "GERCEKLESTI":
            raise PortfolioError(f"{record['symbol']} emri zaten gerçekleşti; gerçekleşmiş emir iptal edilemez.", 409)
        raise PortfolioError(f"Bu emir iptal edilemez (mevcut durum: {record['status_label']}).", 409)

    # ---------------------------------------------------------------- toplu işlemler (portföy kopyalama)
    def _gate(self, user_id: int, rate: Decimal, session: Session | None = None) -> RiskResult:
        state = self.portfolio.risk_state(user_id, None, RiskQuotes(rate, {}), session)
        return evaluate_gate(RiskContext(**state), self.limits)

    def _reject_bulk(self, user_id: int, risk: RiskResult, ip: str | None) -> OrderRejected:
        order_id = self._record(user_id, None, symbol="PORTFOY", side=SIDE_BUY, source=SOURCE_COPY,
                                level=self.portfolio.automation_level(user_id), reason="Portföy kopyalama",
                                risk=risk, status="REDDEDILDI", message=risk.summary, ip=ip)
        return OrderRejected(f"Portföy kopyalama risk kontrolünden geçemedi. {risk.summary}", order_id, risk)

    def guard_bulk(self, user_id: int, ip: str | None = None) -> None:
        """Portföy kopyalama gibi çok bacaklı işlemler için acil durdurma ve günlük zarar kapısı.
        Kopyalamanın bacakları liderin ağırlıklarını izlediği için tek emir ve sembol payı limitleri burada uygulanmaz."""
        risk = self._gate(user_id, self.portfolio.usdtry())
        if not risk.approved:
            raise self._reject_bulk(user_id, risk, ip)

    def copy_portfolio(self, user_id: int, leader_id: int | None = None, ip: str | None = None) -> dict[str, Any]:
        """Kopyalama: kapı önce erken ret için, sonra bakiye kilidinin içinde kesin olarak denetlenir."""
        self.guard_bulk(user_id, ip)
        rate = self.portfolio.usdtry()

        def check(session: Session, user: User) -> None:
            risk = self._gate(user.id, rate, session)
            if not risk.approved:
                raise RiskBlocked(risk)

        try:
            result = self.portfolio.copy_portfolio(user_id, leader_id, ip=ip, risk_check=check)
        except RiskBlocked as exc:
            raise self._reject_bulk(user_id, exc.result, ip) from None
        return {**result, "order_id": self.record_bulk(user_id, result, ip)}

    def record_bulk(self, user_id: int, result: dict[str, Any], ip: str | None = None) -> int:
        executed = result.get("executed", [])
        return self._record(user_id, None, symbol="PORTFOY", side=SIDE_BUY, source=SOURCE_COPY,
                            level=self.portfolio.automation_level(user_id),
                            reason=f"Portföy kopyalama: {result.get('leader', {}).get('username', '-')}"
                                   f" ({len(executed)} varlık)",
                            risk=None, status="GERCEKLESTI", message=result.get("message"), ip=ip)
