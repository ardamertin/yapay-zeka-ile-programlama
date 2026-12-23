from datetime import datetime, timezone

from backend.services import ai_engine, market_data, sentiment_engine as se

NOW = datetime(2026, 11, 28, tzinfo=timezone.utc)


def test_turkish_positive_and_negative():
    pos = se.score_text("THYAO rekor kâr açıkladı, hisse sert yükseldi")
    neg = se.score_text("Şirket zarar açıkladı, hisseler sert düştü ve satış baskısı sürüyor")
    assert pos["language"] == "tr" and pos["score"] > 30 and pos["label"] == "Olumlu"
    assert neg["score"] < -30 and neg["label"] == "Olumsuz" and "satış baskısı" in neg["negative_terms"]


def test_english_scoring_and_negation():
    assert se.score_text("Nvidia shares surge after earnings beat")["score"] > 30
    assert se.score_text("Tesla plunges on fraud probe")["score"] < -30
    assert se.score_text("Analysts say growth is not strong")["score"] < se.score_text("Analysts say growth is strong")["score"]
    assert se.score_text("Company holds annual meeting")["label"] == "Nötr"


def test_turkish_negator_flips_sign():
    assert se.score_text("Bu artış kalıcı değil diyor analistler")["score"] < se.score_text("Bu artış kalıcı diyor analistler")["score"]


def test_analyze_articles_aggregates_with_summary():
    articles = [
        {"title": "ASELS yeni sipariş anlaşması imzaladı", "published_at": "2026-11-27T10:00:00+00:00"},
        {"title": "ASELS yeni sipariş anlaşması imzaladı", "published_at": "2026-11-27T11:00:00+00:00"},  # tekrar
        {"title": "Aselsan hissesi rekor kırdı", "published_at": "2026-11-26T10:00:00+00:00"},
        {"title": "Aselsan genel kurul tarihini açıkladı", "published_at": None},
    ]
    res = se.analyze_articles(articles, now=NOW)
    assert res["article_count"] == 3
    assert -100 <= res["score"] <= 100 and res["label"] == "Olumlu"
    assert res["positive_count"] + res["neutral_count"] + res["negative_count"] == 3
    assert res["summary_points"][0].startswith("3 güncel haber incelendi")
    assert any(p.startswith("En olumlu başlık") for p in res["summary_points"])


def test_analyze_without_articles_is_neutral():
    res = se.analyze_articles([], now=NOW)
    assert res["score"] == 0 and res["label"] == "Nötr" and res["article_count"] == 0


def test_parse_yf_item_supports_both_formats():
    new = se.parse_yf_item({"content": {"title": "NVDA rallies", "pubDate": "2026-11-27T10:00:00Z",
                                        "provider": {"displayName": "Yahoo"}, "canonicalUrl": {"url": "https://x"}}})
    old = se.parse_yf_item({"title": "NVDA falls", "publisher": "Reuters", "link": "https://y", "providerPublishTime": 1795000000})
    assert new["publisher"] == "Yahoo" and new["published_at"].startswith("2026-11-27")
    assert old["url"] == "https://y" and old["published_at"]
    assert se.parse_yf_item({"content": {"title": ""}}) is None


def test_parse_rss_strips_publisher():
    xml = """<rss><channel><item><title>THYAO hedef fiyatını yükseltti - Ekonomi Gazetesi</title>
    <link>https://haber.example/1</link><pubDate>Fri, 27 Nov 2026 08:00:00 GMT</pubDate>
    <source url="https://haber.example">Ekonomi Gazetesi</source></item></channel></rss>"""
    items = se.parse_rss(xml)
    assert items == [{"title": "THYAO hedef fiyatını yükseltti", "summary": "", "publisher": "Ekonomi Gazetesi",
                      "url": "https://haber.example/1", "published_at": "2026-11-27T08:00:00+00:00", "source": "rss"}]


def test_relevance_filter():
    assert se.is_relevant({"title": "Türk Hava Yolları yeni uçak aldı"}, "THYAO.IS", "Türk Hava Yolları")
    assert se.is_relevant({"title": "THYAO günü yükselişle kapattı"}, "THYAO.IS", "Türk Hava Yolları")
    assert not se.is_relevant({"title": "GE Aerospace engine orders climb"}, "THYAO.IS", "Türk Hava Yolları")
    assert se.is_relevant({"title": "Nvidia unveils new chip"}, "NVDA", "NVIDIA")


def test_get_sentiment_uses_cache_and_offline_source():
    first = se.get_sentiment("THYAO.IS", "Türk Hava Yolları")
    assert first["article_count"] == 3 and first["disclaimer"]
    assert se.get_sentiment("THYAO.IS") is first


def test_xai_includes_news_sentiment_factor():
    df = market_data.get_history("THYAO.IS", "1y", "1d")
    positive = {"score": 80.0, "label": "Olumlu", "article_count": 6, "positive_count": 5, "negative_count": 0}
    negative = {**positive, "score": -80.0, "label": "Olumsuz", "positive_count": 0, "negative_count": 5}
    with_pos = ai_engine.explain_decision(df, "TRY", None, positive)
    with_neg = ai_engine.explain_decision(df, "TRY", None, negative)
    assert [b["label"] for b in with_pos["breakdown"]][-1] == "Haber Duygusu"
    assert sum(b["weight_pct"] for b in with_pos["breakdown"]) == 100
    assert with_pos["composite_score"] > with_neg["composite_score"]
    few = ai_engine.explain_decision(df, "TRY", None, {**positive, "article_count": 1})
    assert "etkisi azaltıldı" in few["breakdown"][-1]["explanation"]
    assert len(ai_engine.explain_decision(df, "TRY")["breakdown"]) == 4
