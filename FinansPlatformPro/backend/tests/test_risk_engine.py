"""Risk motoru — saf fonksiyonlar; sınır durumları (limit tam sınırda, acil durdurma, günlük zarar) dahil."""
import dataclasses
from decimal import Decimal

import pytest

from backend.core import config
from backend.services.risk_engine import (
    OrderIntent, RiskContext, RiskLimits, RiskResult, evaluate, evaluate_gate,
)

LIMITS = RiskLimits(max_order_try=Decimal("50000"), max_position_pct=Decimal("25"), max_daily_loss_try=Decimal("10000"))
CTX = RiskContext(equity_try=Decimal("400000"), position_value_try=Decimal("0"), daily_realized_pnl_try=Decimal("0"))


def buy(value: str, symbol: str = "THYAO.IS") -> OrderIntent:
    return OrderIntent(symbol, "AL", Decimal(value))


def sell(value: str, symbol: str = "THYAO.IS") -> OrderIntent:
    return OrderIntent(symbol, "SAT", Decimal(value))


def failed_rules(result: RiskResult) -> set[str]:
    return {c["rule"] for c in result.checks if not c["passed"]}


def test_clean_order_is_approved_with_all_checks_listed():
    result = evaluate(buy("10000"), CTX, LIMITS)
    assert result.approved and result.reasons == []
    assert result.summary == "Emir tüm risk kontrollerinden geçti."
    assert {c["rule"] for c in result.checks} == {
        "acil_durdurma_platform", "acil_durdurma_kullanici", "tek_emir_limiti", "gunluk_zarar_limiti", "sembol_payi",
    }
    assert result.as_dict()["approved"] is True


# ---------------------------------------------------------------- tek emir üst tutarı
def test_order_exactly_at_limit_is_approved():
    assert evaluate(buy("50000"), CTX, LIMITS).approved


def test_order_one_kurus_over_limit_is_rejected_with_turkish_reason():
    result = evaluate(buy("50000.01"), CTX, LIMITS)
    assert not result.approved and failed_rules(result) == {"tek_emir_limiti"}
    assert "50.000,01 TL" in result.reasons[0] and "50.000,00 TL" in result.reasons[0]
    assert "parçalara" in result.summary


def test_order_limit_also_applies_to_sells():
    assert failed_rules(evaluate(sell("50000.01"), CTX, LIMITS)) == {"tek_emir_limiti"}


# ---------------------------------------------------------------- tek sembol payı
def test_position_share_exactly_at_limit_is_approved():
    ctx = dataclasses.replace(CTX, position_value_try=Decimal("60000"))
    assert evaluate(buy("40000"), ctx, LIMITS).approved  # (60.000 + 40.000) / 400.000 = %25


def test_position_share_over_limit_is_rejected():
    ctx = dataclasses.replace(CTX, position_value_try=Decimal("60000"))
    result = evaluate(buy("40000.01"), ctx, LIMITS)
    assert failed_rules(result) == {"sembol_payi"}
    assert "THYAO.IS" in result.reasons[0] and "%25" in result.reasons[0]


def test_position_share_is_not_checked_for_sells():
    ctx = dataclasses.replace(CTX, position_value_try=Decimal("390000"))
    assert evaluate(sell("40000"), ctx, LIMITS).approved


def test_buy_is_rejected_when_equity_unknown():
    ctx = dataclasses.replace(CTX, equity_try=Decimal("0"))
    result = evaluate(buy("100"), ctx, LIMITS)
    assert failed_rules(result) == {"sembol_payi"} and "hesaplanamadığı" in result.reasons[0]


# ---------------------------------------------------------------- günlük zarar
def test_daily_loss_exactly_at_limit_still_allows_buy():
    ctx = dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("-10000"))
    assert evaluate(buy("1000"), ctx, LIMITS).approved


