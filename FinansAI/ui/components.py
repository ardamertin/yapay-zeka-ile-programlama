"""ui/components.py — HTML tabanlı terminal bileşenleri (KPI, şerit, rozet, devre kesici)."""
from __future__ import annotations

import html
import math

import pandas as pd
import streamlit as st

from ui.theme import BLUE, GREEN, MUTED, PURPLE, RED

TONES = {"blue": BLUE, "purple": PURPLE, "green": GREEN, "red": RED, "grey": MUTED, "amber": "#F59E0B"}


def tone_of(x: float | None, neutral: str = "blue") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)) or x == 0:
        return neutral
    return "green" if x > 0 else "red"


def kpi_html(label: str, value: str, sub: str | None = None, tone: str = "blue", sub_tone: str | None = None) -> str:
    sub_cls = {"green": "up", "red": "down"}.get(sub_tone or tone, "muted")
    sub_html = f'<div class="sub {sub_cls}">{html.escape(sub)}</div>' if sub else ""
    return (
        f'<div class="kpi" style="--accent:{TONES.get(tone, BLUE)}">'
        f'<div class="lbl">{html.escape(label)}</div><div class="val">{html.escape(value)}</div>{sub_html}</div>'
    )


def stat_grid(items: list[tuple], cols: int = 2) -> None:
    """Kart içi küçük KPI ızgarası (iç içe sütun gerektirmez)."""
    cells = "".join(kpi_html(*i) for i in items)
    st.markdown(f'<div class="sgrid" style="grid-template-columns:repeat({cols},minmax(0,1fr))">{cells}</div>',
                unsafe_allow_html=True)


def kpi_row(items: list[tuple]) -> None:
    """items: (label, value, sub, tone[, sub_tone]) demetleri."""
    cols = st.columns(len(items))
    for col, item in zip(cols, items):
        col.markdown(kpi_html(*item), unsafe_allow_html=True)


def section(title: str, tone: str = "blue", right: str | None = None) -> None:
    r = f'<span style="margin-left:auto">{right}</span>' if right else ""
    st.markdown(
        f'<div class="sec" style="--accent:{TONES.get(tone, BLUE)}"><span class="dot"></span>{html.escape(title)}{r}</div>',
        unsafe_allow_html=True,
    )


def badge(text: str, tone: str = "blue") -> str:
    return f'<span class="badge {tone}">{html.escape(text)}</span>'


ACTION_TONES = {
    "BUY": "green", "SELL": "red", "HOLD": "blue", "SKIP": "grey",
    "BLOCKED_ANOMALY": "amber", "STOP_LOSS": "red", "TAKE_PROFIT": "green",
    "PENDING": "amber", "APPROVED": "blue", "FILLED": "green", "REJECTED": "red", "CANCELLED": "grey",
}


CUR_SYMBOL = {"TRY": "₺", "USD": "$", "EUR": "€", "GBP": "£", "GBp": "p", "JPY": "¥", "HKD": "HK$",
              "CAD": "C$", "CHF": "CHF", "AUD": "A$"}


def px_decimals(x: float) -> int:
    ax = abs(x)
    return 4 if ax < 10 else 2


def fmt_px(x: float | None, currency: str = "TRY", decimals: int | None = None) -> str:
    """Para birimi simgeli fiyat/tutar: 1,234.56 ₺ · 182.40 $ · 50.7450 ₺"""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    d = px_decimals(x) if decimals is None else decimals
    return f"{x:,.{d}f} {CUR_SYMBOL.get(currency, currency)}"


def ticker_bar(snapshot: pd.DataFrame, labels: dict[str, str] | None = None, seconds_per_item: float = 4.0,
               min_items: int = 14) -> None:
    """Kayan canlı fiyat/değişim/sinyal şeridi (kesintisiz döngü için içerik tekrarlanır)."""
    if snapshot is None or snapshot.empty:
        return
    rows = snapshot.loc[[s for s in labels if s in snapshot.index]] if labels else snapshot
    items = []
    for sym, r in rows.iterrows():
        chg = r["Change_Pct"]
        cls, arrow = ("up", "▲") if chg >= 0 else ("down", "▼")
        label = (labels or {}).get(sym, sym.replace(".IS", ""))
        cur = r["Currency"] if "Currency" in r else "TRY"
        items.append(
            f'<span class="tk"><span class="sym">{html.escape(label)}</span>'
            f'<span class="px">{html.escape(fmt_px(r["Last"], cur))}</span>'
            f'<span class="{cls}">{arrow} {chg:+.2f}%</span>'
            f'<span class="sig {html.escape(r["Signal"])}">{html.escape(r["Signal"])}</span></span>'
        )
    if not items:
        return
    reps = max(1, math.ceil(min_items / len(items)))
    track = "".join(items) * reps
    dur = max(len(items) * reps * seconds_per_item, 20)
    st.markdown(
        f'<div class="ticker-wrap"><div class="ticker-track" style="--dur:{dur:.0f}s">{track}{track}</div></div>',
        unsafe_allow_html=True,
    )


def breaker_html(active: bool, text: str) -> str:
    state = "on" if active else "off"
    return f'<div class="breaker {state}"><span class="pulse"></span>{html.escape(text)}</div>'
