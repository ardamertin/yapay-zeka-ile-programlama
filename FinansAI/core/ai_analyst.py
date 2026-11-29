"""
core/ai_analyst.py
Gemini (google-genai, `gemini-2.5-flash`) tabanlı "Baş Analist".

Teknik indikatörleri, Isolation Forest anomali skorunu, Hibrit AI tahminini, Monte Carlo
VaR/CVaR sonuçlarını (ve varsa backtest metriklerini) yapılandırılmış bir bağlama dönüştürür;
Gemini'den Türkçe, profesyonel strateji yorumu ve soru-cevap desteği alır.

- API anahtarı proje kökündeki `.env` dosyasından (`GEMINI_API_KEY`) okunur.
- Model `GEMINI_MODEL` ile değiştirilebilir (varsayılan gemini-2.5-flash). Model hesapta
  kapalıysa (404 NOT_FOUND) sırayla `FALLBACK_MODELS` denenir ve çalışan model hatırlanır.
- Kütüphane/anahtar yoksa veya API hata verirse kural tabanlı Türkçe özet döner;
  uygulama asla bu modül yüzünden çökmez.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "gemini-2.5-flash"
# gemini-2.5-flash yeni API anahtarlarına kapatıldığında kullanılacak yedekler
FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash")

try:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:  # pragma: no cover
    pass

try:
    from google import genai
    from google.genai import types

    _HAS_GENAI = True
except ImportError:  # pragma: no cover
    _HAS_GENAI = False


SYSTEM_INSTRUCTION = """Sen küresel çoklu varlık (Borsa İstanbul, ABD hisseleri, küresel endeksler, emtia,
döviz, kripto) konusunda uzman, kurumsal bir algoritmik trade platformunun Baş Analistisin.
Sana JSON formatında nicel model çıktıları verilecek:
teknik indikatörler, Isolation Forest anomali skoru, XGBoost+LSTM hibrit fiyat tahmini,
Monte Carlo %95 VaR/CVaR ve (varsa) backtest metrikleri.

Kurallar:
- Yalnızca Türkçe, net ve profesyonel yaz. Sayıları verilen bağlamdan al; uydurma veri kullanma.
- Model belirsizliğini dürüstçe belirt (ör. yön doğruluğu %50 civarındaysa sinyal zayıftır).
- Anomali tespit edildiyse bunu öne çıkar ve alım riskini vurgula.
- Fiyatları bağlamdaki `para_birimi` ile yaz; TL ve USD cüzdanlarını ve USD/TRY kur riskini ayrı değerlendir.
- Yanıtın sonunda tek satırlık "Yatırım tavsiyesi değildir." uyarısı bulunsun.
"""

ANALYSIS_PROMPT = """Aşağıdaki verilere göre {ticker} için strateji raporu hazırla.
Başlıklar: **Özet** (tek paragraf, net görüş: AL / TUT / SAT / BEKLE), **Teknik Görünüm**,
**Anomali & Piyasa Mikroyapısı**, **Model Tahmini**, **Risk (VaR/CVaR)**, **Strateji**
(giriş, Stop-Loss, Take-Profit seviyeleri ve pozisyon büyüklüğü önerisi).

