"""
ui/config.py — Lokal `.env` ve Streamlit Cloud `st.secrets` çift uyumlu anahtar yükleme.

Öncelik: 1) mevcut ortam değişkeni  2) proje kökündeki `.env`  3) `st.secrets` (bulut).
Bulunan değerler `os.environ`'a yazılır; böylece `core/` modülleri Streamlit'ten bağımsız kalır
ve yalnızca `os.getenv` kullanır.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SECRET_KEYS = ("GEMINI_API_KEY", "GEMINI_MODEL", "MIDAS_WEBHOOK_URL")


def _streamlit_secrets() -> Mapping:
    """`st.secrets`; secrets.toml yoksa boş sözlük (Streamlit hata fırlatmasın)."""
    try:
        import streamlit as st

        return {k: st.secrets[k] for k in SECRET_KEYS if k in st.secrets}
    except Exception:
        return {}


def load_secrets(secrets: Mapping | None = None, env_file: Path | None = None) -> dict[str, str]:
    """
    Anahtarları yükler ve hangi kaynaktan geldiklerini döner: {anahtar: "env" | "dotenv" | "secrets"}.
    `secrets` testlerde `st.secrets` yerine verilebilir.
    """
    sources: dict[str, str] = {k: "env" for k in SECRET_KEYS if os.getenv(k)}
    path = env_file or PROJECT_ROOT / ".env"
    try:
        from dotenv import dotenv_values

        for k, v in dotenv_values(path).items():
            if k in SECRET_KEYS and v and not os.getenv(k):
                os.environ[k] = v
                sources[k] = "dotenv"
    except ImportError:  # pragma: no cover
        pass
    cloud = _streamlit_secrets() if secrets is None else secrets
    for k in SECRET_KEYS:
        if not os.getenv(k) and k in cloud and cloud[k]:
            os.environ[k] = str(cloud[k])
            sources[k] = "secrets"
    return sources
