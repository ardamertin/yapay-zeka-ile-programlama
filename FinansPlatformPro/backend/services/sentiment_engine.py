"""Haber & KAP duygu analizi: yfinance haberleri + RSS yedeği, Türkçe/İngilizce finansal sözlük tabanlı skor."""
from __future__ import annotations

import logging
import math
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote_plus


from backend.core.cache import SWRCache, call_with_timeout
from backend.core.config import DISCLAIMER, settings

logger = logging.getLogger(__name__)

ARTICLE_THRESHOLD = 15.0   # |skor| bu değerin altındaysa haber nötr sayılır
RECENCY_HALF_LIFE_DAYS = 3.0
MAX_ARTICLES = 12

# --------------------------------------------------------------------------- sözlük
# İngilizce: tam kelime eşleşmesi. Türkçe: kök (önek) eşleşmesi — eklemeli yapı nedeniyle.
EN_POSITIVE: dict[str, float] = {
    "beat": 1.5, "beats": 1.5, "surge": 2, "surges": 2, "surged": 2, "soar": 2, "soars": 2, "soared": 2,
    "jump": 1.5, "jumps": 1.5, "jumped": 1.5, "rally": 1.5, "rallies": 1.5, "gain": 1, "gains": 1, "gained": 1,
    "rise": 1, "rises": 1, "rose": 1, "record": 1, "upgrade": 2, "upgrades": 2, "upgraded": 2,
    "outperform": 1.5, "outperforms": 1.5, "strong": 1, "stronger": 1, "growth": 1, "profit": 1, "profitable": 1,
    "bullish": 2, "boost": 1, "boosts": 1, "expands": 1, "expansion": 1, "tops": 1, "exceeds": 1.5,
    "optimism": 1, "optimistic": 1, "rebound": 1, "rebounds": 1, "recovery": 1, "approval": 1, "approved": 1,
    "wins": 1, "won": 1, "partnership": 1, "dividend": 1, "buyback": 1.5, "upbeat": 1.5, "accelerates": 1,
}
EN_NEGATIVE: dict[str, float] = {
    "miss": 1.5, "misses": 1.5, "missed": 1.5, "plunge": 2, "plunges": 2, "plunged": 2, "fall": 1, "falls": 1,
    "fell": 1, "drop": 1, "drops": 1, "dropped": 1, "slump": 2, "slumps": 2, "tumble": 2, "tumbles": 2,
    "decline": 1, "declines": 1, "downgrade": 2, "downgrades": 2, "downgraded": 2, "underperform": 1.5,
    "weak": 1, "weaker": 1, "loss": 1, "losses": 1, "bearish": 2, "lawsuit": 1.5, "probe": 1.5,
    "investigation": 1.5, "fraud": 2.5, "recall": 1.5, "layoffs": 1.5, "warning": 1, "warns": 1.5,
    "bankruptcy": 3, "default": 2, "crash": 2.5, "fears": 1.5, "concern": 1, "concerns": 1, "slowdown": 1.5,
    "sanctions": 1.5, "fine": 1, "penalty": 1.5, "selloff": 2, "sell-off": 2, "volatile": 0.5, "cuts": 1,
}
TR_POSITIVE: dict[str, float] = {
    "yüksel": 1.5, "artış": 1, "arttı": 1, "artırd": 1, "rekor": 1.5, "kâr": 1, "kârlılık": 1, "karlılık": 1,
    "kazanç": 1, "kazandı": 1, "büyüme": 1, "büyüdü": 1, "olumlu": 1.5, "güçlü": 1, "ralli": 1.5, "zirve": 1.5,
    "temettü": 1, "yukarı": 1, "prim yap": 1, "tavan": 1.5, "anlaşma": 1, "sipariş": 1, "onay": 1,
    "iyileş": 1, "toparlan": 1.5, "pozitif": 1.5, "alım fırsat": 1.5, "beklentiyi aştı": 2, "beklentilerin üzerinde": 2,
    "hedef fiyatını yükselt": 2, "al tavsiye": 1.5, "geri alım": 1.5, "ihracat rekoru": 1.5,
    "yüklü alım": 1.5, "güçlü alım": 1.5, "eşiği aştı": 1, "direnci kırdı": 1.5, "bedelsiz": 1,
}
TR_NEGATIVE: dict[str, float] = {
    "düştü": 1.5, "düşüş": 1.5, "düşen": 1, "düşer": 1, "geriledi": 1.5, "gerileme": 1.5, "geriliyor": 1.5,
    "kayıp": 1.5, "kaybett": 1.5, "kaybı": 1, "zarar": 1.5, "olumsuz": 1.5, "zayıf": 1, "çakıldı": 2.5,
    "taban": 1.5, "dava": 1.5, "soruşturma": 2, "ceza": 1.5, "endişe": 1.5, "kriz": 2, "iflas": 3,
    "satış baskısı": 2, "değer kaybı": 1.5, "negatif": 1.5, "yavaşla": 1, "uyarı": 1, "sert düş": 2.5,
    "beklentinin altında": 2, "beklentilerin altında": 2, "not indirimi": 2, "hedef fiyatını düşür": 2, "sat tavsiye": 1.5, "yüklü satış": 1.5, "desteği kırdı": 1.5, "işlem iptali": 0.5,
}
EN_NEGATORS = {"not", "no", "never", "without", "isn't", "wasn't", "don't", "doesn't", "didn't", "fails"}
TR_NEGATORS = {"değil", "yok"}
INTENSIFIERS = {"sharply": 1.5, "significantly": 1.4, "strongly": 1.4, "massive": 1.5, "huge": 1.4,
                "sert": 1.5, "büyük": 1.3, "güçlü": 1.2, "tarihi": 1.4, "rekor": 1.3}