VERİ:
```json
{context}
```"""


# --------------------------------------------------------------------------- #
# Bağlam oluşturma
# --------------------------------------------------------------------------- #
def _num(x: Any, nd: int = 4) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if np.isfinite(v) else None


def build_context(
    ticker: str,
    indicators: pd.DataFrame,
    anomaly: pd.DataFrame | None = None,
    forecast=None,
    monte_carlo=None,
    backtest=None,
    portfolio: dict | None = None,
) -> dict:
    """Model çıktılarını Gemini'ye gönderilecek sade, JSON uyumlu sözlüğe çevirir."""
    from core.global_assets import asset_info

    info = asset_info(ticker)
    last = indicators.iloc[-1]
    close = float(last["Close"])
    ctx: dict[str, Any] = {
        "hisse": ticker,
        "varlik_adi": info.name,
        "varlik_sinifi": info.category,
        "para_birimi": info.quote_currency,
        "islem_cuzdani": info.wallet_currency,
        "tarih": str(pd.Timestamp(indicators.index[-1]).date()),
        "son_kapanis": _num(close, 2),
        "getiri_5g_pct": _num((close / indicators["Close"].iloc[-6] - 1) * 100, 2) if len(indicators) > 5 else None,
        "getiri_20g_pct": _num((close / indicators["Close"].iloc[-21] - 1) * 100, 2) if len(indicators) > 20 else None,
        "teknik": {
            "RSI_14": _num(last.get("RSI"), 2),
            "MACD": _num(last.get("MACD")),
            "MACD_Sinyal": _num(last.get("MACD_Signal")),
            "MACD_Histogram": _num(last.get("MACD_Hist")),
            "Bollinger_%B": _num(last.get("BB_PctB"), 3),
            "Bollinger_Genislik": _num(last.get("BB_Width"), 3),
            "EMA_9": _num(last.get("EMA_9"), 2),
            "EMA_21": _num(last.get("EMA_21"), 2),
            "ATR_14": _num(last.get("ATR_14"), 2),
            "Yillik_Volatilite_pct": _num(last.get("Volatility_Ann", np.nan) * 100, 2),
        },
    }
    if anomaly is not None and "Anomaly_Score" in anomaly:
        recent = anomaly.tail(20)
        ctx["anomali"] = {
            "son_gun_skor_0_1": _num(anomaly["Anomaly_Score"].dropna().iloc[-1], 3),
            "son_gun_anomali": bool(anomaly["Is_Anomaly"].iloc[-1]),
            "son_gun_tur": str(anomaly["Anomaly_Type"].iloc[-1]) or None,
            "son_20_gun_anomali_sayisi": int(recent["Is_Anomaly"].sum()),
            "son_anomaliler": [
                {"tarih": str(d.date()), "tur": t, "skor": _num(s, 3)}
                for d, t, s in anomaly[anomaly["Is_Anomaly"]][["Anomaly_Type", "Anomaly_Score"]]
                .tail(3).itertuples()
            ],
        }
    if forecast is not None:
        fc = forecast.forecast
        hyb = forecast.metrics.get("Hybrid", {})
        ctx["hibrit_tahmin"] = {
            "ufuk_gun": int(forecast.horizon),
            "ertesi_gun_fiyat": _num(fc["Hybrid"].iloc[0], 2),
            "ufuk_sonu_fiyat": _num(fc["Hybrid"].iloc[-1], 2),
            "ufuk_beklenen_getiri_pct": _num(forecast.expected_return * 100, 2),
            "model_agirliklari": {k: _num(v, 3) for k, v in forecast.weights.items()},
            "dogrulama_yon_dogrulugu_pct": _num(hyb.get("Directional_Acc"), 1),
            "dogrulama_RMSE": _num(hyb.get("RMSE"), 3),
            "dogrulama_MAPE_pct": _num(hyb.get("MAPE"), 2),
        }
    if monte_carlo is not None:
        mc = monte_carlo
        c = int(round(mc.confidence * 100))
        ctx["monte_carlo"] = {
            "senaryo": int(mc.paths.shape[0]),
            "ufuk_gun": int(mc.paths.shape[1] - 1),
            f"VaR_{c}_pct": _num(mc.var * 100, 2),
            f"CVaR_{c}_pct": _num(mc.cvar * 100, 2),
            "beklenen_getiri_pct": _num(mc.expected_return * 100, 2),
            "zarar_olasiligi_pct": _num(mc.prob_loss * 100, 1),
            "P5_fiyat": _num(mc.percentiles["P5"].iloc[-1], 2),
            "P95_fiyat": _num(mc.percentiles["P95"].iloc[-1], 2),
        }
    if backtest is not None:
        ctx["backtest"] = {k: _num(v, 2) for k, v in backtest.metrics.items()}
    if portfolio:
        ctx["portfoy"] = portfolio
    return ctx


PORTFOLIO_PROMPT = """Aşağıdaki sanal portföy ve seçili hisse model verilerine göre
{tarih} tarihli **Günlük Portföy Raporu** hazırla.
Başlıklar: **Yönetici Özeti** (3-4 cümle), **Portföy Durumu** (özsermaye, nakit oranı, getiri),
**Açık Pozisyonlar** (her biri için kâr/zarar, Stop-Loss ve Take-Profit mesafesi),
**Otonom Bot Kararları** (son kararların yorumu), **Risk Değerlendirmesi** (VaR, anomali devre kesici,
yoğunlaşma riski), **Yarın İçin Aksiyon Planı** (madde madde).

VERİ:
```json
{context}
```"""


