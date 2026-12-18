"""Yapay zekâ motoru: hibrit tahmin, Monte Carlo risk konisi, anomali tespiti, XAI ve Markowitz optimizasyonu."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
# scikit-learn ve SciPy yalnızca kullanıldıkları fonksiyonlarda yüklenir: sunucunun soğuk açılışı ~5 sn kısalır.

from backend.core.config import DISCLAIMER, settings

TRADING_DAYS = 252


class AIEngineError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# --------------------------------------------------------------------------- biçimlendirme
def tr_number(value: float, digits: int = 2) -> str:
    """Türkçe sayı biçimi: binlik nokta, ondalık virgül (1.234,56)."""
    text = f"{abs(value):,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-{text}" if value < 0 else text


MINUS_SIGN = "\u2212"


def tr_pct(value: float, digits: int = 2, signed: bool = False) -> str:
    """Türkçe yüzde biçimi: %4,25 / −%3,10 / +%1,20 (eksi işareti U+2212; sıfıra yuvarlanan değer işaretsiz)."""
    body = tr_number(abs(value), digits)
    if body.strip("0,") == "":
        return f"%{body}"
    sign = MINUS_SIGN if value < 0 else ("+" if signed and value > 0 else "")
    return f"{sign}%{body}"


_ONES = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
# İyelik + bulunma eki ("'inde") okunuşun son kelimesine göre seçilir: %73'ünde, %40'ında, %55'inde
_LOCATIVE = {
    "sıfır": "ında", "bir": "inde", "iki": "sinde", "üç": "ünde", "dört": "ünde", "beş": "inde", "altı": "sında",
    "yedi": "sinde", "sekiz": "inde", "dokuz": "unda", "on": "unda", "yirmi": "sinde", "otuz": "unda", "kırk": "ında",
    "elli": "sinde", "altmış": "ında", "yetmiş": "inde", "seksen": "inde", "doksan": "ında", "yüz": "ünde", "bin": "inde",
}


def _last_spoken_word(digits: str) -> str:
    n = int(digits or "0")
    if n == 0:
        return "sıfır"
    if n % 10:
        return _ONES[n % 10]
    if n % 100:
        return _TENS[(n // 10) % 10]
    return "yüz" if n % 1000 else "bin"


def tr_pct_locative(value: float, digits: int = 1) -> str:
    """"%73,4'ünde" biçimi: yüzde ve okunuşa uygun "-inde" eki (ondalıkta son okunan kelime virgülden sonrakidir)."""
    text = tr_pct(value, digits)
    number = text.lstrip(MINUS_SIGN + "+%")
    integer, _, fraction = number.replace(".", "").partition(",")
    return f"{text}'{_LOCATIVE[_last_spoken_word(fraction if fraction else integer)]}"


def _round(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def _largest_remainder(values: list[float], total: int = 100) -> list[int]:
    s = sum(values)
    if s <= 0:
        values = [1.0] * len(values)
        s = float(len(values))
    raw = [v / s * total for v in values]
    floors = [math.floor(r) for r in raw]
    remainder = total - sum(floors)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - floors[i], reverse=True)
    for i in order[:remainder]:
        floors[i] += 1
    return floors


def _future_times(last: pd.Timestamp, horizon: int, continuous: bool) -> list[str]:
    start = last + pd.Timedelta(days=1)
    dates = pd.date_range(start, periods=horizon, freq="D") if continuous else pd.bdate_range(start, periods=horizon)
    return [d.strftime("%Y-%m-%d") for d in dates]


def _has_weekends(index: pd.DatetimeIndex) -> bool:
    return bool((pd.DatetimeIndex(index).day_of_week >= 5).sum() > len(index) * 0.1)


def _require(df: pd.DataFrame, minimum: int) -> pd.Series:
    if df is None or len(df) < minimum:
        raise AIEngineError(f"Analiz için en az {minimum} veri noktası gerekir; mevcut: {0 if df is None else len(df)}.")
    return df["Close"].astype(float)


# --------------------------------------------------------------------------- 1) hibrit tahmin + Monte Carlo
def _holt_trend(series: np.ndarray, alpha: float = 0.3, beta: float = 0.1) -> float:
    level, trend = series[0], series[1] - series[0]
    for x in series[1:]:
        prev_level = level
        level = alpha * x + (1 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
    return float(trend)


def forecast(
    df: pd.DataFrame,
    horizon: int = 30,
    simulations: int | None = None,
    investment: float | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    close = _require(df, 60)
    simulations = simulations or settings.monte_carlo_simulations
    log_price = np.log(close.to_numpy())
    returns = np.diff(log_price)
    sigma = float(returns[-120:].std(ddof=1))
    hist_mu = float(returns[-120:].mean())

    window = log_price[-60:]
    reg_slope = float(np.polyfit(np.arange(len(window)), window, 1)[0])
    holt_slope = _holt_trend(log_price[-90:])
    ema9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
    ema21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
    momentum_slope = float(np.log(ema9 / ema21)) / 10.0

    components = {"regresyon": reg_slope, "holt": holt_slope, "momentum": momentum_slope, "tarihsel": hist_mu}
    weights = {"regresyon": 0.35, "holt": 0.30, "momentum": 0.15, "tarihsel": 0.20}
    drift = sum(components[k] * weights[k] for k in weights)
    drift = float(np.clip(drift, -0.5 * sigma, 0.5 * sigma))

    last_price = float(close.iloc[-1])
    rng = np.random.default_rng(seed)
    # Kalın kuyruklu şoklar (Student-t, df=5) birim varyansa ölçeklenir
    shocks = rng.standard_t(5, size=(simulations, horizon)) / math.sqrt(5 / 3)
    paths = last_price * np.exp(np.cumsum(drift + sigma * shocks, axis=1))

    times = _future_times(close.index[-1], horizon, _has_weekends(close.index))
    pct = np.percentile(paths, [5, 25, 50, 75, 95], axis=0)
    cone = [
        {"time": t, "p5": _round(pct[0, i], 6), "p25": _round(pct[1, i], 6), "p50": _round(pct[2, i], 6),
         "p75": _round(pct[3, i], 6), "p95": _round(pct[4, i], 6)}
        for i, t in enumerate(times)
    ]
    trend_line = [{"time": t, "value": _round(last_price * math.exp(drift * (i + 1)), 6)} for i, t in enumerate(times)]

    terminal_ret = paths[:, -1] / last_price - 1
    q5 = float(np.percentile(terminal_ret, 5))
    var95 = max(0.0, -q5)
    tail = terminal_ret[terminal_ret <= q5]
    cvar95 = max(0.0, -float(tail.mean())) if tail.size else var95
    daily_var95 = max(0.0, -float(np.percentile(returns[-250:], 5)))
    expected_ret = float(np.median(terminal_ret))
    prob_up = float((terminal_ret > 0).mean())

    if expected_ret > 0.02:
        trend, trend_text = "yukselis", "Yükseliş"
    elif expected_ret < -0.02:
        trend, trend_text = "dusus", "Düşüş"
    else:
        trend, trend_text = "yatay", "Yatay"

    risk: dict[str, Any] = {
        "confidence_level": 0.95,
        "var_95_pct": _round(var95 * 100),
        "cvar_95_pct": _round(cvar95 * 100),
        "daily_var_95_pct": _round(daily_var95 * 100),
        "annual_volatility_pct": _round(sigma * math.sqrt(TRADING_DAYS) * 100),
    }
    if investment:
        risk["investment"] = _round(investment, 2)
        risk["var_95_amount"] = _round(investment * var95, 2)
        risk["cvar_95_amount"] = _round(investment * cvar95, 2)

    summary = (
        f"{horizon} günlük ufukta simüle edilen senaryoların {tr_pct_locative(prob_up * 100, 1)} yükseliş var. "
        f"Medyan senaryoda getiri {tr_pct(expected_ret * 100, signed=True)}. "
        f"%95 güven düzeyinde riske maruz değer (VaR) {tr_pct(var95 * 100)}"
        + (f" ({tr_number(investment * var95)} tutarında olası kayıp)." if investment else ".")
    )
    sample_idx = rng.choice(simulations, size=min(20, simulations), replace=False)
    return {
        "last_price": _round(last_price, 6),
        "horizon_days": horizon,
        "simulations": simulations,
        "trend": trend,
        "trend_label": trend_text,
        "expected_price": _round(last_price * (1 + expected_ret), 6),
        "expected_return_pct": _round(expected_ret * 100),
        "probability_up_pct": _round(prob_up * 100),
        "daily_drift": _round(drift, 8),
        "daily_volatility": _round(sigma, 8),
        "model_components": {k: _round(v, 8) for k, v in components.items()},
        "model_weights": weights,
        "trend_line": trend_line,
        "risk_cone": cone,
        "sample_paths": [[_round(x, 6) for x in paths[i]] for i in sample_idx],
        "risk": risk,
        "summary": summary,
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------- 2) anomali tespiti
def detect_anomalies(df: pd.DataFrame, contamination: float = 0.03, time_format=None) -> dict[str, Any]:
    _require(df, 40)
    data = df.copy()
    close = data["Close"].astype(float)
    feats = pd.DataFrame(index=data.index)
    feats["ret"] = np.log(close).diff()
    feats["range"] = (data["High"] - data["Low"]) / close
    feats["gap"] = data["Open"] / close.shift(1) - 1
    has_volume = bool((data["Volume"] > 0).mean() > 0.8)
    if has_volume:
        med = data["Volume"].rolling(20, min_periods=5).median()
        feats["vol_ratio"] = np.log((data["Volume"] + 1) / (med + 1))
    feats = feats.replace([np.inf, -np.inf], np.nan).dropna()
    if len(feats) < 30:
        raise AIEngineError("Anomali tespiti için yeterli temiz veri yok.")

    z = (feats - feats.mean()) / feats.std(ddof=0).replace(0, 1)
    from sklearn.ensemble import IsolationForest

    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=42)
    labels = model.fit_predict(z.to_numpy())
    scores = -model.score_samples(z.to_numpy())

    fmt = time_format or (lambda ts: ts.strftime("%Y-%m-%d"))
    s_hi, s_med = np.percentile(scores, 99), np.percentile(scores, 97)
    anomalies, markers = [], []
    for pos in np.where(labels == -1)[0]:
        ts = feats.index[pos]
        row, zr = feats.iloc[pos], z.iloc[pos]
        reasons = []
        if abs(zr["ret"]) > 2:
            reasons.append(("Sert fiyat yükselişi" if row["ret"] > 0 else "Sert fiyat düşüşü") + f" ({tr_pct((math.exp(row['ret']) - 1) * 100, signed=True)})")
        if has_volume and zr["vol_ratio"] > 2:
            reasons.append(f"Hacim patlaması (20 günlük medyanın {tr_number(math.exp(row['vol_ratio']), 1)} katı)")
        elif has_volume and zr["vol_ratio"] < -2:
            reasons.append("Olağan dışı düşük işlem hacmi")
        if zr["range"] > 2:
            reasons.append(f"Aşırı gün içi oynaklık ({tr_pct(row['range'] * 100)} fiyat aralığı)")
        if abs(zr["gap"]) > 2:
            reasons.append(f"Fiyat boşluğu (açılış, önceki kapanışa göre {tr_pct(row['gap'] * 100, signed=True)})")
        if not reasons:
            reasons.append("Çok boyutlu olağan dışı fiyat-hacim davranışı")
        severity = "Yüksek" if scores[pos] >= s_hi else ("Orta" if scores[pos] >= s_med else "Düşük")
        up = row["ret"] >= 0
        t = fmt(ts)
        anomalies.append({
            "time": t,
            "close": _round(close.loc[ts], 6),
            "return_pct": _round((math.exp(row["ret"]) - 1) * 100),
            "score": _round(scores[pos]),
            "severity": severity,
            "reasons": reasons,
        })
        markers.append({
            "time": t,
            "position": "aboveBar" if up else "belowBar",
            "color": "#f59e0b" if severity != "Yüksek" else "#dc2626",
            "shape": "arrowDown" if up else "arrowUp",
            "text": f"Anomali ({severity})",
        })
    return {
        "model": "Isolation Forest",
        "contamination": contamination,
        "observations": int(len(feats)),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
        "markers": markers,
        "summary": f"{len(feats)} gözlem incelendi, {len(anomalies)} olağan dışı hareket tespit edildi.",
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------- 3) XAI karar kırılımı
FACTOR_BASE_WEIGHTS = {
    "trend_momentum": 0.38,
    "volatility_balance": 0.27,
    "volume_anomaly": 0.20,
    "usd_valuation": 0.15,
}
SENTIMENT_WEIGHT = 0.15
SENTIMENT_FULL_CONFIDENCE_ARTICLES = 5
FACTOR_LABELS = {
    "trend_momentum": "Trend Momentumu",
    "volatility_balance": "Volatilite Dengesi",
    "volume_anomaly": "Hacim Anomalisi",
    "usd_valuation": "Dolar Bazlı Değerleme",
    "news_sentiment": "Haber Duygusu",
}


def _rsi(close: pd.Series, period: int = 14) -> float:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain.iloc[-1] / loss.iloc[-1] if loss.iloc[-1] > 0 else np.inf
    return float(100 - 100 / (1 + rs)) if np.isfinite(rs) else 100.0


def explain_decision(
    df: pd.DataFrame,
    currency: str = "USD",
    usdtry: pd.Series | None = None,
    sentiment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Teknik etkenler + (varsa) haber duygusu üzerinden açıklanabilir AL/SAT/TUT kararı."""
    close = _require(df, 60)
    returns = np.log(close).diff().dropna()
    sigma = float(returns[-60:].std(ddof=1)) or 1e-9
    factors: dict[str, dict[str, Any]] = {}

    # Trend momentumu
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    spread = float(np.log(ema9.iloc[-1] / ema21.iloc[-1])) / sigma
    ret20 = float(np.log(close.iloc[-1] / close.iloc[-21])) / (sigma * math.sqrt(20))
    t_score = float(np.tanh(0.6 * spread + 0.4 * ret20))
    cross = "EMA9, EMA21'in üzerinde (yükseliş kesişimi)" if ema9.iloc[-1] > ema21.iloc[-1] else "EMA9, EMA21'in altında (düşüş kesişimi)"
    factors["trend_momentum"] = {"score": t_score, "explanation": f"{cross}; son 20 günlük getiri {tr_pct((math.exp(ret20 * sigma * math.sqrt(20)) - 1) * 100, signed=True)}."}

    # Volatilite dengesi (Bollinger %B + RSI)
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    upper, lower = mid + 2 * std, mid - 2 * std
    width = float(upper.iloc[-1] - lower.iloc[-1])
    pct_b = float((close.iloc[-1] - lower.iloc[-1]) / width) if width > 0 else 0.5
    rsi = _rsi(close)
    v_score = float(np.clip(0.6 * (0.5 - pct_b) * 2 + 0.4 * (50 - rsi) / 50, -1, 1))
    zone = "aşırı alım bölgesine yakın" if pct_b > 0.8 else ("aşırı satım bölgesine yakın" if pct_b < 0.2 else "bant ortasında dengeli")
    factors["volatility_balance"] = {"score": v_score, "explanation": f"Fiyat Bollinger bandında {zone} (%B={tr_number(pct_b)}), RSI(14)={tr_number(rsi, 1)}."}

    # Hacim anomalisi
    vol = df["Volume"].astype(float)
    if (vol.tail(20) > 0).mean() > 0.8:
        ratio = float(vol.tail(5).mean() / max(vol.tail(20).mean(), 1e-9))
        direction = float(np.sign(close.iloc[-1] - close.iloc[-6]))
        h_score = float(np.tanh((ratio - 1) * 2) * direction) if ratio > 1 else float(-0.3 * (1 - ratio) * direction)
        trend_word = "yükselişi" if direction > 0 else "düşüşü"
        h_text = f"Son 5 günlük ortalama hacim, 20 günlük ortalamanın {tr_number(ratio)} katı; hacim fiyat {trend_word} {'destekliyor' if ratio > 1 else 'zayıf destekliyor'}."
    else:
        h_score, h_text = 0.0, "Bu varlık için güvenilir hacim verisi bulunmadığından etken nötr kabul edildi."
    factors["volume_anomaly"] = {"score": h_score, "explanation": h_text}

    # Dolar bazlı değerleme
    if currency == "TRY" and usdtry is not None and len(usdtry) > 0:
        rate = usdtry.reindex(close.index.union(usdtry.index)).sort_index().ffill().reindex(close.index)
        usd_price = (close / rate).dropna()
        basis = "dolar bazlı fiyat"
    else:
        usd_price = close
        basis = "fiyat"
    lookback = usd_price.tail(min(len(usd_price), TRADING_DAYS))
    deviation = float(usd_price.iloc[-1] / lookback.mean() - 1)
    u_score = float(np.tanh(-deviation * 4))
    factors["usd_valuation"] = {"score": u_score, "explanation": f"Güncel {basis}, {len(lookback)} günlük ortalamasına göre {tr_pct(deviation * 100, signed=True)} {'primli' if deviation > 0 else 'iskontolu'}."}

    base_weights = dict(FACTOR_BASE_WEIGHTS)
    if sentiment is not None:
        count = int(sentiment.get("article_count") or 0)
        coverage = min(1.0, count / SENTIMENT_FULL_CONFIDENCE_ARTICLES)
        s_score = float(np.clip(float(sentiment.get("score") or 0.0) / 100.0, -1, 1)) * coverage
        if count:
            s_text = (f"{count} güncel haberin duygu skoru {tr_number(float(sentiment.get('score') or 0), 1)} / 100 "
                      f"({sentiment.get('label', 'Nötr')}); {sentiment.get('positive_count', 0)} olumlu, "
                      f"{sentiment.get('negative_count', 0)} olumsuz haber.")
            if coverage < 1:
                s_text += " Haber sayısı az olduğundan etkisi azaltıldı."
        else:
            s_text = "Güncel haber bulunamadığından haber duygusu nötr kabul edildi."
        factors["news_sentiment"] = {"score": s_score, "explanation": s_text}
        base_weights["news_sentiment"] = SENTIMENT_WEIGHT

    contributions = [base_weights[k] * abs(factors[k]["score"]) for k in base_weights]
    if sum(contributions) < 1e-6:
        contributions = list(base_weights.values())
    weights_pct = _largest_remainder(contributions)
    composite = sum(base_weights[k] * factors[k]["score"] for k in base_weights) / sum(base_weights.values())

    if composite > 0.15:
        decision, decision_text = "AL", "AL"
    elif composite < -0.15:
        decision, decision_text = "SAT", "SAT"
    else:
        decision, decision_text = "TUT", "TUT"
    confidence = min(95.0, 50 + 50 * abs(composite) / 0.6) if decision != "TUT" else max(50.0, 80 - 200 * abs(composite))

    breakdown = []
    for (key, data), weight in zip(factors.items(), weights_pct):
        s = data["score"]
        breakdown.append({
            "key": key,
            "label": FACTOR_LABELS[key],
            "weight_pct": weight,
            "score": _round(s),
            "impact": "Olumlu" if s > 0.1 else ("Olumsuz" if s < -0.1 else "Nötr"),
            "explanation": data["explanation"],
        })
    top = max(breakdown, key=lambda b: b["weight_pct"])
    weights_text = ", ".join(f"{b['label']} %{b['weight_pct']}" for b in breakdown)
    return {
        "decision": decision,
        "decision_label": decision_text,
        "confidence_pct": _round(confidence, 1),
        "composite_score": _round(composite),
        "breakdown": breakdown,
        "summary": f"Model {decision_text} sinyali verdi; sinyal gücü {math.floor(confidence + 0.5)}/100 (olasılık değildir). En belirleyici etken: {top['label']} (%{top['weight_pct']}). Karar kırılımı: {weights_text}.",
        "disclaimer": DISCLAIMER,
    }


