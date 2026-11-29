"""
app.py — FinansAI Terminal: Küresel Çoklu Varlık & Çok Kullanıcılı Algoritmik Trade Platformu
Çalıştırma: streamlit run app.py   (lokal: .env · Streamlit Cloud: st.secrets)

Sol menü : Kullanıcı seçimi / yeni hesap · Çift cüzdan özeti · Anlık Döviz Bürosu (FX Swap)
Sekmeler : 1) Canlı Piyasa & AI Analiz   2) Küresel Fırsat Radarı & Isı Haritası
           3) Otonom Bot & Çift Kasa     4) Strateji Backtest Laboratuvarı
           5) Gemini AI Baş Analist & Yatırımcı Ligi
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(page_title="FinansAI Terminal", page_icon="📈", layout="wide", initial_sidebar_state="expanded")

from ui.config import load_secrets  # noqa: E402

SECRET_SOURCES = load_secrets()      # .env (lokal) veya st.secrets (bulut) → os.environ

from core.ai_analyst import GeminiAnalyst, build_context, build_portfolio_context  # noqa: E402
from core.anomaly_detector import AnomalyDetector  # noqa: E402
from core.backtester import Backtester  # noqa: E402
from core.data_loader import OHLCV, load_stock_with_indicators  # noqa: E402
from core.global_assets import (  # noqa: E402
    ASSET_UNIVERSE,
    CATEGORIES,
    CUSTOM_CATEGORY,
    AssetInfo,
    asset_info,
    category_of,
    fetch_global_snapshot,
    get_live_usdtry_with_source,
    list_assets,
    lot_step,
    quote_to_wallet_factor,
    search_assets,
)
from core.global_screener import GlobalScreener  # noqa: E402
from core.hybrid_predictor import HybridPredictor  # noqa: E402
from core.monte_carlo import MonteCarloSimulator  # noqa: E402
from execution.broker_adapter import MidasWebhookAdapter, Order, OrderStatus, OrderType  # noqa: E402
from execution.paper_trader import FX_SPREAD, PaperTrader  # noqa: E402
from ui import charts  # noqa: E402
from ui.components import (  # noqa: E402
    ACTION_TONES,
    badge,
    breaker_html,
    fmt_px,
    kpi_html,
    kpi_row,
    section,
    stat_grid,
    ticker_bar,
    tone_of,
)
from ui.theme import inject_css  # noqa: E402

inject_css()

STRIP_LABELS = {
    "XU100.IS": "BIST 100", "NVDA": "NVIDIA", "TSLA": "TESLA", "GC=F": "ONS ALTIN",
    "GRAM-ALTIN": "GRAM ALTIN", "USDTRY=X": "USD/TRY", "BTC-USD": "BITCOIN",
}
CAT_LABELS = {
    "BIST 100 Öne Çıkanlar": "🇹🇷 BIST 100", "ABD Teknoloji & Devler": "🇺🇸 ABD Devleri",
    "Küresel Endeksler": "🌐 Küresel Endeksler", "Emtia & Döviz": "🪙 Emtia & Döviz", "Kripto": "₿ Kripto",
    CUSTOM_CATEGORY: "🔎 Özel Ticker Arama",
}
SOURCE_BADGES = {
    "yfinance": ("CANLI · yfinance", "green"), "partial": ("CANLI · kısmi", "amber"),
    "cache": ("ÖNBELLEK", "blue"), "stale_cache": ("ESKİ ÖNBELLEK", "amber"), "synthetic": ("SENTETİK · çevrimdışı", "amber"),
    "live": ("canlı", "green"), "memory": ("canlı", "green"), "fallback": ("yedek kur", "amber"),
}
ACTION_LABELS = {
    "BUY": "AL", "SELL": "SAT", "HOLD": "TUT", "SKIP": "PAS", "BLOCKED_ANOMALY": "BLOK (anomali)",
    "STOP_LOSS": "STOP-LOSS", "TAKE_PROFIT": "TAKE-PROFIT",
}
DISCLAIMER = "⚠️ Eğitim amaçlı sanal işlem platformudur; gerçek emir iletmez ve yatırım tavsiyesi değildir."
ss = st.session_state


# --------------------------------------------------------------------------- #
# Önbellekli hesaplamalar
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=300, show_spinner=False)
def get_snapshot(synthetic: bool):
    syms = [a.symbol for a in list_assets()]
    return fetch_global_snapshot(syms, force_synthetic=synthetic)


@st.cache_data(ttl=60, show_spinner=False)
def get_usdtry(offline: bool):
    return get_live_usdtry_with_source(offline=offline)


@st.cache_data(ttl=3600, show_spinner=False)
def search_cached(query: str) -> list[AssetInfo]:
    return search_assets(query)


@st.cache_data(ttl=900, show_spinner=False)
def get_data(symbol: str, period: str, synthetic: bool):
    return load_stock_with_indicators(symbol, period, force_synthetic=synthetic)


@st.cache_data(ttl=900, show_spinner=False)
def get_anomaly(symbol: str, period: str, synthetic: bool, contamination: float):
    df, _ = get_data(symbol, period, synthetic)
    det = AnomalyDetector(contamination=contamination)
    return det.fit_predict(df), det.summary()


@st.cache_data(ttl=900, show_spinner=False)
def get_forecast(symbol: str, period: str, synthetic: bool, horizon: int, epochs: int, use_lstm: bool):
    df, _ = get_data(symbol, period, synthetic)
    return HybridPredictor(horizon=horizon, use_lstm=use_lstm, lstm_params={"epochs": epochs}).fit_predict(df)


@st.cache_data(ttl=900, show_spinner=False)
def get_mc(symbol: str, period: str, synthetic: bool, horizon: int, epochs: int, use_lstm: bool,
           mc_horizon: int, n_sims: int, hybrid_weight: float):
    df, _ = get_data(symbol, period, synthetic)
    fc = get_forecast(symbol, period, synthetic, horizon, epochs, use_lstm)
    return MonteCarloSimulator(n_simulations=n_sims, horizon=mc_horizon, hybrid_weight=hybrid_weight) \
        .simulate_from_forecast(df["Close"], fc)


@st.cache_data(show_spinner=False)
def get_backtest(symbol: str, period: str, synthetic: bool, min_train: int, retrain_every: int, use_lstm: bool,
                 sl: float, tp: float, contamination: float, capital: float):
    df, _ = get_data(symbol, period, synthetic)
    bt = Backtester(initial_capital=capital, min_train=min_train, retrain_every=retrain_every, use_lstm=use_lstm,
                    stop_loss_pct=sl, take_profit_pct=tp, anomaly_params={"contamination": contamination})
    return bt.run(df[OHLCV], symbol)


@st.cache_resource
def get_broker():
    """FINANSAI_DB_PATH verilirse (test / bulut kalıcı disk) o veritabanı kullanılır."""
    db = os.getenv("FINANSAI_DB_PATH")
    midas = MidasWebhookAdapter(db_path=db) if db else MidasWebhookAdapter()
    trader = PaperTrader(db_path=db, notify_adapters=[midas]) if db else PaperTrader(notify_adapters=[midas])
    return trader, midas


def short(s: str) -> str:
    return s.replace(".IS", "").replace("^", "")


def floor_lot(qty: float, step: float) -> float:
    if not np.isfinite(qty) or qty <= 0:
        return 0.0
    lots = math.floor(qty / step + 1e-9)
    return float(lots) if step == 1.0 else round(lots * step, 8)


def qty_fmt(q: float) -> str:
    return f"{q:,.0f}" if float(q).is_integer() else f"{q:,.6f}".rstrip("0").rstrip(".")


def flash(msg: str, icon: str = "✅") -> None:
    ss["flash"] = (msg, icon)


# --------------------------------------------------------------------------- #
# Oturum durumu (widget'lar oluşmadan önce bekleyen değişiklikler)
# --------------------------------------------------------------------------- #
trader, midas = get_broker()
if "pending_user" in ss:
    ss["user"] = ss.pop("pending_user")
if "pending_symbol" in ss:
    _sym = ss.pop("pending_symbol")
    _cat = category_of(_sym)
    ss["cat_select"] = _cat
    if _cat == CUSTOM_CATEGORY:
        ss["custom_q"] = _sym
    else:
        ss[f"asset_{_cat}"] = _sym
ss.setdefault("cat_select", CATEGORIES[0])
ss.setdefault("fx_dir", "TL → USD")
analyst: GeminiAnalyst = ss.setdefault("analyst", GeminiAnalyst())

# --------------------------------------------------------------------------- #
# SOL MENÜ — Ayarlar (kod sırası) / Hesap + Döviz Bürosu (görsel sıra üstte)
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.markdown('<div class="term-title" style="font-size:1.15rem">◆ FINANS<span class="accent">AI</span></div>'
                '<div class="term-sub">Küresel Çoklu Varlık Terminali</div>', unsafe_allow_html=True)
    acct_box = st.container(key="card_sb_account")
    fx_box = st.container(key="card_sb_fx")
    settings_box = st.expander("⚙️ Motor & veri ayarları")

with settings_box:
    period = st.selectbox("Veri periyodu", ["1y", "2y", "3y", "5y"], index=1)
    synthetic = st.toggle("Çevrimdışı mod (sentetik veri)", value=False)
    st.caption("AI MOTORU")
    contamination = st.slider("Anomali hassasiyeti", 0.01, 0.10, 0.03, 0.01)
    horizon = st.slider("Tahmin ufku (iş günü)", 5, 30, 10)
    use_lstm = st.toggle("LSTM katmanı aktif", value=True)
    epochs = st.slider("LSTM maks. epoch", 10, 100, 40, 10, disabled=not use_lstm)
    st.caption("RİSK MOTORU")
    mc_horizon = st.slider("Monte Carlo ufku (iş günü)", 5, 60, 20)
    n_sims = st.select_slider("Senaryo sayısı", [500, 1000, 2000, 5000], value=1000)
    hybrid_weight = st.slider("Hibrit beklenti ağırlığı", 0.0, 1.0, 0.5, 0.1)
    st.caption("Arda Mert İnce · 363425012 · Yapay Zeka ile Programlama")

usdtry, fx_source = get_usdtry(synthetic)


def last_price(symbol: str) -> float | None:
    try:
        return float(get_data(symbol, period, synthetic)[0]["Close"].iloc[-1])
    except Exception:
        return None


def portfolio_state(user: str):
    """Pozisyonları canlı fiyat, cüzdan para birimi ve TL karşılığıyla zenginleştirir."""
    pos = trader.get_positions(user)
    prices = {t: p for t in pos["ticker"] if (p := last_price(t)) is not None}
    if not pos.empty:
        factors = pos["ticker"].map(lambda t: quote_to_wallet_factor(t, offline=synthetic))
        pos["last_price"] = (pos["ticker"].map(prices) * factors).fillna(pos["avg_price"])
        pos["market_value"] = pos["quantity"] * pos["last_price"]
        pos["unrealized_pnl"] = (pos["last_price"] - pos["avg_price"]) * pos["quantity"]
        pos["unrealized_pct"] = (pos["last_price"] / pos["avg_price"] - 1) * 100
        pos["value_tl"] = pos["market_value"] * np.where(pos["currency"] == "USD", usdtry, 1.0)
        span = (pos["take_profit"] - pos["stop_loss"]).replace(0, np.nan)
        pos["band"] = ((pos["last_price"] - pos["stop_loss"]) / span).clip(0, 1).fillna(0.5)
    pv = trader.portfolio_value(prices, user, usdtry)
    return pos, prices, pv, trader.trade_history(username=user), trader.decision_log(username=user)


with acct_box:
    section("Yatırımcı Hesabı", "blue")
    users = trader.list_users()["username"].tolist()
    if ss.get("user") not in users:
        ss["user"] = "default" if "default" in users else users[0]
    user = st.selectbox("Aktif kullanıcı", users, key="user", format_func=lambda u: f"👤  {u}")
    with st.expander("➕ Yeni hesap oluştur"):
        with st.form("new_user_form", clear_on_submit=True, border=False):
            new_name = st.text_input("Kullanıcı adı", max_chars=32, placeholder="ör. arda, zeynep")
            created = st.form_submit_button("Hesap aç · 100.000 ₺ + 10.000 $", type="primary", width="stretch")
        if created:
            try:
                trader.create_user(new_name)
                ss["pending_user"] = new_name.strip()
                flash(f"'{new_name.strip()}' hesabı açıldı: 100.000 TL + 10.000 USD", "🎉")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

positions, prices, pv, trades, decisions = portfolio_state(user)

with acct_box:
    fx_text, fx_tone = SOURCE_BADGES.get(fx_source, (fx_source, "grey"))
    stat_grid([
        ("TL Cüzdanı", fmt_px(pv["tl_balance"], "TRY", 2), "nakit", "blue", "grey"),
        ("USD Cüzdanı", fmt_px(pv["usd_balance"], "USD", 2), "nakit", "purple", "grey"),
        ("Net Varlık (TL)", fmt_px(pv["total_equity"], "TRY", 0), f"{pv['total_return_pct']:+.2f}%",
         tone_of(pv["total_return_pct"])),
        ("Net Varlık (USD)", fmt_px(pv["total_equity_usd"], "USD", 0), f"{pv['open_positions']} pozisyon", "green", "grey"),
    ])
    st.markdown(f'<div class="term-sub">USD/TRY <b style="color:#E2E8F0">{usdtry:.4f}</b> '
                f'{badge(fx_text, fx_tone)} · net varlık = TL + USD × kur + pozisyonlar</div>', unsafe_allow_html=True)

with fx_box:
    section("Anlık Döviz Bürosu · FX Swap", "green")
    direction = st.segmented_control("Yön", ["TL → USD", "USD → TL"], key="fx_dir",
                                     label_visibility="collapsed") or "TL → USD"
    src_cur, dst_cur = ("TRY", "USD") if direction == "TL → USD" else ("USD", "TRY")
    bal = max(float(pv["tl_balance"] if src_cur == "TRY" else pv["usd_balance"]), 0.0)
    amt = st.number_input(f"Tutar ({'₺' if src_cur == 'TRY' else '$'}) · bakiye {bal:,.2f}", min_value=0.0,
                          value=min(10_000.0 if src_cur == "TRY" else 250.0, bal),
                          step=1_000.0 if src_cur == "TRY" else 50.0, key=f"fx_amt_{src_cur}")
    if amt > bal + 1e-9:
        st.warning(f"Tutar bakiyeyi aşıyor ({bal:,.2f}).")
    applied = usdtry * (1 + FX_SPREAD) if src_cur == "TRY" else usdtry * (1 - FX_SPREAD)
    out = amt / applied if src_cur == "TRY" else amt * applied
    fee_try = amt - out * usdtry if src_cur == "TRY" else amt * usdtry - out
    st.markdown(kpi_html("Alacağınız tutar", f"≈ {fmt_px(out, dst_cur, 2)}",
                         f"kur {applied:.4f} · makas %0,2 ≈ {fee_try:,.2f} ₺", "green", "grey"),
                unsafe_allow_html=True)
    if st.button("⇄  Anında Çevir", type="primary", width="stretch", disabled=amt <= 0 or amt > bal + 1e-9, key="fx_go"):
        try:
            r = trader.convert_currency(user, src_cur, dst_cur, amt, rate=usdtry)
            flash(f"Döviz çevrimi: {fmt_px(r.amount_from, src_cur, 2)} → {fmt_px(r.amount_to, dst_cur, 2)} "
                  f"@ {r.applied_rate:.4f}", "💱")
            st.rerun()
        except (ValueError, KeyError) as exc:
            st.error(str(exc))
    fxh = trader.fx_history(user)
    if not fxh.empty:
        st.caption("SON FX İŞLEMLERİ")
        view = fxh.iloc[::-1].head(5)
        st.dataframe(pd.DataFrame({
            "Saat": pd.to_datetime(view["timestamp"]).dt.strftime("%d.%m %H:%M"),
            "Yön": view["from_currency"] + "→" + view["to_currency"],
            "Verilen": view["amount_from"].round(2), "Alınan": view["amount_to"].round(2),
            "Kur": view["applied_rate"].round(4),
        }), hide_index=True, width="stretch", height=min(38 * (len(view) + 1), 230))

# --------------------------------------------------------------------------- #
# ÜST BAR + CANLI KÜRESEL ŞERİT
# --------------------------------------------------------------------------- #
with st.spinner("Küresel piyasa verisi yükleniyor..."):
    snapshot, snap_src = get_snapshot(synthetic)
if "flash" in ss:
    msg, icon = ss.pop("flash")
    st.toast(msg, icon=icon)

src_text, src_tone = SOURCE_BADGES.get(snap_src, (snap_src, "grey"))
gem = badge(f"GEMINI · {analyst.model}", "purple") if analyst.available else badge("GEMINI · çevrimdışı", "grey")
h1, h2 = st.columns([3, 2])
h1.markdown(
    '<div class="term-title">◆ FINANS<span class="accent">AI</span> GLOBAL TERMINAL</div>'
    '<div class="term-sub">BIST · Wall Street · Endeksler · Emtia & Döviz · Kripto — Hibrit AI · Isolation Forest · '
    'Monte Carlo · Çok kullanıcılı çift cüzdan</div>', unsafe_allow_html=True)
h2.markdown(
    f'<div style="text-align:right;padding-top:8px">{badge("👤 " + user, "blue")} {badge(src_text, src_tone)} '
    f'{badge(f"USD/TRY {usdtry:.4f}", "green")} {gem} {badge(datetime.now().strftime("%H:%M"), "grey")}</div>',
    unsafe_allow_html=True)
ticker_bar(snapshot, STRIP_LABELS)

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📡  Canlı Piyasa & AI Analiz", "🛰️  Küresel Fırsat Radarı & Isı Haritası", "🤖  Otonom Bot & Çift Kasa",
    "🧪  Strateji Backtest Laboratuvarı", "✦  Gemini Baş Analist & Yatırımcı Ligi",
])

# =========================================================================== #
# SEKME 1 — Canlı Piyasa & AI Analiz
# =========================================================================== #
with tab1:
    with st.container(key="card_selector"):
        c_cat, c_asset = st.columns([3, 2])
        with c_cat:
            cat = st.segmented_control("Kategori", CATEGORIES + [CUSTOM_CATEGORY], key="cat_select",
                                       format_func=lambda c: CAT_LABELS[c], label_visibility="collapsed") \
                or CATEGORIES[0]
        with c_asset:
            if cat == CUSTOM_CATEGORY:
                q = st.text_input("Ticker / isim", key="custom_q", placeholder="SPOT, RACE.MI, ENKAI, AMD, altın…",
                                  label_visibility="collapsed")
                results = search_cached(q.strip()) if q and q.strip() else []
                if results:
                    info = st.selectbox("Sonuç", results, key=f"custom_pick_{q.strip().upper()}",
                                        format_func=lambda a: f"{a.symbol} — {a.name} · {a.quote_currency}",
                                        label_visibility="collapsed")
                else:
                    if q and q.strip():
                        st.warning(f"'{q}' Yahoo Finance'ta bulunamadı; son seçili varlık gösteriliyor.")
                    info = ss.get("last_info") or asset_info("THYAO.IS")
            else:
                assets = list(ASSET_UNIVERSE[cat])
                if ss.get(f"asset_{cat}") not in assets:
                    ss[f"asset_{cat}"] = assets[0]
                sym = st.selectbox("Varlık", assets, key=f"asset_{cat}", label_visibility="collapsed",
                                   format_func=lambda s, c=cat: f"{short(s)} — {ASSET_UNIVERSE[c][s]}")
                info = asset_info(sym)
    ss["last_info"] = info
    symbol, cur, wallet = info.symbol, info.quote_currency, info.wallet_currency

    with st.spinner(f"{info.name}: veri, Isolation Forest, Hibrit AI ve Monte Carlo hazırlanıyor..."):
        df, source = get_data(symbol, period, synthetic)
        try:
            anomaly, an_summary = get_anomaly(symbol, period, synthetic, contamination)
        except ValueError:
            anomaly, an_summary = None, None
        try:
            fc, fc_error = get_forecast(symbol, period, synthetic, horizon, epochs, use_lstm), None
        except ValueError as exc:
            fc, fc_error = None, str(exc)
        mc = get_mc(symbol, period, synthetic, horizon, epochs, use_lstm, mc_horizon, n_sims, hybrid_weight) \
            if fc is not None else None

    last, prev = df.iloc[-1], df.iloc[-2]
    chg = (last["Close"] / prev["Close"] - 1) * 100
    trend_up = last["EMA_9"] > last["EMA_21"]
    d_text, d_tone = SOURCE_BADGES.get(source, (source, "grey"))
    st.markdown(f'<div class="term-sub" style="margin:2px 0 6px">{badge(info.category, "purple")} '
                f'{badge(f"{cur} kotasyon · {wallet} cüzdanı", "blue")} {badge(d_text, d_tone)} '
                f'{badge("Son bar " + df.index[-1].strftime("%d.%m.%Y"), "grey")}</div>', unsafe_allow_html=True)
    kpi_row([
        (f"{short(symbol)} · {info.name}", fmt_px(last["Close"], cur), f"{chg:+.2f}% son gün", tone_of(chg)),
        ("RSI (14)", f"{last['RSI']:.1f}", "aşırı alım" if last["RSI"] > 70 else "aşırı satım" if last["RSI"] < 30
         else "nötr", "purple", "grey"),
        ("EMA 9 / 21", f"{last['EMA_9']:,.{2 if last['Close'] >= 10 else 4}f} / {last['EMA_21']:,.{2 if last['Close'] >= 10 else 4}f}",
         "▲ yükseliş trendi" if trend_up else "▼ düşüş trendi", "green" if trend_up else "red"),
        ("MACD Histogram", f"{last['MACD_Hist']:+.4g}", "momentum +" if last["MACD_Hist"] > 0 else "momentum −",
         tone_of(last["MACD_Hist"])),
        ("ATR (14)", fmt_px(last["ATR_14"], cur), f"%{last['ATR_14'] / last['Close'] * 100:.2f} fiyatın", "amber", "grey"),
        ("Yıllık Volatilite", f"%{last['Volatility_Ann'] * 100:.1f}", f"Bollinger %B {last['BB_PctB']:.2f}", "blue", "grey"),
    ])
    st.write("")

    with st.container(key="card_main"):
        m1, m2 = st.columns([3, 1])
        with m1:
            section(f"{short(symbol)} · Mum + EMA 9/21 + Bollinger + Hacim + RSI + Isolation Forest pinleri")
        with m2:
            view = st.segmented_control("Görünüm", ["3A", "6A", "1Y", "Tümü"], default="6A",
                                        label_visibility="collapsed", key="view_range")
        days = {"3A": 63, "6A": 126, "1Y": 252, "Tümü": len(df)}.get(view or "6A", 126)
        st.plotly_chart(charts.terminal_chart(df, anomaly, view_days=days), width="stretch",
                        config={"displaylogo": False, "scrollZoom": True})

    col_fc, col_mc, col_if = st.columns(3)
    with col_fc, st.container(key="card_forecast"):
        section("Hibrit Tahmin · XGBoost + LSTM", "blue")
        if fc is None:
            st.error(fc_error)
        else:
            hyb = fc.metrics["Hybrid"]
            exp_ret = fc.expected_return * 100
            d1 = (fc.forecast["Hybrid"].iloc[0] / fc.last_close - 1) * 100
            acc = hyb["Directional_Acc"]
            stat_grid([
                (f"{horizon} gün hedef", fmt_px(fc.forecast["Hybrid"].iloc[-1], cur), f"{exp_ret:+.2f}%", tone_of(exp_ret)),
                ("Ertesi gün", fmt_px(fc.forecast["Hybrid"].iloc[0], cur), f"{d1:+.2f}%", tone_of(d1)),
                ("Ağırlık XGB / LSTM", f"{fc.weights['XGBoost']:.0%} / {fc.weights['LSTM']:.0%}", "1/RMSE² dinamik",
                 "purple", "grey"),
                ("Yön doğruluğu", f"%{acc:.1f}", f"RMSE {hyb['RMSE_Recent']:.4g}",
                 "green" if acc > 55 else "amber" if acc >= 45 else "red", "grey"),
            ])
            st.plotly_chart(charts.forecast_mini_chart(df, fc), width="stretch", config={"displayModeBar": False})

    with col_mc, st.container(key="card_mc"):
        section(f"Monte Carlo · {n_sims:,} Senaryo Konisi", "purple")
        if mc is None:
            st.info("Tahmin üretilemediği için simülasyon çalıştırılamadı.")
        else:
            cap = 100_000 if wallet == "TRY" else 10_000
            stat_grid([
                ("VaR %95", f"%{mc.var * 100:.2f}", f"−{fmt_px(mc.var * cap, wallet, 0)} / {fmt_px(cap, wallet, 0)}", "red"),
                ("CVaR %95", f"%{mc.cvar * 100:.2f}", f"−{fmt_px(mc.cvar * cap, wallet, 0)}", "red"),
                ("Beklenen getiri", f"{mc.expected_return * 100:+.2f}%", f"{mc_horizon} iş günü", tone_of(mc.expected_return)),
                ("Zarar olasılığı", f"%{mc.prob_loss * 100:.1f}",
                 f"P5 {mc.percentiles['P5'].iloc[-1]:,.4g} · P95 {mc.percentiles['P95'].iloc[-1]:,.4g}", "amber", "grey"),
            ])
            st.plotly_chart(charts.mc_cone_chart(df["Close"], mc), width="stretch", config={"displayModeBar": False})

    with col_if, st.container(key="card_breaker"):
        section("Isolation Forest · Devre Kesici", "red")
        if anomaly is None:
            st.info("Anomali tespiti için yeterli veri yok.")
        else:
            last_anom = bool(anomaly["Is_Anomaly"].iloc[-1])
            if last_anom:
                st.markdown(breaker_html(True, f"DEVRE KESİCİ AKTİF — yeni alımlar bloklu · "
                                               f"{anomaly['Anomaly_Type'].iloc[-1]}"), unsafe_allow_html=True)
            else:
                st.markdown(breaker_html(False, "SİSTEM NORMAL — alım kapısı açık"), unsafe_allow_html=True)
            flagged = anomaly.loc[anomaly["Is_Anomaly"], "Anomaly_Score"]
            st.plotly_chart(charts.anomaly_gauge(float(an_summary["last_score"]),
                                                 float(flagged.min()) if len(flagged) else None),
                            width="stretch", config={"displayModeBar": False})
            recent20 = int(anomaly["Is_Anomaly"].tail(20).sum())
            stat_grid([
                ("Son 20 gün anomali", str(recent20), "gün", "red" if recent20 else "green", "grey"),
                ("Toplam / oran", f"{an_summary['anomaly_count']}", f"%{an_summary['anomaly_ratio'] * 100:.1f} gün",
                 "amber", "grey"),
            ])
            st.plotly_chart(charts.anomaly_score_strip(anomaly), width="stretch", config={"displayModeBar": False})
            for d, r in anomaly[anomaly["Is_Anomaly"]].tail(4).iloc[::-1].iterrows():
                st.markdown(f'<div class="term-sub">⚠ <b>{d:%d.%m.%Y}</b> · skor {r["Anomaly_Score"]:.2f} · '
                            f'{r["Anomaly_Type"]}</div>', unsafe_allow_html=True)

# =========================================================================== #
# SEKME 2 — Küresel Fırsat Radarı & Isı Haritası
# =========================================================================== #
with tab2:
    with st.container(key="card_heatmap"):
        movers = snapshot.sort_values("Change_Pct")
        gainers = " ".join(badge(f"▲ {short(s)} {r.Change_Pct:+.2f}%", "green") for s, r in movers.iloc[::-1].head(3).iterrows())
        losers = " ".join(badge(f"▼ {short(s)} {r.Change_Pct:+.2f}%", "red") for s, r in movers.head(3).iterrows())
        section(f"Küresel Isı Haritası · {len(snapshot)} varlık · günlük % değişim", "green", right=f"{gainers} {losers}")
        st.plotly_chart(charts.global_heatmap(snapshot), width="stretch", config={"displayModeBar": False})
        st.markdown('<div class="term-sub">Renk ölçeği: <span class="down">−%3 ve altı</span> → nötr → '
                    '<span class="up">+%3 ve üstü</span> · kutu üzerine gelince fiyat, RSI ve teknik sinyal görünür.</div>',
                    unsafe_allow_html=True)

    with st.container(key="card_radar"):
        section("AI En İyi 5 Fırsat · Küresel Fırsat Radarı", "purple",
                right=badge("Hibrit AI getiri ↑ · Isolation Forest riski ↓ · VaR ≤ %35", "grey"))
        r1, r2, r3 = st.columns([4, 1.2, 1.4])
        radar_cats = r1.multiselect("Taranacak kategoriler", CATEGORIES, key="radar_cats",
                                    default=["ABD Teknoloji & Devler", "Emtia & Döviz", "Kripto"],
                                    format_func=lambda c: CAT_LABELS[c])
        radar_lstm = r2.toggle("LSTM dahil", value=False, help="Kapalıyken çok daha hızlı (yalnız XGBoost).")
        n_assets = sum(len(ASSET_UNIVERSE[c]) for c in radar_cats)
        go_radar = r3.button(f"🛰️  Radarı Çalıştır ({n_assets})", type="primary", width="stretch",
                             disabled=not radar_cats)
        if go_radar:
            prog = st.progress(0.0, text="Radar başlıyor...")
            screener = GlobalScreener(period=period, horizon=horizon, use_lstm=radar_lstm, contamination=contamination,
                                      n_simulations=500, force_synthetic=synthetic)
            res = screener.scan(categories=radar_cats, progress=lambda i, n, s: prog.progress(
                min(i / max(n, 1), 1.0), text=f"{i}/{n} · {short(s)} analiz ediliyor..." if s else "Tamamlandı"))
            ss["radar"] = {"time": datetime.now().strftime("%H:%M:%S"), "result": res, "cats": radar_cats}
            st.rerun()

        radar = ss.get("radar")
        if radar is None:
            st.caption("Kategorileri seçip radarı çalıştırın. Her varlık için Hibrit AI beklentisi, Isolation Forest "
                       "anomali riski ve Monte Carlo VaR hesaplanır; skor = risk ayarlı getiri × güvenlik × güvenilirlik.")
        else:
            res = radar["result"]
            st.markdown(f'<div class="term-sub">Son tarama {radar["time"]} · {len(res.table)} varlık · '
                        f'{len(res.top)} uygun fırsat</div>', unsafe_allow_html=True)
            if res.top.empty:
                st.info("Şu an kriterleri sağlayan fırsat yok (pozitif beklenti + anomali yok + VaR ≤ %35).")
            else:
                cols = st.columns(5)
                for i, row in res.top.iterrows():
                    with cols[i], st.container(key=f"card_opp_{i}"):
                        st.markdown(f'<div class="sec" style="--accent:#8B5CF6"><span class="dot"></span>#{i + 1} '
                                    f'{short(row.Symbol)}</div><div class="term-sub">{row.Name}</div>',
                                    unsafe_allow_html=True)
                        stat_grid([
                            ("Fırsat skoru", f"{row.Score:.1f}", "/ 100", "purple", "grey"),
                            ("Beklenen", f"{row.Expected_Return_Pct:+.2f}%", f"{horizon} gün", "green"),
                            ("VaR %95", f"%{row.VaR_Pct:.1f}", f"zarar ol. %{row.Prob_Loss_Pct:.0f}", "red", "grey"),
                            ("Anomali", f"{row.Anomaly_Score:.2f}", f"yön %{row.Directional_Acc:.0f}", "amber", "grey"),
                        ], cols=2)
                        if st.button("Analiz et →", key=f"opp_go_{row.Symbol}", width="stretch"):
                            ss["pending_symbol"] = row.Symbol
                            flash(f"{row.Symbol} seçildi — 'Canlı Piyasa & AI Analiz' sekmesine geçin.", "🛰️")
                            st.rerun()
            st.dataframe(res.table, hide_index=True, width="stretch", height=320, column_config={
                "Score": st.column_config.ProgressColumn("Skor", min_value=0.0, max_value=100.0, format="%.1f"),
                "Anomaly_Score": st.column_config.ProgressColumn("Anomali", min_value=0.0, max_value=1.0, format="%.2f"),
                "Last_Price": st.column_config.NumberColumn("Son", format="%.4g"),
                "Expected_Return_Pct": st.column_config.NumberColumn("Beklenen %", format="%+.2f"),
                "Horizon_Vol_Pct": st.column_config.NumberColumn("Ufuk Vol %", format="%.2f"),
                "VaR_Pct": st.column_config.NumberColumn("VaR %", format="%.2f"),
                "Prob_Loss_Pct": st.column_config.NumberColumn("Zarar ol. %", format="%.1f"),
                "Directional_Acc": st.column_config.NumberColumn("Yön %", format="%.1f"),
                "Risk_Adjusted": None, "Safety": None, "Reliability": None,
            })
            if res.errors:
                with st.expander(f"Analiz edilemeyen varlıklar ({len(res.errors)})"):
                    st.json(res.errors)

# =========================================================================== #
# SEKME 3 — Otonom Bot & Çift Kasa Portföyü
# =========================================================================== #
with tab3:
    realized = trades.groupby("currency")["realized_pnl"].sum() if not trades.empty else pd.Series(dtype=float)
    r_tl, r_usd = float(realized.get("TRY", 0.0)), float(realized.get("USD", 0.0))
    unreal_tl = float((positions["unrealized_pnl"] * np.where(positions["currency"] == "USD", usdtry, 1.0)).sum()) \
        if not positions.empty else 0.0
    kpi_row([
        ("Net Varlık (TL)", fmt_px(pv["total_equity"], "TRY", 0), f"{pv['total_return_pct']:+.2f}% başlangıçtan",
         tone_of(pv["total_return_pct"])),
        ("Net Varlık (USD)", fmt_px(pv["total_equity_usd"], "USD", 0), f"kur {usdtry:.4f}", "green", "grey"),
        ("TL Kasası", fmt_px(pv["tl_balance"], "TRY", 2), f"pozisyon {fmt_px(pv['market_value_tl'], 'TRY', 0)}", "blue", "grey"),
        ("USD Kasası", fmt_px(pv["usd_balance"], "USD", 2), f"pozisyon {fmt_px(pv['market_value_usd'], 'USD', 0)}",
         "purple", "grey"),
        ("Gerçekleşen K/Z", f"{r_tl:+,.0f} ₺ · {r_usd:+,.0f} $", f"{len(trades)} işlem", tone_of(r_tl + r_usd * usdtry)),
        ("Gerçekleşmemiş K/Z", fmt_px(unreal_tl, "TRY", 0), f"{pv['open_positions']} açık pozisyon", tone_of(unreal_tl)),
    ])
    st.write("")

    desk, side_col = st.columns([3, 2])
    with desk:
        with st.container(key="card_desk"):
            factor = quote_to_wallet_factor(symbol, offline=synthetic)
            px_q = float(df["Close"].iloc[-1])
            px_w = px_q * factor
            w_bal = pv["tl_balance"] if wallet == "TRY" else pv["usd_balance"]
            pos_now = trader.get_position(symbol, user)
            step = lot_step(symbol)
            section(f"İşlem Masası · {short(symbol)} · {info.name}", "blue",
                    right=badge(f"{wallet} cüzdanı · lot {step:g}", "grey"))
            stat_grid([
                ("Son fiyat", fmt_px(px_q, cur), f"≈ {fmt_px(px_w, wallet)}" if cur != wallet else "kotasyon = cüzdan",
                 "blue", "grey"),
                (f"{wallet} bakiyesi", fmt_px(w_bal, wallet, 2), "kullanılabilir", "purple", "grey"),
                ("Pozisyon", qty_fmt(pos_now["quantity"]) if pos_now else "—",
                 f"maliyet {fmt_px(pos_now['avg_price'], wallet)}" if pos_now else "açık pozisyon yok", "green", "grey"),
                ("SL / TP", f"{pos_now['stop_loss']:,.4g} / {pos_now['take_profit']:,.4g}" if pos_now else "%3 / %7",
                 "otomatik", "red", "grey"),
            ], cols=4)
            t1, t2 = st.columns(2)
            side = t1.segmented_control("Yön", ["AL", "SAT"], default="AL", key="trade_side") or "AL"
            mode = t2.segmented_control("Emir büyüklüğü", ["Tutar", "Adet"], default="Tutar", key="trade_mode") or "Tutar"
            fee_mult = (1 + trader.slippage) * (1 + trader.commission)
            if mode == "Adet":
                fmt = "%.0f" if step == 1 else ("%.2f" if step >= 0.01 else "%.6f")
                q_in = st.number_input(f"Adet (adım {step:g})", min_value=0.0, value=float(step if step < 1 else 1),
                                       step=float(step), format=fmt, key=f"qty_{symbol}")
                qty = floor_lot(q_in, step)
            else:
                default_amt = 10_000.0 if wallet == "TRY" else 1_000.0
                a_in = st.number_input(f"Tutar ({wallet})", min_value=0.0, value=default_amt,
                                       step=1_000.0 if wallet == "TRY" else 100.0, key=f"amt_{symbol}")
                qty = floor_lot(a_in / (px_w * fee_mult), step)
            if side == "SAT" and pos_now:
                qty = min(qty, float(pos_now["quantity"]))
            est = qty * px_w * fee_mult if side == "AL" else qty * px_w * (1 - trader.slippage) * (1 - trader.commission)
            st.markdown(f'<div class="term-sub">Emir önizleme: <b style="color:#E2E8F0">{side} {qty_fmt(qty)} '
                        f'{short(symbol)}</b> ≈ {fmt_px(est, wallet, 2)} (komisyon %0,1 + kayma %0,05 dahil) · '
                        f'otomatik SL %3 / TP %7</div>', unsafe_allow_html=True)
            b1, b2 = st.columns(2)
            if b1.button(f"{'🟢' if side == 'AL' else '🔴'}  {side} · {qty_fmt(qty)}", type="primary", width="stretch",
                         disabled=qty <= 0 or (side == "SAT" and pos_now is None), key="trade_go"):
                if side == "AL":
                    t = trader.buy(symbol, px_q, quantity=int(qty) if step == 1 else qty,
                                   reason="Manuel alım · terminal", username=user)
                else:
                    t = trader.sell(symbol, px_q, quantity=qty, reason="Manuel satış · terminal", username=user)
                if t is None:
                    st.error(f"İşlem gerçekleşmedi: yetersiz {wallet} bakiyesi veya pozisyon yok.")
                else:
                    flash(f"{t.side} {qty_fmt(t.quantity)} {short(symbol)} @ {fmt_px(t.price, t.currency)}", "✅")
                    st.rerun()
            if b2.button("Pozisyonu tümüyle kapat", width="stretch", disabled=pos_now is None, key="trade_close"):
                t = trader.sell(symbol, px_q, reason="Manuel kapanış · terminal", username=user)
                if t is not None:
                    flash(f"{short(symbol)} kapatıldı · K/Z {fmt_px(t.realized_pnl, t.currency, 2)}", "📤")
                    st.rerun()

        with st.container(key="card_bot"):
            section("Otonom Bot · Hibrit AI + Isolation Forest + Monte Carlo VaR", "green",
                    right=badge("SL %3 · TP %7 · maks %25 · anomali bloğu", "grey"))
            open_syms = list(positions["ticker"]) if not positions.empty else []
            options = list(dict.fromkeys([a.symbol for a in list_assets()] + [symbol] + open_syms))
            universe = st.multiselect("Tarama evreni", options, default=list(dict.fromkeys([symbol] + open_syms)),
                                      format_func=short, key=f"bot_universe_{symbol}",
                                      help="Açık pozisyonlar Stop-Loss/Take-Profit kontrolü için otomatik eklenir.")
            o1, o2 = st.columns(2)
            fast = o1.toggle("Hızlı tarama (LSTM kapalı)", value=len(universe) > 1, key="bot_fast")
            to_queue = o2.toggle("İşlemleri Midas onay kuyruğuna aktar", value=False, key="bot_queue")
            if st.button("⚡  Otonom Sinyal Tara ve İşlem Yap", type="primary", width="stretch", disabled=not universe):
                rows = []
                prog = st.progress(0.0, text="Tarama başlıyor...")
                scan_lstm = use_lstm and not fast
                for i, t in enumerate(universe):
                    prog.progress(i / len(universe), text=f"{short(t)} · veri, anomali, hibrit model, Monte Carlo...")
                    try:
                        df_t, _ = get_data(t, period, synthetic)
                        an_t, _ = get_anomaly(t, period, synthetic, contamination)
                        fc_t = get_forecast(t, period, synthetic, horizon, epochs, scan_lstm)
                        mc_t = get_mc(t, period, synthetic, horizon, epochs, scan_lstm, horizon, 1000, hybrid_weight)
                        d = trader.run_cycle(t, df_t, fc_t, mc_t, an_t, username=user)
                        queued = "—"
                        if d.trade is not None and to_queue:
                            p_t = trader.get_position(t, user) or {}
                            queued = midas.place_order(Order(
                                ticker=t, side=d.trade.side, quantity=d.trade.quantity, order_type=OrderType.LIMIT,
                                limit_price=round(d.trade.price, 4), stop_loss=p_t.get("stop_loss"),
                                take_profit=p_t.get("take_profit"), reason=d.trade.reason)).status.value
                        rows.append({"Sembol": short(t), "Cüzdan": d.currency, "Karar": d.action, "Fiyat": d.price,
                                     "r̂ (log)": d.predicted_log_return, "VaR %": d.var * 100,
                                     "Anomali": d.anomaly_score, "Pozisyon %": d.fraction * 100,
                                     "Adet": d.trade.quantity if d.trade else 0.0, "Midas": queued, "Gerekçe": d.reason})
                    except Exception as exc:  # tek varlık hatası taramayı durdurmamalı
                        rows.append({"Sembol": short(t), "Karar": "HATA", "Gerekçe": str(exc)})
                prog.progress(1.0, text="Tarama tamamlandı.")
                ss["scan"] = {"time": datetime.now().strftime("%H:%M:%S"), "rows": rows, "user": user}
                st.rerun()
            scan = ss.get("scan")
            if scan and scan.get("user") == user:
                st.markdown(f'<div class="term-sub">Son tarama: {scan["time"]} · '
                            + " ".join(badge(f'{r["Sembol"]} {ACTION_LABELS.get(r["Karar"], r["Karar"])}',
                                             ACTION_TONES.get(r["Karar"], "grey")) for r in scan["rows"])
                            + "</div>", unsafe_allow_html=True)
                st.dataframe(pd.DataFrame(scan["rows"]), hide_index=True, width="stretch", column_config={
                    "Fiyat": st.column_config.NumberColumn(format="%.4g"),
                    "r̂ (log)": st.column_config.NumberColumn(format="%+.4f"),
                    "VaR %": st.column_config.NumberColumn(format="%.2f"),
                    "Anomali": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="%.2f"),
                    "Pozisyon %": st.column_config.NumberColumn(format="%.1f"),
                })
            else:
                st.caption("Bot; anomali varsa alımı bloklar, hibrit beklenti ve VaR'a göre ilgili cüzdanın "
                           "özsermayesinden pozisyon büyüklüğünü belirler, açık pozisyonlarda SL/TP uygular.")

    with side_col, st.container(key="card_alloc"):
        section("Varlık Dağılımı (TL karşılığı)", "purple")
        labels = ["TL nakit", "USD nakit"] + ([short(t) for t in positions["ticker"]] if not positions.empty else [])
        values = [pv["tl_balance"], pv["usd_balance"] * usdtry] + (list(positions["value_tl"]) if not positions.empty else [])
        st.plotly_chart(charts.allocation_pie(labels, values), width="stretch", config={"displayModeBar": False})

    with st.container(key="card_positions"):
        section("Açık Pozisyonlar · Stop-Loss / Take-Profit", "blue")
        if positions.empty:
            st.caption("Açık pozisyon yok.")
        else:
            for wcur, title in (("TRY", "🇹🇷 TL Cüzdanı Pozisyonları"), ("USD", "🇺🇸 USD Cüzdanı Pozisyonları")):
                part = positions[positions["currency"] == wcur]
                if part.empty:
                    continue
                st.caption(title)
                sym_c = "₺" if wcur == "TRY" else "$"
                st.dataframe(part.assign(ticker=part["ticker"].map(short))[
                    ["ticker", "quantity", "avg_price", "last_price", "market_value", "unrealized_pnl", "unrealized_pct",
                     "stop_loss", "take_profit", "band", "opened_at"]], hide_index=True, width="stretch",
                    column_config={
                        "ticker": "Sembol", "quantity": st.column_config.NumberColumn("Adet", format="%.6g"),
                        "avg_price": st.column_config.NumberColumn(f"Maliyet ({sym_c})", format="%.4g"),
                        "last_price": st.column_config.NumberColumn(f"Son ({sym_c})", format="%.4g"),
                        "market_value": st.column_config.NumberColumn(f"Değer ({sym_c})", format="%.2f"),
                        "unrealized_pnl": st.column_config.NumberColumn(f"K/Z ({sym_c})", format="%+.2f"),
                        "unrealized_pct": st.column_config.NumberColumn("K/Z %", format="%+.2f%%"),
                        "stop_loss": st.column_config.NumberColumn("Stop-Loss", format="%.4g"),
                        "take_profit": st.column_config.NumberColumn("Take-Profit", format="%.4g"),
                        "band": st.column_config.ProgressColumn("SL ← konum → TP", min_value=0.0, max_value=1.0,
                                                                format="%.0f%%"),
                        "opened_at": "Açılış",
                    })

    with st.container(key="card_history"):
        section("İşlem Geçmişi (SQLite · data/portfolio.db)", "amber")
        if trades.empty:
            st.caption("Henüz işlem yok.")
        else:
            st.dataframe(trades.iloc[::-1].assign(ticker=lambda x: x["ticker"].map(short))[
                ["timestamp", "ticker", "currency", "side", "quantity", "price", "gross_amount", "commission",
                 "realized_pnl", "cash_after", "reason"]], hide_index=True, width="stretch", height=300, column_config={
                "timestamp": "Zaman", "ticker": "Sembol", "currency": "Cüzdan", "side": "Yön",
                "quantity": st.column_config.NumberColumn("Adet", format="%.6g"),
                "price": st.column_config.NumberColumn("Fiyat", format="%.4g"),
                "gross_amount": st.column_config.NumberColumn("Tutar", format="%.2f"),
                "commission": st.column_config.NumberColumn("Komisyon", format="%.2f"),
                "realized_pnl": st.column_config.NumberColumn("Gerçekleşen K/Z", format="%+.2f"),
                "cash_after": st.column_config.NumberColumn("Cüzdan (sonra)", format="%.2f"), "reason": "Gerekçe",
            })

    with st.expander(f"📨 Midas / Webhook onay kuyruğu ({len(midas.pending_orders())} bekleyen)"):
        queue = midas.get_queue()
        if queue.empty:
            st.caption("Kuyruk boş. 'Midas onay kuyruğuna aktar' açıkken bot işlemleri PENDING olarak buraya düşer; "
                       "emri Midas uygulamasında elle girip durumunu buradan güncellersiniz.")
        else:
            st.dataframe(queue.iloc[::-1][["created_at", "ticker", "side", "quantity", "limit_price", "stop_loss",
                                           "take_profit", "status", "fill_price", "webhook_status"]],
                         hide_index=True, width="stretch", height=220)
            pending = queue[queue["status"].isin([OrderStatus.PENDING.value, OrderStatus.APPROVED.value])]
            if not pending.empty:
                q1, q2, q3, q4 = st.columns([3, 1, 1, 1])
                lbl = {r.id: f"{r.created_at} · {short(r.ticker)} {r.side} x{r.quantity:g} @ {r.limit_price} · {r.status}"
                       for r in pending.itertuples()}
                oid = q1.selectbox("Emir", list(lbl), format_func=lbl.get, label_visibility="collapsed")
                sel = pending.set_index("id").loc[oid]
                if q2.button("Onayla", width="stretch", disabled=sel["status"] != "PENDING"):
                    midas.approve(oid, "Terminalden onaylandı")
                    st.rerun()
                if q3.button("Gerçekleşti", width="stretch"):
                    midas.mark_executed(oid, float(sel["limit_price"] or 0), "Midas'ta elle girildi")
                    st.rerun()
                if q4.button("Reddet", width="stretch"):
                    midas.reject(oid, "Terminalden reddedildi")
                    st.rerun()
    with st.expander("🧠 Bot karar günlüğü"):
        if decisions.empty:
            st.caption("Karar kaydı yok.")
        else:
            st.dataframe(decisions.iloc[::-1].drop(columns=["id"]), hide_index=True, width="stretch", height=260)
    with st.expander(f"⚙️ '{user}' hesabını sıfırla"):
        confirm = st.checkbox("Bu kullanıcının tüm pozisyon, işlem, karar ve FX geçmişinin silineceğini onaylıyorum.")
        if st.button("Hesabı 100.000 TL + 10.000 USD ile sıfırla", disabled=not confirm):
            trader.reset(100_000.0, username=user, initial_usd=10_000.0)
            ss.pop("scan", None)
            flash(f"'{user}' hesabı sıfırlandı.", "♻️")
            st.rerun()

# =========================================================================== #
# SEKME 4 — Strateji Backtest Laboratuvarı
# =========================================================================== #
with tab4:
    capital = 100_000.0 if wallet == "TRY" else 10_000.0
    with st.container(key="card_bt_params"):
        section(f"Walk-forward Backtest · {short(symbol)} · Hibrit AI + Isolation Forest stratejisi", "purple",
                right=badge("karar t kapanışı → işlem t+1 açılışı · look-ahead yok", "grey"))
        max_train = max(len(df) - 60, 120)
        p1, p2, p3, p4, p5 = st.columns(5)
        min_train = p1.slider("İlk eğitim penceresi (gün)", 120, max_train, min(300, max_train), 10)
        retrain_every = p2.select_slider("Yeniden eğitim (gün)", [10, 20, 40, 60], value=20)
        sl_pct = p3.number_input("Stop-Loss %", 0.5, 20.0, 3.0, 0.5)
        tp_pct = p4.number_input("Take-Profit %", 0.5, 50.0, 7.0, 0.5)
        bt_lstm = p5.toggle("LSTM dahil (yavaş)", value=False)
        st.caption(f"Test dönemi: {len(df) - min_train} işlem günü · başlangıç sermayesi {fmt_px(capital, wallet, 0)} "
                   f"({wallet} cüzdanı) · komisyon %0,1 + kayma %0,05")
        if st.button("▶  Backtest'i Çalıştır", type="primary"):
            with st.spinner("Walk-forward simülasyon çalışıyor (her pencerede model yeniden eğitiliyor)..."):
                ss["bt"] = {"symbol": symbol, "period": period, "result": get_backtest(
                    symbol, period, synthetic, min_train, retrain_every, bt_lstm, sl_pct / 100, tp_pct / 100,
                    contamination, capital)}

    bt_state = ss.get("bt")
    bt = bt_state["result"] if bt_state and bt_state["symbol"] == symbol and bt_state["period"] == period else None
    if bt is None:
        st.info(f"**{info.name}** için parametreleri seçip **Backtest'i Çalıştır** butonuna basın.")
    else:
        m = bt.metrics
        tr_ret, bh_ret = m["Toplam Getiri (%)"], m["Al-Tut Getirisi (%)"]
        kpi_row([
            ("Toplam Getiri", f"{tr_ret:+.2f}%", f"Al-Tut {bh_ret:+.2f}% · fark {tr_ret - bh_ret:+.2f}", tone_of(tr_ret),
             tone_of(tr_ret - bh_ret)),
            ("Win Rate", f"%{m['Win Rate (%)']:.1f}", f"{int(m['İşlem Sayısı'])} işlem",
             "green" if m["Win Rate (%)"] >= 50 else "amber", "grey"),
            ("Sharpe Oranı", f"{m['Sharpe Oranı']:.2f}", "yıllıklandırılmış",
             "green" if m["Sharpe Oranı"] >= 1 else "amber" if m["Sharpe Oranı"] > 0 else "red", "grey"),
            ("Maksimum Düşüş", f"−%{abs(m['Maksimum Düşüş (%)']):.2f}", f"Al-Tut −%{abs(m['Al-Tut Maks. Düşüş (%)']):.2f}", "red",
             "green" if m["Maksimum Düşüş (%)"] < m["Al-Tut Maks. Düşüş (%)"] else "red"),
            ("Profit Factor", "∞" if np.isinf(m["Profit Factor"]) else f"{m['Profit Factor']:.2f}",
             f"ort. işlem {m['Ortalama İşlem Getirisi (%)']:+.2f}%", "purple", "grey"),
            ("Anomali Bloğu", f"{int(m['Anomali ile Bloklanan Alım'])}", f"{int(m['Alım Sinyali Sayısı'])} alım sinyali",
             "amber", "grey"),
        ])
        st.write("")
        with st.container(key="card_equity"):
            section(f"Büyüme Eğrisi (Equity Curve) · son bakiye {fmt_px(m['Son Bakiye (TL)'], wallet, 2)}", "blue")
            st.plotly_chart(charts.equity_curve_chart(bt), width="stretch", config={"displaylogo": False})
        b1, b2 = st.columns([2, 3])
        with b1, st.container(key="card_bt_bars"):
            section("İşlem Başına Getiri", "green")
            if bt.trades.empty:
                st.caption("Test döneminde kapanan işlem yok.")
            else:
                st.plotly_chart(charts.trade_return_bars(bt.trades), width="stretch", config={"displayModeBar": False})
        with b2, st.container(key="card_bt_trades"):
            section("Kapanan İşlemler", "amber")
            st.dataframe(bt.trades.iloc[::-1], hide_index=True, width="stretch", height=260, column_config={
                "Entry_Price": st.column_config.NumberColumn("Giriş", format="%.4g"),
                "Exit_Price": st.column_config.NumberColumn("Çıkış", format="%.4g"),
                "PnL": st.column_config.NumberColumn(f"K/Z ({wallet})", format="%+.2f"),
                "Return_Pct": st.column_config.NumberColumn("Getiri %", format="%+.2f"),
            })

# =========================================================================== #
# SEKME 5 — Gemini AI Baş Analist & Yatırımcı Ligi
# =========================================================================== #
bt_ctx = ss.get("bt", {})
context = build_context(
    symbol, df, anomaly, fc, mc,
    backtest=bt_ctx.get("result") if bt_ctx.get("symbol") == symbol else None,
    portfolio=build_portfolio_context(pv, positions, trades, decisions),
)

with tab5:
    chat_col, league_col = st.columns([3, 2])
    with chat_col, st.container(key="card_chat"):
        status = (badge(f"BAĞLI · {analyst.model}", "green") if analyst.available
                  else badge("ÇEVRİMDIŞI · kural tabanlı yedek", "amber"))
        section(f"Baş Analist · {short(symbol)} + '{user}' portföyü", "purple", right=status)
        chats: dict = ss.setdefault("chats", {})
        history: list[dict] = chats.setdefault(user, [])
        quick = [f"{short(symbol)} için genel görüşün nedir?", "Stop-Loss ve Take-Profit seviyelerim mantıklı mı?",
                 "TL ve USD cüzdanımı kur riskine göre değerlendir.", "Portföyümde yoğunlaşma riski var mı?"]
        qc = st.columns(len(quick))
        clicked = next((q for c, q in zip(qc, quick) if c.button(q, width="stretch", key=f"q_{q}")), None)
        box = st.container(height=500)
        prompt = st.chat_input(f"{short(symbol)}, portföy, kur veya risk hakkında sorun...")
        question = prompt or clicked
        with box:
            if not history and not question:
                st.markdown('<div class="term-sub">Analist; seçili varlığın teknik indikatörlerini, Isolation Forest '
                            'skorunu, hibrit tahmini, Monte Carlo VaR sonuçlarını ve TL/USD cüzdanlarınızı görür.</div>',
                            unsafe_allow_html=True)
            for msg_ in history:
                with st.chat_message(msg_["role"], avatar="🧑‍💼" if msg_["role"] == "user" else "🤖"):
                    st.markdown(msg_["content"])
            if question:
                history.append({"role": "user", "content": question})
                with st.chat_message("user", avatar="🧑‍💼"):
                    st.markdown(question)
                with st.chat_message("assistant", avatar="🤖"):
                    with st.spinner("Baş Analist düşünüyor..."):
                        r = analyst.ask(question, context)
                    text = r.text if r.source == "gemini" or not r.error else f"{r.text}\n\n_({r.error})_"
                    st.markdown(text)
                history.append({"role": "assistant", "content": text})
        cc1, cc2 = st.columns(2)
        if history and cc1.button("Sohbeti temizle", width="stretch"):
            chats[user] = []
            analyst.reset_chat()
            st.rerun()
        if cc2.button("📋  Günlük Portföy Raporu Üret", type="primary", width="stretch"):
            with st.spinner("Günlük portföy raporu hazırlanıyor..."):
                ss["report"] = (user, analyst.portfolio_report(context))
        rep_state = ss.get("report")
        if rep_state and rep_state[0] == user:
            rep = rep_state[1]
            src = badge(f"Gemini · {rep.model}", "purple") if rep.source == "gemini" else badge("Kural tabanlı", "amber")
            st.markdown(f'<div class="sec">Günlük Portföy Raporu · {user} {src}</div>', unsafe_allow_html=True)
            with st.container(height=420):
                st.markdown(rep.text)
            st.download_button("Raporu indir (.md)", rep.text.encode("utf-8"), mime="text/markdown", width="stretch",
                               file_name=f"Gunluk_Portfoy_Raporu_{user}_{datetime.now():%Y%m%d}.md")

    with league_col, st.container(key="card_league"):
        board = trader.get_leaderboard(usdtry=usdtry, price_provider=last_price)
        section(f"Yatırımcı Ligi · {len(board)} oyuncu", "amber", right=badge(f"canlı kur {usdtry:.4f}", "green"))
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        view_b = board.assign(
            Sıra=board["rank"].map(lambda r: medals.get(r, f"#{r}")),
            Yatırımcı=board["username"].map(lambda u: f"{u}  ← sen" if u == user else u),
        )[["Sıra", "Yatırımcı", "net_worth_tl", "net_worth_usd", "return_pct", "open_positions", "trade_count"]]
        st.dataframe(view_b, hide_index=True, width="stretch", column_config={
            "net_worth_tl": st.column_config.NumberColumn("Net Varlık (₺)", format="%.0f"),
            "net_worth_usd": st.column_config.NumberColumn("Net Varlık ($)", format="%.0f"),
            "return_pct": st.column_config.NumberColumn("Getiri %", format="%+.2f"),
            "open_positions": st.column_config.NumberColumn("Poz."),
            "trade_count": st.column_config.NumberColumn("İşlem"),
        })
        st.plotly_chart(charts.leaderboard_chart(board, user), width="stretch", config={"displayModeBar": False})
        my = board.set_index("username").loc[user]
        st.markdown(f'<div class="term-sub">Senin sıran: <b style="color:#E2E8F0">{int(my["rank"])}/{len(board)}</b> · '
                    'net varlık = TL + USD × canlı kur + açık pozisyonların güncel değeri · getiri kur etkisinden '
                    'arındırılmış başlangıç bakiyesine göre.</div>', unsafe_allow_html=True)
        with st.expander("Analistin gördüğü veri (JSON bağlamı)"):
            st.code(json.dumps(context, ensure_ascii=False, indent=2), language="json")

st.markdown(f'<div class="term-sub" style="text-align:center;margin-top:18px">{DISCLAIMER}</div>',
            unsafe_allow_html=True)
