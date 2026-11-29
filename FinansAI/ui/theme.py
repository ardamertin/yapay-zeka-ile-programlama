"""ui/theme.py — Terminal görsel kimliği: renk paleti, global CSS ve Plotly koyu teması."""
from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

BG = "#070B14"          # derin gece siyahı
CARD = "#0F1626"        # cam kart zemini
PANEL = "#0B1220"       # grafik çizim alanı
BORDER = "#1E293B"      # ince neon kenarlık
BLUE = "#3B82F6"        # elektrik mavisi
PURPLE = "#8B5CF6"      # mor
GREEN = "#10B981"       # zümrüt yeşili
RED = "#EF4444"         # mercan kırmızısı
AMBER = "#F59E0B"
TEXT = "#E2E8F0"
MUTED = "#94A3B8"
GRID = "rgba(30,41,59,0.65)"

FONT = "Inter, 'Segoe UI', system-ui, sans-serif"
MONO = "'JetBrains Mono', 'Cascadia Code', Consolas, monospace"

_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');

html, body, .stApp {{ font-family: {FONT}; }}
.stApp {{
  background:
    radial-gradient(1200px 600px at 10% -10%, rgba(59,130,246,0.10), transparent 60%),
    radial-gradient(900px 500px at 100% 0%, rgba(139,92,246,0.10), transparent 55%),
    {BG};
}}
header[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 1.2rem; padding-bottom: 3rem; max-width: 1680px; }}
section[data-testid="stSidebar"] {{ background: linear-gradient(180deg, #0B1220, {BG}); border-right: 1px solid {BORDER}; }}

/* ---------- Cam kartlar (st.container(key="card_*")) ---------- */
div[class*="st-key-card"] {{
  background: linear-gradient(180deg, rgba(15,22,38,0.92), rgba(11,18,32,0.88));
  border: 1px solid {BORDER};
  border-radius: 14px;
  padding: 16px 18px 14px;
  box-shadow: 0 0 0 1px rgba(59,130,246,0.04), 0 10px 30px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.03);
  backdrop-filter: blur(10px);
}}
div[class*="st-key-card"]:hover {{ border-color: rgba(59,130,246,0.45); }}

/* ---------- KPI kutuları ---------- */
.kpi {{
  background: linear-gradient(180deg, rgba(15,22,38,0.95), rgba(11,18,32,0.9));
  border: 1px solid {BORDER}; border-radius: 12px; padding: 12px 14px; height: 100%;
  position: relative; overflow: hidden;
}}
.kpi::before {{ content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px; background: var(--accent, {BLUE}); box-shadow: 0 0 12px var(--accent, {BLUE}); }}
.kpi .lbl {{ color: {MUTED}; font-size: 0.72rem; letter-spacing: .06em; text-transform: uppercase; }}
.kpi .val {{ color: {TEXT}; font-family: {MONO}; font-size: 1.35rem; font-weight: 600; margin-top: 2px; white-space: nowrap; }}
.kpi .sub {{ font-family: {MONO}; font-size: 0.78rem; margin-top: 2px; }}

.sgrid {{ display: grid; gap: 8px; margin: 4px 0 10px; }}
.sgrid .kpi {{ padding: 9px 11px; }}
.sgrid .kpi .val {{ font-size: 1.02rem; }}
.sgrid .kpi .lbl {{ font-size: .64rem; }}

.up {{ color: {GREEN}; }} .down {{ color: {RED}; }} .muted {{ color: {MUTED}; }}

/* ---------- Başlıklar / rozetler ---------- */
.term-title {{ font-size: 1.55rem; font-weight: 700; letter-spacing: .02em; color: {TEXT}; }}
.term-title .accent {{ background: linear-gradient(90deg, {BLUE}, {PURPLE}); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }}
.term-sub {{ color: {MUTED}; font-size: .82rem; }}
.sec {{ color: {TEXT}; font-weight: 600; font-size: .95rem; letter-spacing: .03em; margin: 0 0 6px; display: flex; align-items: center; gap: 8px; }}
.sec .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--accent, {BLUE}); box-shadow: 0 0 10px var(--accent, {BLUE}); }}
.badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: .72rem; font-weight: 600;
  font-family: {MONO}; border: 1px solid currentColor; background: rgba(255,255,255,0.03); }}
.badge.green {{ color: {GREEN}; }} .badge.red {{ color: {RED}; }} .badge.blue {{ color: {BLUE}; }}
.badge.purple {{ color: {PURPLE}; }} .badge.amber {{ color: {AMBER}; }} .badge.grey {{ color: {MUTED}; }}