_TR_HINTS = set("çğıöşüİ") | {"â"}
_TR_STOPWORDS = {"ve", "bir", "için", "ile", "bu", "da", "de", "hisse", "borsa", "yüzde", "oldu", "olarak"}
_TOKEN = re.compile(r"[a-zçğıöşüâîû0-9'\-]+")


def tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


_FOLD = str.maketrans("ışğüöçâîû", "isguocaiu")


def fold(text: str) -> str:
    """Karşılaştırma için Türkçe karakterleri sadeleştirir (NVIDIA ↔ Nvidia, Şişecam ↔ sisecam)."""
    return tr_lower(text).translate(_FOLD)


def detect_language(text: str) -> str:
    lowered = tr_lower(text)
    if any(ch in _TR_HINTS for ch in text) or len(_TR_STOPWORDS & set(lowered.split())) >= 2:
        return "tr"
    return "en"


def score_text(text: str) -> dict[str, Any]:
    """Tek bir metin için -100..+100 duygu skoru ve eşleşen ifadeler."""
    lang = detect_language(text)
    lowered = tr_lower(text) if lang == "tr" else text.lower()
    tokens = _TOKEN.findall(lowered)
    raw = 0.0
    positives: list[str] = []
    negatives: list[str] = []

    if lang == "tr":
        consumed: set[int] = set()
        phrases = {**{k: v for k, v in TR_POSITIVE.items() if " " in k}, **{k: -v for k, v in TR_NEGATIVE.items() if " " in k}}
        for phrase, weight in phrases.items():
            for m in re.finditer(re.escape(phrase), lowered):
                raw += weight
                (positives if weight > 0 else negatives).append(phrase)
                consumed.update(range(m.start(), m.end()))
        offset = 0
        for i, tok in enumerate(tokens):
            pos = lowered.find(tok, offset)
            offset = pos + len(tok)
            if any(p in consumed for p in range(pos, pos + len(tok))):
                continue
            weight = next((w for stem, w in TR_POSITIVE.items() if " " not in stem and tok.startswith(stem)), 0.0)
            if not weight:
                weight = -next((w for stem, w in TR_NEGATIVE.items() if " " not in stem and tok.startswith(stem)), 0.0)
            if not weight:
                continue
            if i > 0 and tokens[i - 1] in INTENSIFIERS and tokens[i - 1] != tok:
                weight *= INTENSIFIERS[tokens[i - 1]]
            if any(t in TR_NEGATORS for t in tokens[i + 1:i + 3]):
                weight = -weight
            raw += weight
            (positives if weight > 0 else negatives).append(tok)
    else:
        for i, tok in enumerate(tokens):
            weight = EN_POSITIVE.get(tok, 0.0) or -EN_NEGATIVE.get(tok, 0.0)
            if not weight:
                continue
            if i > 0 and tokens[i - 1] in INTENSIFIERS:
                weight *= INTENSIFIERS[tokens[i - 1]]
            if any(t in EN_NEGATORS for t in tokens[max(0, i - 3):i]):
                weight = -weight
            raw += weight
            (positives if weight > 0 else negatives).append(tok)

    score = 100.0 * math.tanh(raw / 2.5)
    return {"score": round(score, 1), "label": label_for(score), "language": lang,
            "positive_terms": positives, "negative_terms": negatives}


def label_for(score: float) -> str:
    if score >= ARTICLE_THRESHOLD:
        return "Olumlu"
    if score <= -ARTICLE_THRESHOLD:
        return "Olumsuz"
    return "Nötr"