def _records(df: pd.DataFrame | None, cols: list[str], max_rows: int) -> list[dict]:
    """DataFrame'in son satırlarını JSON uyumlu sözlük listesine çevirir."""
    if df is None or len(df) == 0:
        return []
    out = []
    for _, row in df[[c for c in cols if c in df.columns]].tail(max_rows).iterrows():
        rec: dict[str, Any] = {}
        for k, v in row.items():
            if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
                rec[k] = _num(v, 4)
            else:
                rec[k] = None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)
        out.append(rec)
    return out


def build_portfolio_context(
    summary: dict,
    positions: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
    decisions: pd.DataFrame | None = None,
    max_rows: int = 10,
) -> dict:
    """
    Sanal portföy durumunu Gemini bağlamına çevirir.
    summary: PaperTrader.portfolio_value çıktısı · positions: isteğe bağlı last_price,
    market_value, unrealized_pnl, unrealized_pct sütunlarıyla zenginleştirilmiş pozisyon tablosu.
    """
    equity = summary.get("total_equity") or 0.0
    return {
        "kullanici": summary.get("username"),
        "usdtry_kur": _num(summary.get("usdtry"), 4),
        "tl_bakiye": _num(summary.get("tl_balance"), 2),
        "usd_bakiye": _num(summary.get("usd_balance"), 2),
        "ozsermaye_TL": _num(equity, 2),
        "nakit_TL": _num(summary.get("cash"), 2),
        "nakit_orani_pct": _num(summary.get("cash", 0) / equity * 100, 1) if equity else None,
        "piyasa_degeri_TL": _num(summary.get("market_value"), 2),
        "toplam_getiri_pct": _num(summary.get("total_return_pct"), 2),
        "acik_pozisyon_sayisi": int(summary.get("open_positions", 0)),
        "pozisyonlar": _records(positions, ["ticker", "currency", "quantity", "avg_price", "last_price", "market_value",
                                            "unrealized_pnl", "unrealized_pct", "stop_loss", "take_profit"], 30),
        "son_islemler": _records(trades, ["timestamp", "ticker", "currency", "side", "quantity", "price",
                                          "realized_pnl", "reason"], max_rows),
        "son_kararlar": _records(decisions, ["timestamp", "ticker", "action", "fraction", "reason"], max_rows),
    }


# --------------------------------------------------------------------------- #
# Analist
# --------------------------------------------------------------------------- #
@dataclass
class AnalystResponse:
    text: str
    source: str                 # "gemini" | "fallback"
    model: str | None = None
    error: str | None = None