/* ---------- Kayan BIST 30 şeridi ---------- */
.ticker-wrap {{ overflow: hidden; white-space: nowrap; border: 1px solid {BORDER}; border-radius: 10px;
  background: rgba(11,18,32,0.9); padding: 7px 0; margin: 6px 0 14px; position: relative;
  mask-image: linear-gradient(90deg, transparent, #000 4%, #000 96%, transparent); }}
.ticker-track {{ display: inline-block; animation: tickerScroll var(--dur, 90s) linear infinite; }}
.ticker-wrap:hover .ticker-track {{ animation-play-state: paused; }}
.tk {{ display: inline-flex; align-items: center; gap: 7px; padding: 0 18px; font-family: {MONO}; font-size: .82rem;
  border-right: 1px solid {BORDER}; }}
.tk .sym {{ color: {TEXT}; font-weight: 600; }} .tk .px {{ color: #CBD5E1; }}
.sig {{ font-size: .66rem; padding: 1px 6px; border-radius: 4px; font-weight: 700; }}
.sig.AL {{ background: rgba(16,185,129,.15); color: {GREEN}; }}
.sig.SAT {{ background: rgba(239,68,68,.15); color: {RED}; }}
.sig.NÖTR {{ background: rgba(148,163,184,.12); color: {MUTED}; }}
@keyframes tickerScroll {{ from {{ transform: translateX(0); }} to {{ transform: translateX(-50%); }} }}

/* ---------- Devre kesici ---------- */
.breaker {{ border-radius: 10px; padding: 10px 12px; font-weight: 600; font-size: .88rem; display: flex; gap: 10px; align-items: center; }}
.breaker.on {{ background: rgba(239,68,68,.10); border: 1px solid rgba(239,68,68,.55); color: {RED}; box-shadow: 0 0 18px rgba(239,68,68,.18); }}
.breaker.off {{ background: rgba(16,185,129,.08); border: 1px solid rgba(16,185,129,.45); color: {GREEN}; }}
.pulse {{ width: 10px; height: 10px; border-radius: 50%; background: currentColor; animation: pulse 1.6s infinite; }}
@keyframes pulse {{ 0% {{ box-shadow: 0 0 0 0 currentColor; }} 70% {{ box-shadow: 0 0 0 8px transparent; }} 100% {{ box-shadow: 0 0 0 0 transparent; }} }}

/* ---------- Sekmeler ---------- */
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; border-bottom: 1px solid {BORDER}; }}
.stTabs [data-baseweb="tab"] {{ background: rgba(15,22,38,0.7); border: 1px solid {BORDER}; border-bottom: none;
  border-radius: 10px 10px 0 0; padding: 8px 18px; color: {MUTED}; font-weight: 600; }}
.stTabs [aria-selected="true"] {{ color: {TEXT}; background: linear-gradient(180deg, rgba(59,130,246,0.18), rgba(15,22,38,0.9));
  border-color: rgba(59,130,246,0.6); box-shadow: 0 -2px 14px rgba(59,130,246,0.25); }}
.stTabs [data-baseweb="tab-highlight"] {{ background: {BLUE}; }}

/* ---------- Butonlar / tablolar ---------- */
.stButton > button, .stDownloadButton > button {{ border-radius: 10px; border: 1px solid {BORDER}; font-weight: 600; }}
.stButton > button[kind="primary"] {{ background: linear-gradient(90deg, {BLUE}, {PURPLE}); border: none;
  box-shadow: 0 6px 22px rgba(59,130,246,0.35); }}
.stButton > button[kind="primary"]:hover {{ filter: brightness(1.12); }}
[data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-radius: 10px; }}
[data-testid="stChatMessage"] {{ background: rgba(15,22,38,0.75); border: 1px solid {BORDER}; border-radius: 12px; }}
</style>
"""


def inject_css() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def style_fig(fig: go.Figure, height: int = 420, title: str | None = None, legend: bool = True) -> go.Figure:
    """Tüm grafiklere ortak koyu terminal görünümü uygular."""
    fig.update_layout(
        template="plotly_dark",
        height=height,
        title=dict(text=title, font=dict(size=14, color=TEXT), x=0.01, y=0.98) if title else None,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor=PANEL,
        font=dict(family=FONT, color=MUTED, size=11),
        margin=dict(l=10, r=10, t=40 if title else 14, b=10),
        hovermode="x unified",
        hoverlabel=dict(bgcolor=CARD, bordercolor=BORDER, font=dict(family=MONO, color=TEXT, size=11)),
        showlegend=legend,
        legend=dict(orientation="h", y=1.02, x=0, yanchor="bottom", bgcolor="rgba(0,0,0,0)", font=dict(size=10)),
    )
    fig.update_xaxes(gridcolor=GRID, zerolinecolor=BORDER, linecolor=BORDER, showspikes=True,
                     spikecolor=MUTED, spikethickness=1, spikedash="dot", spikemode="across")
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=BORDER, linecolor=BORDER, side="right")
    return fig