# --------------------------------------------------------------------------- haber kaynakları
def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def parse_yf_item(item: dict[str, Any]) -> dict[str, Any] | None:
    """yfinance haber kaydını (yeni `content` biçimi ve eski düz biçim) ortak şemaya çevirir."""
    content = item.get("content") if isinstance(item.get("content"), dict) else item
    title = (content.get("title") or "").strip()
    if not title:
        return None
    published = None
    if content.get("pubDate"):
        try:
            published = datetime.fromisoformat(str(content["pubDate"]).replace("Z", "+00:00"))
        except ValueError:
            published = None
    elif item.get("providerPublishTime"):
        published = datetime.fromtimestamp(int(item["providerPublishTime"]), tz=timezone.utc)
    provider = content.get("provider") or {}
    url = (content.get("canonicalUrl") or {}).get("url") or (content.get("clickThroughUrl") or {}).get("url") or item.get("link")
    return {
        "title": title,
        "summary": (content.get("summary") or content.get("description") or "").strip(),
        "publisher": provider.get("displayName") if isinstance(provider, dict) else item.get("publisher"),
        "url": url,
        "published_at": _iso(published),
        "source": "yfinance",
    }


def parse_rss(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    out = []
    for node in root.iter("item"):
        title = (node.findtext("title") or "").strip()
        if not title:
            continue
        publisher = (node.findtext("source") or "").strip() or None
        if publisher and title.endswith(f" - {publisher}"):
            title = title[: -len(publisher) - 3].strip()
        published = None
        if node.findtext("pubDate"):
            try:
                published = parsedate_to_datetime(node.findtext("pubDate"))
            except (TypeError, ValueError):
                published = None
        out.append({"title": title, "summary": "", "publisher": publisher, "url": node.findtext("link"),
                    "published_at": _iso(published), "source": "rss"})
    return out


_GENERIC_NAME_WORDS = {"turk", "is", "yapi", "advanced", "meta", "brent", "dolar", "euro", "gram"}


def is_relevant(article: dict[str, Any], symbol: str, name: str) -> bool:
    text = fold(f"{article['title']} {article.get('summary') or ''}")
    base = fold(symbol.split(".")[0].split("-")[0].split("=")[0].lstrip("^"))
    keys = {base, fold(name)}
    first = fold(name).split(" ")[0] if name else ""
    if len(first) >= 3 and first not in _GENERIC_NAME_WORDS:
        keys.add(first)
    return any(k and re.search(rf"(?<![\w]){re.escape(k)}", text) for k in keys)


def _rss_query(symbol: str, name: str) -> tuple[str, str]:
    if symbol.endswith(".IS"):
        return f"{symbol.split('.')[0]} hisse KAP OR \"{name}\"", "tr"
    return f"\"{name}\" stock" if name != symbol else f"{symbol} stock", "en"


def _fetch_news(symbol: str, name: str, limit: int) -> list[dict[str, Any]]:
    """Haberler için tek dış veri noktası (testlerde monkeypatch edilir). Hata durumunda boş liste döner."""
    articles: list[dict[str, Any]] = []
    try:
        import yfinance as yf

        # yfinance haber çağrısının kendi zaman aşımı yok: en fazla EXTERNAL_TIMEOUT saniye beklenir
        news = call_with_timeout(lambda: yf.Ticker(symbol).get_news(count=limit * 2), settings.external_timeout)
        for item in news or []:
            parsed = parse_yf_item(item)
            if parsed and is_relevant(parsed, symbol, name):
                articles.append(parsed)
    except Exception as exc:
        logger.info("yfinance haberleri alınamadı %s: %s", symbol, exc)

    if len(articles) < 5 and settings.news_rss_template:
        try:
            import httpx

            query, lang = _rss_query(symbol, name)
            url = settings.news_rss_template.format(
                query=quote_plus(query), hl="tr" if lang == "tr" else "en-US",
                gl="TR" if lang == "tr" else "US", ceid="TR:tr" if lang == "tr" else "US:en")
            resp = httpx.get(url, timeout=settings.external_timeout, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (haber-okuyucu)"})
            resp.raise_for_status()
            articles.extend(parse_rss(resp.text))
        except Exception as exc:
            logger.info("RSS haberleri alınamadı %s: %s", symbol, exc)
    return articles


# --------------------------------------------------------------------------- analiz
# Haber duygusu 30 dk taze sayılır; sonrasında eski sonuç anında döner, yenileme arka planda yapılır.
_cache = SWRCache(ttl=settings.news_cache_ttl, maxsize=512, name="haber duygusu")


def clear_cache() -> None:
    _cache.clear()


def _age_days(published_at: str | None, now: datetime) -> float | None:
    if not published_at:
        return None
    try:
        return max(0.0, (now - datetime.fromisoformat(published_at)).total_seconds() / 86400)
    except ValueError:
        return None


def _dedupe(articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for a in articles:
        key = re.sub(r"\W+", "", tr_lower(a["title"]))[:80]
        if key and key not in seen:
            seen.add(key)
            out.append(a)
    return out


def analyze_articles(articles: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    articles = _dedupe(articles)
    articles.sort(key=lambda a: a.get("published_at") or "", reverse=True)
    articles = articles[:MAX_ARTICLES]

    scored = []
    total_w = weighted = 0.0
    for a in articles:
        s = score_text(f"{a['title']}. {a.get('summary') or ''}")
        age = _age_days(a.get("published_at"), now)
        w = 0.5 ** (age / RECENCY_HALF_LIFE_DAYS) if age is not None else 0.5
        total_w += w
        weighted += w * s["score"]
        scored.append({**a, "score": s["score"], "label": s["label"], "language": s["language"],
                       "positive_terms": s["positive_terms"], "negative_terms": s["negative_terms"]})

    if not scored:
        return {
            "score": 0.0, "label": "Nötr", "article_count": 0, "positive_count": 0, "neutral_count": 0, "negative_count": 0,
            "articles": [], "summary_points": ["Bu varlık için güncel haber bulunamadı; duygu skoru nötr kabul edildi."],
            "summary": "Güncel haber bulunamadığından duygu analizi nötr değerlendirildi.",
        }

    score = round(weighted / total_w, 1) if total_w else 0.0
    counts = {lbl: sum(1 for a in scored if a["label"] == lbl) for lbl in ("Olumlu", "Nötr", "Olumsuz")}
    label = label_for(score)
    points = [f"{len(scored)} güncel haber incelendi: {counts['Olumlu']} olumlu, {counts['Nötr']} nötr, {counts['Olumsuz']} olumsuz."]
    best = max(scored, key=lambda a: a["score"])
    worst = min(scored, key=lambda a: a["score"])
    if best["score"] >= ARTICLE_THRESHOLD:
        points.append(f"En olumlu başlık: «{best['title']}»")
    if worst["score"] <= -ARTICLE_THRESHOLD:
        points.append(f"En olumsuz başlık: «{worst['title']}»")
    pos_terms = _top_terms(a for s in scored for a in s["positive_terms"])
    neg_terms = _top_terms(a for s in scored for a in s["negative_terms"])
    if pos_terms:
        points.append(f"Öne çıkan olumlu ifadeler: {', '.join(pos_terms)}.")
    if neg_terms:
        points.append(f"Öne çıkan olumsuz ifadeler: {', '.join(neg_terms)}.")
    recent = sum(1 for a in scored if (_age_days(a.get("published_at"), now) or 99) <= 1)
    if recent:
        points.append(f"Son 24 saatte {recent} yeni haber yayımlandı.")

    sign = "+" if score > 0 else ""
    return {
        "score": score,
        "label": label,
        "article_count": len(scored),
        "positive_count": counts["Olumlu"],
        "neutral_count": counts["Nötr"],
        "negative_count": counts["Olumsuz"],
        "articles": scored,
        "summary_points": points,
        "summary": f"Haber akışının genel duygusu {label.lower()} (skor {sign}{str(score).replace('.', ',')} / 100).",
    }


def _top_terms(terms, n: int = 4) -> list[str]:
    counts: dict[str, int] = {}
    for t in terms:
        counts[t] = counts.get(t, 0) + 1
    return [t for t, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:n]]


def get_sentiment(symbol: str, name: str | None = None) -> dict[str, Any]:
    name = name or symbol
    return _cache.get(symbol, lambda: _compute_sentiment(symbol, name))


def peek_sentiment(symbol: str, name: str | None = None) -> dict[str, Any] | None:
    """Beklemeden döner: önbellekte (taze ya da bayat) sonuç varsa onu verir; yoksa veya bayatsa
    hesaplamayı arka planda başlatır. XAI kararı haber çekimini beklemesin diye kullanılır."""
    name = name or symbol
    cached = _cache.peek(symbol)
    if cached is None or not _cache.is_fresh(symbol):
        _cache.refresh_in_background(symbol, lambda: _compute_sentiment(symbol, name))
    return cached


def _compute_sentiment(symbol: str, name: str) -> dict[str, Any]:
    result = {
        "symbol": symbol,
        "name": name,
        "model": "Finansal sözlük tabanlı duygu analizi (TR/EN)",
        **analyze_articles(_fetch_news(symbol, name, MAX_ARTICLES)),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": DISCLAIMER,
    }
    return result
