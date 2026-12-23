import dataclasses
import json
import os

import pytest

from backend import main
from backend.services import model_scorecard as ms
from backend.tests.test_api import NO_AUTH, client  # noqa: F401 — fixture yeniden kullanımı

CARD = {
    "generated_at": "2026-12-14",
    "data_period": {"start": "2024-12-10", "end": "2026-12-12"},
    "direction_models": [{"name": "forecast", "label": "Fiyat yönü modeli", "observations": 100, "accuracy_pct": 49.9,
                          "ci_low": 48.5, "ci_high": 51.3, "naive_accuracy_pct": 50.3, "verdict": "Ayırt edilemez"}],
    "strategies": [{"name": "ema_bollinger", "label": "EMA", "median_diff_pct_points": -19.2, "ci_low": -59.6,
                    "ci_high": 15.9, "verdict": "Al-tut'tan ayırt edilemez"}],
    "var_levels": [],
    "notes": ["Örneklem küçüktür."],
}


@pytest.fixture
def card_file(tmp_path, monkeypatch):
    path = tmp_path / "model_karnesi.json"
    path.write_text(json.dumps(CARD, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, model_scorecard_path=str(path)))
    ms.clear_cache()
    yield path
    ms.clear_cache()


def test_returns_file_as_is_with_disclaimer(client, card_file):
    r = client.get("/api/v1/model-karnesi")
    assert r.status_code == 200
    body = r.json()
    assert {k: v for k, v in body.items() if k != "disclaimer"} == CARD
    assert "yatırım tavsiyesi değildir" in body["disclaimer"]


def test_requires_login(client, card_file):
    assert client.get("/api/v1/model-karnesi", headers=NO_AUTH).status_code == 401


def test_missing_file_gives_turkish_error(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "settings", dataclasses.replace(main.settings, model_scorecard_path=str(tmp_path / "yok.json")))
    ms.clear_cache()
    r = client.get("/api/v1/model-karnesi")
    assert r.status_code == 503 and r.json()["detail"] == ms.NOT_READY


@pytest.mark.parametrize("content", ["{bozuk json", "[]", json.dumps({**CARD, "notes": "tek metin"}),
                                     json.dumps({k: v for k, v in CARD.items() if k != "var_levels"}),
                                     json.dumps({**CARD, "strategies": [{"name": "eksik"}]}),
                                     json.dumps({**CARD, "var_levels": [{"confidence_pct": 95, "verdict": "Hedefe uygun"}]}),
                                     json.dumps({**CARD, "data_period": {"start": "2024-01-01"}})])
def test_corrupt_or_wrong_schema_gives_turkish_error(client, card_file, content):
    card_file.write_text(content, encoding="utf-8")
    ms.clear_cache()
    r = client.get("/api/v1/model-karnesi")
    assert r.status_code == 503 and r.json()["detail"] == ms.CORRUPT


def test_cached_in_process_and_reloaded_when_file_changes(card_file, monkeypatch):
    reads = []
    original = type(card_file).read_text

    def counting(self, *a, **kw):
        reads.append(self)
        return original(self, *a, **kw)

    monkeypatch.setattr(type(card_file), "read_text", counting)
    assert ms.load_scorecard(card_file)["generated_at"] == "2026-12-14"
    ms.load_scorecard(card_file)
    assert len(reads) == 1  # ikinci çağrı önbellekten
    card_file.write_text(json.dumps({**CARD, "generated_at": "2026-12-20"}), encoding="utf-8")
    stat = card_file.stat()
    os.utime(card_file, (stat.st_atime, stat.st_mtime + 5))
    assert ms.load_scorecard(card_file)["generated_at"] == "2026-12-20"
    assert len(reads) == 2


def test_repository_scorecard_matches_schema_and_size():
    """Depodaki karne dosyası (varsa) şemaya uyar ve 30 KB'ı geçmez."""
    path = main.settings.model_scorecard_path
    if not os.path.exists(path):
        pytest.skip("karne dosyası henüz üretilmedi")
    assert os.path.getsize(path) <= 30 * 1024
    ms.clear_cache()
    card = ms.load_scorecard(path)
    assert all(v["verdict"] in {"Hedefe uygun", "Riski olduğundan az gösteriyor", "Riski olduğundan fazla gösteriyor",
                                "Veri yetersiz"} for v in card["var_levels"])