class GeminiAnalyst:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        temperature: float = 0.4,
        max_output_tokens: int = 8192,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.client = None
        self._chat = None
        self._chat_context: dict | None = None
        self.init_error: str | None = None

        if not _HAS_GENAI:
            self.init_error = "google-genai kurulu değil (pip install google-genai)."
        elif not self.api_key:
            self.init_error = "GEMINI_API_KEY bulunamadı (.env dosyasını kontrol edin)."
        else:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as exc:  # pragma: no cover
                self.init_error = f"Gemini istemcisi başlatılamadı: {exc}"
        if self.init_error:
            logger.warning(self.init_error)

    @property
    def available(self) -> bool:
        return self.client is not None

    def _config(self):
        return types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=self.temperature,
            max_output_tokens=self.max_output_tokens,
        )

    @staticmethod
    def _is_model_unavailable(exc: Exception) -> bool:
        msg = str(exc)
        return getattr(exc, "code", None) == 404 or "NOT_FOUND" in msg or "no longer available" in msg

    @staticmethod
    def _is_transient(exc: Exception) -> bool:
        """Aşırı yük / kota gibi geçici hatalar (429, 500, 503)."""
        msg = str(exc)
        return getattr(exc, "code", None) in (429, 500, 503) or any(
            s in msg for s in ("UNAVAILABLE", "RESOURCE_EXHAUSTED", "INTERNAL", "high demand")
        )

    def _retry(self, fn, attempts: int = 4, base_delay: float = 2.0):
        """Geçici hatalarda üstel bekleme ile yeniden dener (2, 4, 8 sn)."""
        for i in range(attempts):
            try:
                return fn()
            except Exception as exc:
                if i == attempts - 1 or not self._is_transient(exc):
                    raise
                delay = base_delay * 2**i
                logger.warning("Gemini geçici hata (%s); %.0f sn sonra yeniden denenecek.", exc, delay)
                time.sleep(delay)

    def _with_model_fallback(self, call):
        """`call(model)` çalıştırır; geçici hatada yeniden dener, model kapalıysa yedeklere geçer."""
        candidates = [self.model] + [m for m in FALLBACK_MODELS if m != self.model]
        last_exc: Exception | None = None
        for m in candidates:
            try:
                result = self._retry(lambda: call(m))
            except Exception as exc:
                if not self._is_model_unavailable(exc):
                    raise
                logger.warning("Gemini modeli kullanılamıyor (%s), yedek deneniyor.", m)
                last_exc = exc
                continue
            if m != self.model:
                logger.info("Gemini modeli %s → %s olarak güncellendi.", self.model, m)
                self.model = m
            return result
        raise last_exc  # type: ignore[misc]

    # ------------------------------------------------------------------ #
    def _generate(self, prompt: str, fallback_text) -> AnalystResponse:
        """Tek seferlik içerik üretimi; hata olursa `fallback_text()` döner."""
        if not self.available:
            return AnalystResponse(fallback_text(), "fallback", error=self.init_error)
        try:
            resp = self._with_model_fallback(
                lambda m: self.client.models.generate_content(model=m, contents=prompt, config=self._config())
            )
            text = (resp.text or "").strip()
            if not text:
                raise RuntimeError("Gemini boş yanıt döndürdü.")
            return AnalystResponse(text, "gemini", model=self.model)
        except Exception as exc:
            logger.warning("Gemini üretimi başarısız: %s", exc)
            return AnalystResponse(fallback_text(), "fallback", error=str(exc))

    def analyze(self, context: dict) -> AnalystResponse:
        """Bağlama göre tam hisse strateji raporu üretir."""
        prompt = ANALYSIS_PROMPT.format(
            ticker=context.get("hisse", ""), context=json.dumps(context, ensure_ascii=False, indent=2)
        )
        return self._generate(prompt, lambda: fallback_analysis(context))

    def portfolio_report(self, context: dict) -> AnalystResponse:
        """`portfoy` anahtarı içeren bağlamla Günlük Portföy Raporu üretir."""
        prompt = PORTFOLIO_PROMPT.format(
            tarih=context.get("tarih", ""), context=json.dumps(context, ensure_ascii=False, indent=2)
        )
        return self._generate(prompt, lambda: fallback_portfolio_report(context))

    def ask(self, question: str, context: dict | None = None) -> AnalystResponse:
        """
        Soru-cevap. Bağlam değiştiğinde sohbet oturumu sıfırlanır ve yeni veriler
        ilk mesajla modele verilir; aynı bağlamda önceki sorular hatırlanır.
        """
        if not self.available:
            return AnalystResponse(
                "Gemini bağlantısı yok; soru-cevap için geçerli bir GEMINI_API_KEY gerekli.\n\n"
                + (fallback_analysis(context) if context else ""),
                "fallback",
                error=self.init_error,
            )
        try:
            if self._chat is None or (context is not None and context != self._chat_context):
                self._chat = self.client.chats.create(model=self.model, config=self._config())
                self._chat_context = context
                if context is not None:
                    question = (
                        "Güncel model verileri (sonraki sorularda da referans al):\n```json\n"
                        + json.dumps(context, ensure_ascii=False)
                        + "\n```\n\nSoru: " + question
                    )
            resp = self._retry(lambda: self._chat.send_message(question))
            return AnalystResponse((resp.text or "").strip(), "gemini", model=self.model)
        except Exception as exc:
            logger.warning("Gemini soru-cevap başarısız: %s", exc)
            return AnalystResponse(f"Gemini yanıt veremedi: {exc}", "fallback", error=str(exc))

    def reset_chat(self) -> None:
        self._chat, self._chat_context = None, None


