"""
core/position_sizing.py
Hibrit AI beklentisi ve Monte Carlo VaR'a dayalı pozisyon boyutlandırma.
Backtest motoru ve sanal portföy (paper trader) aynı kuralı kullanır; böylece
geçmiş simülasyon ile canlı/sanal işlem davranışı tutarlı kalır.

    sinyal_gücü = clip(r̂ / (k · σ), 0, 1)          r̂: beklenen günlük log getiri
    var_limiti  = risk_bütçesi / VaR                 VaR: ufuk sonu %95 kayıp oranı
    oran        = min(maks_oran, var_limiti) · sinyal_gücü
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DEFAULT_RISK_BUDGET = 0.02      # VaR senaryosunda özsermayenin en fazla %2'si risk altında
DEFAULT_MAX_FRACTION = 0.25     # tek pozisyon özsermayenin en fazla %25'i
DEFAULT_SIGNAL_SCALE = 0.25     # r̂ = 0.25σ olduğunda sinyal gücü tam (1.0) kabul edilir


@dataclass
class SizingDecision:
    fraction: float             # özsermayenin pozisyona ayrılacak oranı (0-1)
    signal_strength: float      # 0-1
    var_cap: float              # VaR kaynaklı üst sınır
    reason: str


def compute_position_fraction(
    expected_return: float,
    sigma_daily: float,
    var: float,
    risk_budget: float = DEFAULT_RISK_BUDGET,
    max_fraction: float = DEFAULT_MAX_FRACTION,
    signal_scale: float = DEFAULT_SIGNAL_SCALE,
    min_edge: float = 0.0,
) -> SizingDecision:
    """Beklenen getiri ve VaR'a göre özsermaye oranını hesaplar (negatif/zayıf sinyalde 0)."""
    if not np.isfinite(expected_return) or expected_return <= min_edge:
        return SizingDecision(0.0, 0.0, 0.0, "Beklenen getiri eşiğin altında")
    sigma = max(float(sigma_daily), 1e-6) if np.isfinite(sigma_daily) else 1e-2
    strength = float(np.clip(expected_return / (signal_scale * sigma), 0.0, 1.0))
    var = float(var) if np.isfinite(var) else np.inf
    var_cap = float(risk_budget / var) if var > 1e-6 else max_fraction
    fraction = float(min(max_fraction, var_cap) * strength)
    reason = (
        f"Sinyal gücü {strength:.2f} · min(maks %{max_fraction * 100:.0f}, "
        f"VaR limiti %{min(var_cap, 9.99) * 100:.1f}) → %{fraction * 100:.1f}"
    )
    return SizingDecision(fraction, strength, var_cap, reason)
