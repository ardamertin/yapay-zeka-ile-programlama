"""Küresel terminali besleyen yardımcılar: anlık görüntü, ısı haritası rengi, gizli anahtar yükleyici."""
import os

import numpy as np

from core.data_loader import TROY_OUNCE_GRAMS
from core.global_assets import fetch_global_snapshot, list_assets
from ui.charts import change_color, global_heatmap
from ui.components import fmt_px
from ui.config import SECRET_KEYS, load_secrets


def test_global_snapshot_covers_universe_and_gram_gold():
    snap, src = fetch_global_snapshot(force_synthetic=True)
    assert src == "synthetic" and len(snap) == len(list_assets())
    assert set(snap["Signal"]) <= {"AL", "SAT", "NÖTR"} and snap["Last"].gt(0).all()
    assert snap.loc["GRAM-ALTIN", "Currency"] == "TRY" and snap.loc["NVDA", "Currency"] == "USD"
    expected = snap.loc["GC=F", "Last"] * snap.loc["USDTRY=X", "Last"] / TROY_OUNCE_GRAMS
    assert np.isclose(snap.loc["GRAM-ALTIN", "Last"], expected, rtol=1e-9)
    strip, _ = fetch_global_snapshot(["XU100.IS", "NVDA", "GRAM-ALTIN", "BTC-USD"], force_synthetic=True)
    assert list(strip.index) == ["XU100.IS", "NVDA", "GRAM-ALTIN", "BTC-USD"]


def test_heatmap_and_colors():
    snap, _ = fetch_global_snapshot(force_synthetic=True)
    fig = global_heatmap(snap)
    n_cat = snap["Category"].nunique()
    assert len(fig.data[0].ids) == 1 + n_cat + len(snap)
    assert change_color(5.0) == "#10b981" and change_color(-5.0) == "#ef4444" and change_color(0.0) == "#1e293b"
    assert change_color(float("nan")) == "#1E293B"
    assert fmt_px(5.0745, "TRY") == "5.0745 ₺" and fmt_px(50.745, "TRY", 4) == "50.7450 ₺" and fmt_px(95_000, "USD") == "95,000.00 $"


def test_load_secrets_prefers_env_then_dotenv_then_st_secrets(tmp_path, monkeypatch):
    for k in SECRET_KEYS:
        monkeypatch.delenv(k, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=lokal-anahtar\n", encoding="utf-8")
    cloud = {"GEMINI_API_KEY": "bulut-anahtar", "GEMINI_MODEL": "gemini-test", "MIDAS_WEBHOOK_URL": ""}

    sources = load_secrets(secrets=cloud, env_file=env_file)
    assert os.environ["GEMINI_API_KEY"] == "lokal-anahtar" and sources["GEMINI_API_KEY"] == "dotenv"
    assert os.environ["GEMINI_MODEL"] == "gemini-test" and sources["GEMINI_MODEL"] == "secrets"
    assert "MIDAS_WEBHOOK_URL" not in sources            # boş değer yazılmaz

    monkeypatch.delenv("GEMINI_API_KEY")
    sources = load_secrets(secrets=cloud, env_file=tmp_path / "yok.env")   # bulut: .env yok
    assert os.environ["GEMINI_API_KEY"] == "bulut-anahtar" and sources["GEMINI_API_KEY"] == "secrets"
    assert load_secrets(secrets={}, env_file=tmp_path / "yok.env")["GEMINI_API_KEY"] == "env"
