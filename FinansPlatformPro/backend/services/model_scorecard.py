"""Model Karnesi: geçmiş veride ölçülmüş model isabeti (backend/data/model_karnesi.json).

Dosya süreç içinde önbelleğe alınır; değişiklik zamanı değişirse yeniden okunur. Dış çağrı yapılmaz.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

NOT_READY = "Model Karnesi henüz hazırlanmadı. Ölçüm sonuçları yayımlandığında bu ekranda görünecek."
CORRUPT = "Model Karnesi dosyası okunamadı veya beklenen biçimde değil. Lütfen daha sonra tekrar deneyin."

_REQUIRED = {
    "generated_at": str,
    "data_period": dict,
    "direction_models": list,
    "strategies": list,
    "var_levels": list,
    "notes": list,
}
_ITEM_KEYS = {
    "direction_models": {"name", "label", "observations", "accuracy_pct", "ci_low", "ci_high", "naive_accuracy_pct", "verdict"},
    "strategies": {"name", "label", "median_diff_pct_points", "ci_low", "ci_high", "verdict"},
    "var_levels": {"confidence_pct", "expected_violation_pct", "observed_violation_pct", "observations", "kupiec_p",
                   "baseline_historical_violation_pct", "baseline_ewma_violation_pct", "verdict"},
}


class ScorecardError(Exception):
    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate(card: Any) -> dict[str, Any]:
    """Karnenin şemasını denetler; uymuyorsa ScorecardError (Türkçe, ayrıntı sızdırmaz)."""
    if not isinstance(card, dict):
        raise ScorecardError(CORRUPT)
    for key, kind in _REQUIRED.items():
        if not isinstance(card.get(key), kind):
            raise ScorecardError(CORRUPT)
    if not {"start", "end"} <= set(card["data_period"]):
        raise ScorecardError(CORRUPT)
    for key, fields in _ITEM_KEYS.items():
        if not all(isinstance(item, dict) and fields <= set(item) for item in card[key]):
            raise ScorecardError(CORRUPT)
    if not all(isinstance(n, str) for n in card["notes"]):
        raise ScorecardError(CORRUPT)
    return card


_lock = threading.Lock()
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def load_scorecard(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        raise ScorecardError(NOT_READY) from None
    key = str(p.resolve())
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    try:
        card = validate(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ScorecardError(CORRUPT) from None
    with _lock:
        _cache[key] = (mtime, card)
    return card


def clear_cache() -> None:
    with _lock:
        _cache.clear()
