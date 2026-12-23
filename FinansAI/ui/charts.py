"""ui/charts.py — Terminal Plotly grafikleri (koyu tema)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from ui.theme import AMBER, BLUE, BORDER, GREEN, MUTED, PURPLE, RED, TEXT, style_fig

WEEKEND = [dict(bounds=["sat", "mon"])]


def _rgba(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


# --------------------------------------------------------------------------- #
# Sekme 1 — ana terminal grafiği
# --------------------------------------------------------------------------- #
def terminal_chart(df: pd.DataFrame, anomaly: pd.DataFrame | None = None, view_days: int = 180,
                   height: int = 760) -> go.Figure:
    """Mum + EMA 9/21 + Bollinger + Hacim + RSI + Isolation Forest anomali pinleri."""
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.025,
                        row_heights=[0.64, 0.16, 0.20])

    fig.add_trace(go.Scatter(x=df.index, y=df["BB_Upper"], line=dict(color=_rgba(PURPLE, 0.45), width=1),
                             name="BB Üst", hoverinfo="skip", showlegend=False), 1, 1)
    fig.add_trace(go.Scatter(x=df.index, y=df["BB_Lower"], line=dict(color=_rgba(PURPLE, 0.45), width=1),
                             fill="tonexty", fillcolor=_rgba(PURPLE, 0.06), name="Bollinger (20,2)",
                             hoverinfo="skip"), 1, 1)
    fig.add_trace(go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name="Fiyat",
        increasing=dict(line=dict(color=GREEN, width=1), fillcolor=GREEN),
        decreasing=dict(line=dict(color=RED, width=1), fillcolor=RED),
    ), 1, 1)
    if "EMA_9" in df:
        fig.add_trace(go.Scatter(x=df.index, y=df["EMA_9"], line=dict(color=BLUE, width=1.6), name="EMA 9"), 1, 1)
    if "EMA_21" in df:
        fig.add_trace(go.Scatter(x=df.index, y=df["EMA_21"], line=dict(color=AMBER, width=1.6), name="EMA 21"), 1, 1)

    if anomaly is not None and "Is_Anomaly" in anomaly:
        a = anomaly[anomaly["Is_Anomaly"]]
        if len(a):
            y = df.loc[a.index, "High"] * 1.025
            fig.add_trace(go.Scatter(
                x=a.index, y=y, mode="markers", name="IF Anomali",
                marker=dict(symbol="triangle-down", color=RED, size=9 + 10 * a["Anomaly_Score"].fillna(0),
                            line=dict(color="#FFFFFF", width=1)),
                customdata=np.stack([a["Anomaly_Score"].fillna(0), a["Anomaly_Type"].astype(str)], axis=1),
                hovertemplate="⚠ Anomali · skor %{customdata[0]:.2f}<br>%{customdata[1]}<extra></extra>",
            ), 1, 1)

    has_volume = bool((df["Volume"] > 0).mean() >= 0.5)
    if has_volume:
        vol_colors = np.where(df["Close"] >= df["Open"], _rgba(GREEN, 0.55), _rgba(RED, 0.55))
        fig.add_trace(go.Bar(x=df.index, y=df["Volume"], marker_color=vol_colors, name="Hacim", showlegend=False), 2, 1)
        fig.add_trace(go.Scatter(x=df.index, y=df["Volume"].rolling(20).mean(), line=dict(color=MUTED, width=1),
                                 name="Hacim Ort.(20)", showlegend=False), 2, 1)
    else:  # döviz/endeks: yfinance hacim yayınlamaz
        fig.add_annotation(text="Bu varlık için hacim verisi yayınlanmıyor", xref="x2 domain", yref="y2 domain",
                           x=0.5, y=0.5, showarrow=False, font=dict(color=MUTED, size=11))

    fig.add_trace(go.Scatter(x=df.index, y=df["RSI"], line=dict(color=PURPLE, width=1.4), name="RSI 14",
                             showlegend=False), 3, 1)
    fig.add_hrect(y0=30, y1=70, fillcolor=_rgba(PURPLE, 0.05), line_width=0, row=3, col=1)
    for lvl, c in ((70, RED), (30, GREEN)):
        fig.add_hline(y=lvl, line=dict(color=_rgba(c, 0.6), dash="dot", width=1), row=3, col=1)

    style_fig(fig, height=height)
    fig.update_layout(xaxis_rangeslider_visible=False, bargap=0.15)
    fig.update_xaxes(rangebreaks=WEEKEND)
    if len(df) > view_days:
        fig.update_xaxes(range=[df.index[-view_days], df.index[-1] + pd.Timedelta(days=3)])
        recent = df.iloc[-view_days:]
        lo, hi = recent["Low"].min(), recent["High"].max()
        pad = (hi - lo) * 0.08
        fig.update_yaxes(range=[lo - pad, hi + pad * 1.6], row=1, col=1)
        fig.update_yaxes(range=[0, max(recent["Volume"].max(), 1) * 1.1], row=2, col=1)
    fig.update_yaxes(range=[0, 100], row=3, col=1, tickvals=[30, 50, 70])
    fig.update_yaxes(title_text="Fiyat", row=1, col=1, title_font=dict(size=10))
    fig.update_yaxes(title_text="Hacim", row=2, col=1, title_font=dict(size=10))
    fig.update_yaxes(title_text="RSI", row=3, col=1, title_font=dict(size=10))
    return fig


def forecast_mini_chart(df: pd.DataFrame, fc, lookback: int = 45, height: int = 300) -> go.Figure:
    hist = df["Close"].tail(lookback)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist.index, y=hist, line=dict(color=TEXT, width=1.6), name="Kapanış"))
    val = fc.validation.loc[fc.validation.index >= hist.index[0]]
    fig.add_trace(go.Scatter(x=val.index, y=val["Hybrid"], line=dict(color=PURPLE, width=1, dash="dot"),
                             name="Hibrit (doğrulama)"))
    x0, y0 = [fc.last_date], [fc.last_close]
    for col, color, w, dash in (("XGBoost", AMBER, 1.2, "dash"), ("LSTM", GREEN, 1.2, "dash"), ("Hybrid", BLUE, 2.6, "solid")):
        s = fc.forecast[col]
        if s.notna().all():
            fig.add_trace(go.Scatter(x=x0 + list(s.index), y=y0 + list(s), mode="lines",
                                     line=dict(color=color, width=w, dash=dash),
                                     name="Hibrit" if col == "Hybrid" else col))
    fig.add_vrect(x0=fc.last_date, x1=fc.forecast.index[-1], fillcolor=_rgba(BLUE, 0.05), line_width=0)
    style_fig(fig, height=height)
    fig.update_xaxes(rangebreaks=WEEKEND)
    return fig


def mc_cone_chart(close: pd.Series, mc, lookback: int = 45, n_paths: int = 60, height: int = 300) -> go.Figure:
    """Monte Carlo senaryo konisi: P5–P95 ve P25–P75 bantları, medyan ve örnek yollar."""
    hist = close.tail(lookback)
    p = mc.percentiles
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist.index, y=hist, line=dict(color=TEXT, width=1.6), name="Kapanış"))
    idx = np.linspace(0, mc.paths.shape[0] - 1, min(n_paths, mc.paths.shape[0])).astype(int)
    for i in idx:
        fig.add_trace(go.Scatter(x=mc.dates, y=mc.paths[i], line=dict(color=_rgba(BLUE, 0.07), width=1),
                                 showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=p.index, y=p["P95"], line=dict(color=_rgba(GREEN, 0.8), width=1), name="P95"))
    fig.add_trace(go.Scatter(x=p.index, y=p["P5"], line=dict(color=_rgba(RED, 0.8), width=1), name="P5",
                             fill="tonexty", fillcolor=_rgba(PURPLE, 0.10)))
    fig.add_trace(go.Scatter(x=p.index, y=p["P75"], line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=p.index, y=p["P25"], line=dict(width=0), fill="tonexty",
                             fillcolor=_rgba(PURPLE, 0.22), name="P25–P75"))
    fig.add_trace(go.Scatter(x=p.index, y=p["P50"], line=dict(color=PURPLE, width=2.4), name="Medyan"))
    style_fig(fig, height=height)
    fig.update_xaxes(rangebreaks=WEEKEND)
    return fig


def anomaly_gauge(score: float, threshold: float | None = None, height: int = 190) -> go.Figure:
    score = 0.0 if score is None or np.isnan(score) else float(score)
    color = RED if threshold is not None and score >= threshold else (AMBER if score >= 0.5 else GREEN)
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=score,
        number=dict(valueformat=".2f", font=dict(color=TEXT, size=30)),
        gauge=dict(
            axis=dict(range=[0, 1], tickcolor=MUTED, tickfont=dict(size=9)),
            bar=dict(color=color, thickness=0.28), bgcolor="rgba(0,0,0,0)", borderwidth=0,
            steps=[dict(range=[0, 0.5], color=_rgba(GREEN, 0.10)), dict(range=[0.5, 0.75], color=_rgba(AMBER, 0.12)),
                   dict(range=[0.75, 1], color=_rgba(RED, 0.14))],
            threshold=dict(line=dict(color=RED, width=2), value=threshold) if threshold is not None else None,
        ),
    ))
    style_fig(fig, height=height, legend=False)
    fig.update_layout(margin=dict(l=18, r=18, t=10, b=0))
    return fig


def anomaly_score_strip(anomaly: pd.DataFrame, days: int = 60, height: int = 120) -> go.Figure:
    a = anomaly.tail(days)
    colors = np.where(a["Is_Anomaly"], RED, _rgba(BLUE, 0.55))
    fig = go.Figure(go.Bar(x=a.index, y=a["Anomaly_Score"], marker_color=colors, name="Skor"))
    style_fig(fig, height=height, legend=False)
    fig.update_layout(margin=dict(l=4, r=4, t=4, b=4))
    fig.update_yaxes(range=[0, 1], showticklabels=False)
    fig.update_xaxes(showticklabels=False, rangebreaks=WEEKEND)
    return fig


# --------------------------------------------------------------------------- #
# Sekme 2 — portföy
# --------------------------------------------------------------------------- #
def allocation_donut(positions: pd.DataFrame, cash: float, height: int = 300) -> go.Figure:
    labels = ["Nakit"] + [t.replace(".IS", "") for t in positions.get("ticker", [])]
    values = [cash] + list(positions.get("market_value", []))
    palette = [MUTED, BLUE, PURPLE, GREEN, AMBER, "#06B6D4", "#EC4899", "#84CC16", RED]
    fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.62, sort=False,
                           marker=dict(colors=palette[: len(labels)], line=dict(color="#070B14", width=2)),
                           textinfo="percent", hovertemplate="%{label}: %{value:,.0f} TL<extra></extra>"))
    style_fig(fig, height=height)
    fig.update_layout(legend=dict(orientation="v", x=1, y=0.5), margin=dict(l=0, r=0, t=10, b=10))
    return fig


def cash_history_chart(trades: pd.DataFrame, initial: float, height: int = 300) -> go.Figure:
    t = trades.sort_values("timestamp")
    x = pd.to_datetime(t["timestamp"])
    realized = t["realized_pnl"].fillna(0).cumsum()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=initial + realized, mode="lines+markers", line=dict(color=BLUE, width=2, shape="hv"),
                             fill="tozeroy", fillcolor=_rgba(BLUE, 0.08), name="Gerçekleşen özsermaye"))
    fig.add_hline(y=initial, line=dict(color=MUTED, dash="dot", width=1))
    style_fig(fig, height=height, legend=False)
    lo, hi = (initial + realized).min(), (initial + realized).max()
    pad = max((hi - lo) * 0.2, initial * 0.005)
    fig.update_yaxes(range=[min(lo, initial) - pad, max(hi, initial) + pad])
    return fig


# --------------------------------------------------------------------------- #
# Sekme 3 — backtest
# --------------------------------------------------------------------------- #
def equity_curve_chart(bt, height: int = 520) -> go.Figure:
    eq, bench = bt.equity_curve, bt.benchmark_curve
    dd = eq / eq.cummax() - 1
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.72, 0.28], vertical_spacing=0.04)
    fig.add_trace(go.Scatter(x=bench.index, y=bench, line=dict(color=MUTED, width=1.3, dash="dot"),
                             name="Al-Tut"), 1, 1)
    fig.add_trace(go.Scatter(x=eq.index, y=eq, line=dict(color=BLUE, width=2.4), name="Hibrit AI + IF Strateji",
                             fill="tonexty", fillcolor=_rgba(BLUE, 0.06)), 1, 1)
    if not bt.trades.empty:
        tr = bt.trades
        win = tr["PnL"] > 0
        for mask, color, name in ((win, GREEN, "Kârlı çıkış"), (~win, RED, "Zararlı çıkış")):
            sub = tr[mask]
            if len(sub):
                fig.add_trace(go.Scatter(
                    x=sub["Exit_Date"], y=eq.reindex(pd.to_datetime(sub["Exit_Date"])).values, mode="markers",
                    marker=dict(color=color, size=7, line=dict(color="#070B14", width=1)), name=name,
                    customdata=np.stack([sub["Return_Pct"], sub["Exit_Reason"].astype(str)], axis=1),
                    hovertemplate="%{customdata[1]} · %{customdata[0]:+.2f}%<extra></extra>",
                ), 1, 1)
    fig.add_hline(y=bt.equity_curve.iloc[0], line=dict(color=BORDER, width=1), row=1, col=1)
    fig.add_trace(go.Scatter(x=dd.index, y=dd * 100, line=dict(color=RED, width=1.2), fill="tozeroy",
                             fillcolor=_rgba(RED, 0.15), name="Düşüş (%)", showlegend=False), 2, 1)
    style_fig(fig, height=height)
    fig.update_xaxes(rangebreaks=WEEKEND)
    fig.update_yaxes(title_text="TL", row=1, col=1, title_font=dict(size=10))
    fig.update_yaxes(title_text="DD %", row=2, col=1, title_font=dict(size=10))
    return fig


def trade_return_bars(trades: pd.DataFrame, height: int = 260) -> go.Figure:
    colors = np.where(trades["PnL"] > 0, GREEN, RED)
    fig = go.Figure(go.Bar(x=list(range(1, len(trades) + 1)), y=trades["Return_Pct"], marker_color=colors,
                           customdata=trades["Exit_Reason"], hovertemplate="#%{x} · %{y:+.2f}% · %{customdata}<extra></extra>"))
    style_fig(fig, height=height, legend=False)
    fig.update_xaxes(title_text="İşlem #", title_font=dict(size=10))
    fig.update_yaxes(title_text="Getiri %", title_font=dict(size=10))
    return fig


# --------------------------------------------------------------------------- #
# Küresel ısı haritası, lig, varlık dağılımı
# --------------------------------------------------------------------------- #
def _lerp_hex(c1: str, c2: str, t: float) -> str:
    a = [int(c1.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    b = [int(c2.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def change_color(chg: float, cap: float = 3.0) -> str:
    """Finviz tarzı ıraksak renk: −cap% mercan kırmızısı → 0 koyu lacivert → +cap% zümrüt yeşili."""
    if chg is None or not np.isfinite(chg):
        return "#1E293B"
    t = float(np.clip(chg / cap, -1, 1))
    neutral = "#1E293B"
    return _lerp_hex(neutral, GREEN, t) if t >= 0 else _lerp_hex(neutral, RED, -t)


def global_heatmap(snapshot: pd.DataFrame, height: int = 600, cap: float = 3.0) -> go.Figure:
    """Kategori → varlık hiyerarşili, günlük % değişime göre renklenen ısı haritası (eşit kutu boyutu)."""
    snap = snapshot.reset_index()
    root = "Küresel Piyasa"
    ids, labels, parents, values, colors, texts, hovers = [root], [root], [""], [len(snap)], ["#070B14"], [""], [""]
    for cat, grp in snap.groupby("Category", sort=False):
        avg = grp["Change_Pct"].mean()
        ids.append(cat)
        labels.append(f"{cat}  ·  ort. {avg:+.2f}%")
        parents.append(root)
        values.append(len(grp))
        colors.append("#0F1626")
        texts.append("")
        hovers.append(f"{cat}<br>Ortalama değişim: {avg:+.2f}%<br>{len(grp)} varlık")
        for r in grp.itertuples():
            sym = r.Symbol.replace(".IS", "").replace("^", "")
            ids.append(f"{cat}/{r.Symbol}")
            labels.append(sym)
            parents.append(cat)
            values.append(1)
            colors.append(change_color(r.Change_Pct, cap))
            texts.append(f"<b>{sym}</b><br>{r.Change_Pct:+.2f}%")
            hovers.append(f"<b>{r.Name}</b> ({r.Symbol})<br>Son: {r.Last:,.4g} {r.Currency}<br>"
                          f"Değişim: {r.Change_Pct:+.2f}%<br>RSI: {r.RSI:.1f} · Sinyal: {r.Signal}")
    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=parents, values=values, branchvalues="total",
        marker=dict(colors=colors, line=dict(color="#070B14", width=2)),
        text=texts, texttemplate="%{text}", textfont=dict(color="#FFFFFF", size=13),
        hovertext=hovers, hovertemplate="%{hovertext}<extra></extra>",
        tiling=dict(pad=3), pathbar=dict(visible=False), maxdepth=3, root=dict(color="#070B14"),
    ))
    style_fig(fig, height=height, legend=False)
    fig.update_layout(margin=dict(l=0, r=0, t=4, b=0))
    return fig


def leaderboard_chart(board: pd.DataFrame, current_user: str | None = None, height: int = 320) -> go.Figure:
    b = board.sort_values("net_worth_tl")
    colors = [BLUE if u == current_user else _rgba(PURPLE, 0.75) for u in b["username"]]
    fig = go.Figure(go.Bar(
        x=b["net_worth_tl"], y=b["username"], orientation="h", marker_color=colors,
        customdata=np.stack([b["return_pct"], b["net_worth_usd"]], axis=1),
        text=[f"{v:,.0f} ₺" for v in b["net_worth_tl"]], textposition="auto",
        hovertemplate="%{y}<br>%{x:,.0f} ₺ · %{customdata[1]:,.0f} $<br>Getiri %{customdata[0]:+.2f}%<extra></extra>",
    ))
    style_fig(fig, height=max(height, 60 * len(b) + 60), legend=False)
    fig.update_yaxes(side="left")
    fig.update_xaxes(title_text="Net varlık (TL)", title_font=dict(size=10))
    return fig


def allocation_pie(labels: list[str], values: list[float], height: int = 300) -> go.Figure:
    palette = [MUTED, "#06B6D4", BLUE, PURPLE, GREEN, AMBER, "#EC4899", "#84CC16", RED, "#F97316"]
    fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.62, sort=False,
                           marker=dict(colors=(palette * 3)[: len(labels)], line=dict(color="#070B14", width=2)),
                           textinfo="percent", hovertemplate="%{label}: %{value:,.0f} ₺<extra></extra>"))
    style_fig(fig, height=height)
    fig.update_layout(legend=dict(orientation="v", x=1, y=0.5), margin=dict(l=0, r=0, t=10, b=10))
    return fig
