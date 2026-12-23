"""Risk motoru — her emir (kullanıcı, yapay zekâ veya otomatik) broker'a gitmeden önce buradan geçer.

Saf fonksiyonlardan oluşur: veritabanına, ağa veya broker'a dokunmaz; girdiler `OrderIntent` ve `RiskContext`
olarak verilir. Tüm tutarlar `Decimal`, tüm ret nedenleri Türkçedir. Sınır değerin kendisi kabul edilir
(ör. limit 50.000 TL ise 50.000,00 TL'lik emir geçer, 50.000,01 TL'lik emir reddedilir).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from backend.core.config import settings

SIDE_BUY = "AL"
SIDE_SELL = "SAT"
SIDES = (SIDE_BUY, SIDE_SELL)

_MONEY = Decimal("0.01")


def _fmt_try(value: Decimal) -> str:
    text = f"{value.quantize(_MONEY, rounding=ROUND_HALF_UP):,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def _fmt_pct(value: Decimal) -> str:
    return "%" + f"{value.quantize(_MONEY, rounding=ROUND_HALF_UP):f}".replace(".", ",")


@dataclass(frozen=True)
class RiskLimits:
    max_order_try: Decimal
    max_position_pct: Decimal
    max_daily_loss_try: Decimal

    @classmethod
    def from_settings(cls) -> "RiskLimits":
        return cls(settings.risk_max_order_try, settings.risk_max_position_pct, settings.risk_max_daily_loss_try)

    def as_dict(self) -> dict[str, float]:
        return {
            "max_order_try": float(self.max_order_try),
            "max_position_pct": float(self.max_position_pct),
            "max_daily_loss_try": float(self.max_daily_loss_try),
        }


@dataclass(frozen=True)
class OrderIntent:
    """Risk değerlendirmesi için emrin TL karşılığı özeti."""
    symbol: str
    side: str
    value_try: Decimal


@dataclass(frozen=True)
class RiskContext:
    """Emir anındaki portföy ve kontrol durumu."""
    equity_try: Decimal
    position_value_try: Decimal
    daily_realized_pnl_try: Decimal
    user_kill_switch: bool = False
    global_kill_switch: bool = False


@dataclass
class RiskResult:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.approved:
            return "Emir tüm risk kontrollerinden geçti."
        return " ".join(self.reasons)

    def as_dict(self) -> dict[str, Any]:
        return {"approved": self.approved, "summary": self.summary, "reasons": list(self.reasons), "checks": list(self.checks)}


class RiskBlocked(Exception):
    """Yazma kilidinin içindeki kesin risk kontrolü reddetti; işlem geri alınır, para hareketi olmaz."""

    def __init__(self, result: RiskResult):
        super().__init__(result.summary)
        self.result = result


def _kill_switch_checks(ctx: RiskContext, check: Any) -> None:
    check(
        "acil_durdurma_platform", "Platform acil durdurma", not ctx.global_kill_switch,
        "Platform genelinde acil durdurma (kill switch) etkin; şu anda hiçbir emir kabul edilmiyor.",
    )
    check(
        "acil_durdurma_kullanici", "Hesap acil durdurma", not ctx.user_kill_switch,
        "Hesabınızda acil durdurma etkin. Yeni emir verebilmek için önce acil durdurmayı kapatmalısınız.",
    )


def _daily_loss_check(ctx: RiskContext, limits: RiskLimits, check: Any) -> None:
    loss = -ctx.daily_realized_pnl_try if ctx.daily_realized_pnl_try < 0 else Decimal(0)
    check(
        "gunluk_zarar_limiti", "Günlük azami zarar", loss <= limits.max_daily_loss_try,
        f"Bugünkü gerçekleşen zararınız ({_fmt_try(loss)}) günlük zarar sınırını ({_fmt_try(limits.max_daily_loss_try)}) "
        "aştı. Bugün yeni alış emri verilemez; mevcut pozisyonlarınızı satabilirsiniz.",
        daily_loss_try=float(loss), limit_try=float(limits.max_daily_loss_try),
    )


def _collector(result: "RiskResult") -> Any:
    def check(rule: str, label: str, passed: bool, reason: str | None, **detail: Any) -> None:
        result.checks.append({"rule": rule, "label": label, "passed": passed, **detail})
        if not passed:
            result.approved = False
            if reason:
                result.reasons.append(reason)
    return check


def evaluate_gate(ctx: RiskContext, limits: RiskLimits) -> RiskResult:
    """Çok bacaklı, risk artıran işlemler (ör. portföy kopyalama) için kapı: acil durdurma ve günlük zarar sınırı."""
    result = RiskResult(True)
    check = _collector(result)
    _kill_switch_checks(ctx, check)
    _daily_loss_check(ctx, limits, check)
    return result


def evaluate(intent: OrderIntent, ctx: RiskContext, limits: RiskLimits) -> RiskResult:
    """Emri sırasıyla acil durdurma, tek emir tutarı, günlük zarar ve sembol yoğunlaşması kurallarından geçirir.

    - Acil durdurma (platform veya kullanıcı) açıkken alış ve satış dahil hiçbir emir verilmez.
    - Günlük zarar sınırı aşıldıysa yeni alış (risk artıran) emirleri reddedilir; pozisyon kapatan satışlara
      izin verilir, böylece kullanıcı zararı büyütmeden riskini azaltabilir.
    - Sembol payı sınırı yalnızca alışlarda uygulanır (satış payı azaltır).
    """
    if intent.side not in SIDES:
        return RiskResult(False, [f"Geçersiz emir yönü: '{intent.side}'. İzin verilen değerler: AL, SAT."],
                          [{"rule": "emir_yonu", "passed": False}])
    value = intent.value_try
    result = RiskResult(True)
    check = _collector(result)

    if value <= 0:
        check("emir_tutari", "Emir tutarı", False, "Emir tutarı sıfırdan büyük olmalıdır.")
        return result

    _kill_switch_checks(ctx, check)
    check(
        "tek_emir_limiti", "Tek emir üst tutarı", value <= limits.max_order_try,
        f"Emir tutarı ({_fmt_try(value)}) tek emir üst limitini ({_fmt_try(limits.max_order_try)}) aşıyor. "
        "Emri daha küçük parçalara bölebilirsiniz.",
        value_try=float(value), limit_try=float(limits.max_order_try),
    )

    if intent.side == SIDE_BUY:
        _daily_loss_check(ctx, limits, check)
        if ctx.equity_try <= 0:
            check("sembol_payi", "Tek sembol payı", False, "Portföy değeri hesaplanamadığı için alış emri değerlendirilemedi.")
        else:
            share = (ctx.position_value_try + value) / ctx.equity_try * 100
            check(
                "sembol_payi", "Tek sembol payı", share <= limits.max_position_pct,
                f"Bu emirle {intent.symbol} portföyünüzün {_fmt_pct(share)} kadarına ulaşır; tek sembol için izin verilen "
                f"en yüksek pay {_fmt_pct(limits.max_position_pct)}.",
                share_pct=float(share.quantize(_MONEY)), limit_pct=float(limits.max_position_pct),
            )
    return result