# --------------------------------------------------------------------------- #
# Kural tabanlı yedek analiz
# --------------------------------------------------------------------------- #
def fallback_analysis(context: dict) -> str:
    """Gemini erişilemezken kullanılan deterministik Türkçe özet."""
    t = context.get("teknik", {})
    lines = [f"**{context.get('hisse', '')} — Kural Tabanlı Özet** ({context.get('tarih', '')})", ""]
    score = 0

    rsi = t.get("RSI_14")
    if rsi is not None:
        if rsi > 70:
            lines.append(f"- RSI {rsi:.1f}: aşırı alım bölgesi, geri çekilme riski.")
            score -= 1
        elif rsi < 30:
            lines.append(f"- RSI {rsi:.1f}: aşırı satım bölgesi, tepki yükselişi olası.")
            score += 1
        else:
            lines.append(f"- RSI {rsi:.1f}: nötr bölge.")
    if t.get("EMA_9") and t.get("EMA_21"):
        up = t["EMA_9"] > t["EMA_21"]
        lines.append(f"- EMA(9) {'>' if up else '<'} EMA(21): kısa vadeli trend {'pozitif' if up else 'negatif'}.")
        score += 1 if up else -1
    if t.get("MACD_Histogram") is not None:
        pos = t["MACD_Histogram"] > 0
        lines.append(f"- MACD histogramı {'pozitif' if pos else 'negatif'}.")
        score += 1 if pos else -1

    anom = context.get("anomali")
    if anom:
        if anom.get("son_gun_anomali"):
            lines.append(f"- ⚠️ Son gün anomali tespit edildi ({anom.get('son_gun_tur')}); alım bloklanmalı.")
            score -= 2
        else:
            lines.append(f"- Anomali skoru {anom.get('son_gun_skor_0_1')}: olağan dışı hareket yok.")

    fc = context.get("hibrit_tahmin")
    if fc:
        r = fc.get("ufuk_beklenen_getiri_pct") or 0.0
        lines.append(
            f"- Hibrit model {fc.get('ufuk_gun')} günde %{r:.2f} getiri bekliyor "
            f"(doğrulama yön doğruluğu %{fc.get('dogrulama_yon_dogrulugu_pct')})."
        )
        score += 1 if r > 0 else -1

    mc = context.get("monte_carlo")
    if mc:
        var = next((v for k, v in mc.items() if k.startswith("VaR")), None)
        cvar = next((v for k, v in mc.items() if k.startswith("CVaR")), None)
        lines.append(
            f"- Monte Carlo: %95 VaR %{var}, CVaR %{cvar}, zarar olasılığı %{mc.get('zarar_olasiligi_pct')}."
        )

    view = "AL" if score >= 2 else "SAT" if score <= -2 else "BEKLE / TUT"
    lines += ["", f"**Görüş:** {view} (skor {score:+d})", "", "_Yatırım tavsiyesi değildir._"]
    return "\n".join(lines)


def fallback_portfolio_report(context: dict) -> str:
    """Gemini erişilemezken kural tabanlı günlük portföy raporu."""
    p = context.get("portfoy") or {}
    lines = [f"**Günlük Portföy Raporu — Kural Tabanlı** ({context.get('tarih', '')})", ""]
    if p:
        lines += [
            f"- Özsermaye: {p.get('ozsermaye_TL') or 0:,.2f} TL · Toplam getiri: %{p.get('toplam_getiri_pct') or 0:.2f}",
            f"- Nakit: {p.get('nakit_TL') or 0:,.2f} TL (%{p.get('nakit_orani_pct') or 0:.1f}) · "
            f"Açık pozisyon: {p.get('acik_pozisyon_sayisi', 0)}",
        ]
        for pos in p.get("pozisyonlar", []):
            pct = pos.get("unrealized_pct")
            pct_txt = f" · K/Z %{pct:+.2f}" if isinstance(pct, (int, float)) else ""
            lines.append(
                f"  - {pos.get('ticker')}: {pos.get('quantity')} adet @ {pos.get('avg_price')}{pct_txt} "
                f"(SL {pos.get('stop_loss')}, TP {pos.get('take_profit')})"
            )
        counts: dict[str, int] = {}
        for d in p.get("son_kararlar", []):
            counts[d.get("action", "?")] = counts.get(d.get("action", "?"), 0) + 1
        if counts:
            lines.append("- Son bot kararları: " + ", ".join(f"{k}×{v}" for k, v in counts.items()))
    else:
        lines.append("- Portföy verisi yok.")
    if context.get("teknik"):
        lines += ["", "**Seçili Hisse**", fallback_analysis(context)]
    else:
        lines += ["", "_Yatırım tavsiyesi değildir._"]
    return "\n".join(lines)