def test_daily_loss_exceeded_rejects_new_buy():
    ctx = dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("-10000.01"))
    result = evaluate(buy("1000"), ctx, LIMITS)
    assert failed_rules(result) == {"gunluk_zarar_limiti"}
    assert "günlük zarar sınırını" in result.reasons[0] and "10.000,01 TL" in result.reasons[0]


def test_daily_loss_exceeded_still_allows_position_reducing_sell():
    ctx = dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("-50000"))
    assert evaluate(sell("1000"), ctx, LIMITS).approved


def test_daily_profit_never_counts_as_loss():
    ctx = dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("99999"))
    assert evaluate(buy("1000"), ctx, LIMITS).approved


# ---------------------------------------------------------------- acil durdurma
@pytest.mark.parametrize("intent", [buy("1"), sell("1")])
def test_user_kill_switch_blocks_buys_and_sells(intent):
    result = evaluate(intent, dataclasses.replace(CTX, user_kill_switch=True), LIMITS)
    assert not result.approved and failed_rules(result) == {"acil_durdurma_kullanici"}
    assert "acil durdurma etkin" in result.summary


@pytest.mark.parametrize("intent", [buy("1"), sell("1")])
def test_global_kill_switch_blocks_everything(intent):
    result = evaluate(intent, dataclasses.replace(CTX, global_kill_switch=True), LIMITS)
    assert failed_rules(result) == {"acil_durdurma_platform"} and "Platform genelinde" in result.summary


def test_multiple_violations_are_all_reported():
    ctx = dataclasses.replace(CTX, user_kill_switch=True, daily_realized_pnl_try=Decimal("-20000"))
    result = evaluate(buy("60000"), ctx, LIMITS)
    assert failed_rules(result) == {"acil_durdurma_kullanici", "tek_emir_limiti", "gunluk_zarar_limiti"}
    assert len(result.reasons) == 3


# ---------------------------------------------------------------- girdi doğrulama
def test_invalid_side_is_rejected():
    result = evaluate(OrderIntent("THYAO.IS", "TUT", Decimal("100")), CTX, LIMITS)
    assert not result.approved and "AL, SAT" in result.reasons[0]


@pytest.mark.parametrize("value", ["0", "-5"])
def test_non_positive_value_is_rejected(value):
    result = evaluate(buy(value), CTX, LIMITS)
    assert not result.approved and result.reasons == ["Emir tutarı sıfırdan büyük olmalıdır."]


# ---------------------------------------------------------------- toplu işlem kapısı
def test_gate_passes_clean_context():
    result = evaluate_gate(CTX, LIMITS)
    assert result.approved and {c["rule"] for c in result.checks} == {
        "acil_durdurma_platform", "acil_durdurma_kullanici", "gunluk_zarar_limiti",
    }


def test_gate_blocks_on_kill_switch_and_exceeded_loss():
    assert failed_rules(evaluate_gate(dataclasses.replace(CTX, user_kill_switch=True), LIMITS)) == {"acil_durdurma_kullanici"}
    assert failed_rules(evaluate_gate(dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("-10000.01")), LIMITS)) == {
        "gunluk_zarar_limiti"
    }
    assert evaluate_gate(dataclasses.replace(CTX, daily_realized_pnl_try=Decimal("-10000")), LIMITS).approved


# ---------------------------------------------------------------- ayarlar
def test_limits_from_settings_and_as_dict(monkeypatch):
    custom = dataclasses.replace(config.settings, risk_max_order_try=Decimal("123"), risk_max_position_pct=Decimal("7"),
                                 risk_max_daily_loss_try=Decimal("45"))
    monkeypatch.setattr("backend.services.risk_engine.settings", custom)
    limits = RiskLimits.from_settings()
    assert limits == RiskLimits(Decimal("123"), Decimal("7"), Decimal("45"))
    assert limits.as_dict() == {"max_order_try": 123.0, "max_position_pct": 7.0, "max_daily_loss_try": 45.0}


def test_default_limits_are_positive():
    limits = RiskLimits.from_settings()
    assert limits.max_order_try > 0 and limits.max_position_pct > 0 and limits.max_daily_loss_try > 0