# --------------------------------------------------------------------------- 4) Markowitz optimizasyonu
RISK_PROFILES = {
    "dusuk": {"label": "Düşük", "risk_aversion": 12.0, "max_weight": 0.30},
    "orta": {"label": "Orta", "risk_aversion": 5.0, "max_weight": 0.45},
    "yuksek": {"label": "Yüksek", "risk_aversion": 1.5, "max_weight": 0.65},
}


def optimize_portfolio(
    prices: pd.DataFrame,
    budget: float,
    risk_profile: str = "orta",
    current_prices: dict[str, float] | None = None,
    risk_free_rate: float = 0.0,
) -> dict[str, Any]:
    if risk_profile not in RISK_PROFILES:
        raise AIEngineError("Geçersiz risk profili. Geçerli değerler: dusuk, orta, yuksek.")
    if budget <= 0:
        raise AIEngineError("Bütçe sıfırdan büyük olmalıdır.")
    prices = prices.dropna(how="any")
    symbols = list(prices.columns)
    if len(symbols) < 2:
        raise AIEngineError("Portföy optimizasyonu için en az 2 varlık seçilmelidir.")
    if len(prices) < 30:
        raise AIEngineError("Seçilen varlıklar için ortak tarihli en az 30 gözlem gerekir.")

    rets = np.log(prices).diff().dropna()
    mu = rets.mean().to_numpy() * TRADING_DAYS
    from scipy.optimize import minimize
    from sklearn.covariance import LedoitWolf

    cov = LedoitWolf().fit(rets.to_numpy()).covariance_ * TRADING_DAYS
    profile = RISK_PROFILES[risk_profile]
    lam = profile["risk_aversion"]
    n = len(symbols)
    cap = max(profile["max_weight"], 1.0 / n + 1e-9)

    def objective(w: np.ndarray) -> float:
        return -(w @ mu - 0.5 * lam * w @ cov @ w)

    res = minimize(
        objective,
        np.full(n, 1.0 / n),
        method="SLSQP",
        bounds=[(0.0, cap)] * n,
        constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0}],
        options={"maxiter": 500, "ftol": 1e-12},
    )
    w = np.clip(res.x if res.success else np.full(n, 1.0 / n), 0, None)
    w[w < 1e-4] = 0.0
    w = w / w.sum()

    exp_ret = float(w @ mu)
    vol = float(math.sqrt(max(w @ cov @ w, 0)))
    sharpe = (exp_ret - risk_free_rate) / vol if vol > 0 else 0.0
    daily_var = 1.645 * vol / math.sqrt(TRADING_DAYS)
    corr = rets.corr().round(4)
    latest = current_prices or {s: float(prices[s].iloc[-1]) for s in symbols}

    allocations = []
    for sym, weight in sorted(zip(symbols, w), key=lambda x: -x[1]):
        amount = budget * weight
        price = float(latest[sym])
        allocations.append({
            "symbol": sym,
            "weight_pct": _round(weight * 100, 2),
            "amount": _round(amount, 2),
            "price": _round(price, 6),
            "quantity": _round(amount / price, 6) if price > 0 else 0.0,
            "expected_annual_return_pct": _round(mu[symbols.index(sym)] * 100, 2),
        })

    upper = corr.where(np.triu(np.ones(corr.shape, dtype=bool), k=1)).stack()
    avg_corr = float(upper.mean()) if len(upper) else 0.0
    div_text = (
        "Varlıklar arasındaki korelasyon düşük; çeşitlendirme etkisi güçlü."
        if avg_corr < 0.3 else
        "Varlıklar orta düzeyde ilişkili; çeşitlendirme etkisi sınırlı."
        if avg_corr < 0.6 else
        "Varlıklar yüksek oranda birlikte hareket ediyor; farklı sınıflardan varlık eklenmesi önerilir."
    )
    active = [a for a in allocations if a["weight_pct"] > 0]
    return {
        "risk_profile": risk_profile,
        "risk_profile_label": profile["label"],
        "budget": _round(budget, 2),
        "allocations": allocations,
        "metrics": {
            "expected_annual_return_pct": _round(exp_ret * 100, 2),
            "annual_volatility_pct": _round(vol * 100, 2),
            "sharpe_ratio": _round(sharpe, 3),
            "daily_var_95_pct": _round(daily_var * 100, 2),
            "daily_var_95_amount": _round(daily_var * budget, 2),
            "average_correlation": _round(avg_corr, 4),
        },
        "correlation_matrix": {"symbols": symbols, "matrix": corr.to_numpy().tolist()},
        "observations": int(len(rets)),
        "summary": (
            f"{profile['label']} risk profili için {len(active)} varlıktan oluşan sepet hesaplandı. "
            f"Beklenen yıllık getiri {tr_pct(exp_ret * 100)}, yıllık oynaklık {tr_pct(vol * 100)}. {div_text}"
        ),
        "disclaimer": DISCLAIMER,
    }
