# -*- coding: utf-8 -*-
"""
NordicBrew - Nitelikli Kahve Cekirdekleri & Profesyonel Barista Ekipmanlari Magazasi
Adim 1: Tek Gemini istegiyle products.json + index.html + product.html + contact.html uretir.

Kullanim:
    $env:GEMINI_API_KEY = "ANAHTARIN"
    python eticaret_adim1.py --auto

Gemini'ye ulasilamazsa (anahtar yok / ag hatasi) betik yerlesik sablonlarla
ayni 4 dosyayi uretir, boylece cikti her durumda calisir.
"""
import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.error
from urllib.parse import quote_plus

MODEL = "gemini-2.5-flash"
FALLBACK_MODELS = ["gemini-3.8-flash"]  # 2.5-flash yeni hesaplara kapalıysa (HTTP 404) denenir
TEMPERATURE = 0.4
MAX_OUTPUT_TOKENS = 65536
MIN_PRODUCTS = 50
OUT_DIR = os.path.dirname(os.path.abspath(__file__))

BRAND = "NordicBrew"
SECTOR = "Nitelikli Kahve Çekirdekleri & Profesyonel Barista Ekipmanları Mağazası"
CATEGORIES = [
    "Espresso Makineleri",
    "Nitelikli Çekirdekler",
    "Öğütücüler",
    "Demleme Ekipmanları",
    "Barista Aksesuarları",
]
COLORS = {"bg": "#0f0c0a", "card": "#1c1613", "copper": "#d97706", "gold": "#fbbf24"}
IMG_FMT = "https://placehold.co/600x400/1c1613/fbbf24?text={}"
SEPARATORS = ["===PRODUCTS.JSON===", "===INDEX.HTML===", "===PRODUCT.HTML===", "===CONTACT.HTML==="]

# --------------------------------------------------------------------------
# GEMINI PROMPT
# --------------------------------------------------------------------------
PROMPT = f"""
Sen kıdemli bir front-end geliştiricisin. "{BRAND} — {SECTOR}" için statik bir e-ticaret sitesi üret.
Tek yanıtta, aşağıdaki 4 ayıracı AYNEN ve bu sırayla kullanarak 4 dosyayı ver. Ayıraçlar dışında açıklama,
markdown çiti (```) veya yorum yazma.

{SEPARATORS[0]}
(Sadece geçerli JSON dizisi. En az 50 ürün. Her ürün alanları:
 id (1'den başlayan tamsayı), name, category, price (sayı, TL), old_price (indirimli ürünlerde eski fiyat, yoksa null),
 stock (0-60 arası tamsayı; bazıları 1-8 arası olsun), image, description (1-2 cümle Türkçe),
 specs (4-6 maddelik Türkçe teknik özellik string dizisi).
 Kategoriler (her biri en az 8 ürün): {", ".join(CATEGORIES)}.
 image formatı: https://placehold.co/600x400/1c1613/fbbf24?text=URL_KODLU_URUN_ADI)

{SEPARATORS[1]}
(index.html — tek dosya, inline CSS+JS, products.json'u fetch eder.)
- Tema: espresso siyahı {COLORS['bg']} sayfa, kart arka planı {COLORS['card']}, mat bakır {COLORS['copper']} ve krem altın {COLORS['gold']} vurgular.
- Ortak Navbar: logo "{BRAND}", Anasayfa / İletişim linkleri, canlı sepet rozeti <span id="sepet-sayac">.
- Hero Banner, anlık arama kutusu (yazdıkça filtreler), products.json'dan dinamik üretilen kategori filtre butonları (+ "Tümü").
- Ürün kartları: görsel, ad, kategori, fiyat, indirim oranı rozeti (old_price varsa "%X indirim"),
  stok az ise "Son X ürün!" rozeti (stok <= 10), 'Detaylar' (product.html?id=ID) ve 'Sepete Ekle' butonları.
- Sepet localStorage'ta ("nordicbrew_cart"), sepet-sayac toplam adedi gösterir. Stok sınırını aşma.

{SEPARATORS[2]}
(product.html — aynı navbar/tema.)
- URL'deki id parametresini oku; geçersizse 'Ürün bulunamadı' uyarısı göster.
- Büyük ürün görseli, ad, fiyat, açıklama, teknik özellikler <ul> listesi,
  stokla sınırlı (-) adet (+) seçici ve 'Sepete Ekle'. Aynı localStorage sepeti ve sepet-sayac.

{SEPARATORS[3]}
(contact.html — aynı navbar/tema.)
- Kargo ve garanti bilgi kartları, en az 4 soruluk açılır-kapanır SSS akordeonu,
  JavaScript doğrulamalı iletişim formu (ad, e-posta, konu, mesaj; hatalar ekranda, başarıda teşekkür mesajı).

Tüm metinler Türkçe olsun. Harici kütüphane kullanma.
""".strip()


# --------------------------------------------------------------------------
# GEMINI CAGRISI
# --------------------------------------------------------------------------
def call_gemini(prompt, model=MODEL):
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY ortam değişkeni tanımlı değil")
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}")
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": TEMPERATURE, "maxOutputTokens": MAX_OUTPUT_TOKENS},
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gemini HTTP {e.code} [{model}]: {e.read().decode('utf-8', 'ignore')[:300]}")
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise RuntimeError(f"Beklenmeyen Gemini yanıtı: {str(data)[:300]}")


def strip_fence(text):
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text)
    return text.strip()


def split_sections(raw):
    out = {}
    pattern = "(" + "|".join(re.escape(s) for s in SEPARATORS) + ")"
    parts = re.split(pattern, raw)
    for i in range(1, len(parts) - 1, 2):
        out[parts[i]] = strip_fence(parts[i + 1])
    return out


# --------------------------------------------------------------------------
# YEDEK URUN HAVUZU (50 urun)
# --------------------------------------------------------------------------
def _pool():
    # (ad, fiyat, eski_fiyat|None, stok, aciklama, [ozellikler])
    data = {
        "Espresso Makineleri": [
            ("NordicBrew Pro Duo E61", 42900, 47900, 6, "Çift boiler ve E61 grup başlığıyla ev için profesyonel espresso.", ["Çift boiler", "E61 grup başlığı", "58 mm portafiltre", "Rotary pompa", "Güç: 1700 W"]),
            ("Bianca PID Espresso", 31500, None, 14, "PID sıcaklık kontrolüyle her çekimde tutarlı sonuç.", ["PID kontrol", "Tek boiler", "9 bar basınç", "2,5 L su haznesi"]),
            ("Fjord Yarı Otomatik Espresso", 18900, 21900, 22, "Kompakt gövdeli, başlangıç için ideal yarı otomatik makine.", ["15 bar pompa", "Buhar lansı", "1,8 L hazne", "Paslanmaz gövde"]),
            ("Aurora Kompakt Espresso", 12900, None, 30, "Küçük mutfaklar için dar tasarımlı espresso makinesi.", ["Genişlik: 20 cm", "Hızlı ısınma: 30 sn", "Sıcak su çıkışı", "1,2 L hazne"]),
            ("Viking Lever Espresso", 54900, 59900, 3, "El yapımı lever mekanizmasıyla tam kontrol sunar.", ["Manuel lever", "Pirinç grup", "Bakır boiler", "Ceviz kol"]),
            ("Lumi Dokunmatik Espresso", 24900, None, 9, "Dokunmatik ekranlı programlanabilir espresso makinesi.", ["Dokunmatik ekran", "Programlanabilir doz", "PID", "Otomatik ön ıslatma"]),
            ("Oslo Tam Otomatik Espresso", 36900, 39900, 8, "Öğütücüsü dahili, tek dokunuşla espresso hazırlar.", ["Dahili konik öğütücü", "Süt köpürtücü", "12 kahve profili", "Temizlik programı"]),
            ("Bergen Ev Barista Seti", 21900, None, 17, "Makine, tamper ve süt potuyla tam başlangıç seti.", ["Espresso makinesi", "Tamper 58 mm", "Süt potu 350 ml", "Pro portafiltre"]),
            ("Tromsø Çift Pompa Espresso", 28900, 31900, 5, "Eş zamanlı çekim ve buhar için çift pompa mimarisi.", ["Çift pompa", "Çift boiler", "Basınç göstergesi", "Soft-touch kontrol"]),
            ("Helsinki Taşınabilir Espresso", 3290, None, 41, "Elde kullanılan, kampta bile espresso çeken mini cihaz.", ["Elle pompalı", "18 bar", "Ağırlık: 400 g", "Kapsülsüz"]),
        ],
        "Nitelikli Çekirdekler": [
            ("Etiyopya Yirgacheffe 250g", 389, None, 40, "Çiçeksi ve narenciye notalı, hafif kavrulmuş nitelikli kahve.", ["Kavurma: Hafif", "İşleme: Yıkanmış", "Notalar: Yasemin, bergamot", "Yükseklik: 1900 m"]),
            ("Kolombiya Huila 250g", 349, 389, 36, "Karamel tatlılığı ve dengeli asiditesiyle günlük favori.", ["Kavurma: Orta", "İşleme: Yıkanmış", "Notalar: Karamel, elma", "Yükseklik: 1700 m"]),
            ("Brezilya Cerrado 1kg", 799, None, 25, "Çikolata ve fındık notalı, espresso için ideal tek kökenli.", ["Kavurma: Orta-koyu", "İşleme: Doğal", "Notalar: Kakao, fındık", "Paket: 1 kg"]),
            ("Kenya AA 250g", 429, None, 7, "Yoğun meyvemsi asidite ve şarap benzeri gövde.", ["Kavurma: Hafif", "İşleme: Yıkanmış", "Notalar: Siyah frenk üzümü", "Yükseklik: 1800 m"]),
            ("Guatemala Antigua 250g", 369, 399, 28, "Duman ve kakao tonlarıyla dengeli bir fincan.", ["Kavurma: Orta", "İşleme: Yıkanmış", "Notalar: Bitter çikolata, baharat", "Yükseklik: 1600 m"]),
            ("Kosta Rika Tarrazú 250g", 379, None, 19, "Temiz, parlak ve bal tatlılığında bir kahve.", ["Kavurma: Orta-hafif", "İşleme: Honey", "Notalar: Bal, şeftali", "Yükseklik: 1750 m"]),
            ("NordicBrew Espresso Blend 1kg", 899, 999, 33, "Evin imza harmanı: yoğun krema, uzun bitiş.", ["Harman: %60 Brezilya, %40 Kolombiya", "Kavurma: Koyu", "Notalar: Kakao, karamel", "Paket: 1 kg"]),
            ("Sumatra Mandheling 250g", 359, None, 12, "Toprak ve baharat notalı, dolgun gövdeli kahve.", ["Kavurma: Orta-koyu", "İşleme: Wet-hulled", "Notalar: Sedir, tütün", "Yükseklik: 1400 m"]),
            ("Ruanda Bourbon 250g", 409, None, 9, "Kırmızı meyve ve çay benzeri zarif bir profil.", ["Kavurma: Hafif", "İşleme: Yıkanmış", "Notalar: Kiraz, siyah çay", "Çeşit: Bourbon"]),
            ("Kafeinsiz Kolombiya 250g", 379, 419, 4, "Şeker kamışı yöntemiyle kafeini alınmış lezzetli kahve.", ["Kavurma: Orta", "Kafeinsiz: Sugarcane EA", "Notalar: Kakao, şeker kamışı", "Paket: 250 g"]),
        ],
        "Öğütücüler": [
            ("Fjord Konik Öğütücü 64mm", 14900, 16900, 11, "64 mm konik çelik disklerle homojen öğütme.", ["64 mm konik disk", "40 kademe", "Hazne: 300 g", "Motor: 250 W"]),
            ("Aurora Elektrikli Öğütücü", 7900, None, 24, "Espresso'dan French press'e geniş aralıklı elektrikli öğütücü.", ["Konik disk", "30 kademe", "Zamanlayıcı", "Hazne: 250 g"]),
            ("Skog Çelik El Değirmeni", 2490, None, 38, "Çelik disk ve CNC gövdeyle seyahat dostu el değirmeni.", ["Çelik konik disk", "Ayarlanabilir", "Kapasite: 25 g", "Ağırlık: 600 g"]),
            ("Viking Düz Disk Öğütücü 83mm", 26900, 29900, 5, "83 mm düz disklerle yüksek netlikte espresso öğütme.", ["83 mm düz disk", "Düşük retention", "Motor: 350 W", "Ayarlanabilir doz"]),
            ("Oslo Taşınabilir Öğütücü", 3190, None, 27, "Şarj edilebilir, USB-C'li taşınabilir öğütücü.", ["USB-C şarj", "Batarya: 2000 mAh", "Seramik disk", "Ağırlık: 450 g"]),
            ("Lumi Hassas Öğütücü 54mm", 11900, None, 15, "Tek doz kullanım için tasarlanmış hassas öğütücü.", ["54 mm disk", "Tek doz", "Sessiz motor", "Anti-statik"]),
            ("Bergen Tek Doz Öğütücü", 9400, 10500, 18, "Her seferinde taze öğütme, sıfıra yakın atık.", ["Tek doz", "Üfleme aparatı", "Alüminyum gövde", "Sınırsız kademe"]),
            ("Tromsø Seramik Öğütücü", 1290, None, 45, "Uygun fiyatlı, seramik diskli manuel öğütücü.", ["Seramik disk", "18 kademe", "Kapasite: 30 g", "Cam hazne"]),
            ("Helsinki Pro Öğütücü 75mm", 21900, 23900, 8, "Profesyonel kullanıma uygun 75 mm düz disk öğütücü.", ["75 mm disk", "Doz kontrolü", "Motor: 400 W", "Dijital ekran"]),
            ("Nord Mini El Öğütücü", 1690, None, 6, "Cebe sığan mini el öğütücü, AeroPress uyumlu.", ["Çelik disk", "Kapasite: 15 g", "Ağırlık: 320 g", "AeroPress uyumlu"]),
        ],
        "Demleme Ekipmanları": [
            ("V60 02 Seramik Dripper", 690, None, 42, "Spiral kanallı seramik dripper ile berrak fincan.", ["Boyut: 02", "Seramik", "1-4 fincan", "Spiral kanal"]),
            ("Chemex 6 Fincan", 2290, 2590, 13, "Ikonik cam gövde ve ahşap yaka ile temiz demleme.", ["Kapasite: 900 ml", "Borosilikat cam", "Ahşap yaka", "6 fincan"]),
            ("AeroPress Orijinal", 1590, None, 31, "Hızlı, pratik ve çok yönlü basınçlı demleme.", ["Kapasite: 250 ml", "BPA içermez", "Süre: 1-2 dk", "Filtre dahil"]),
            ("V60 Filtre Kağıdı 100'lü", 190, None, 60, "V60 02 uyumlu beyazlatılmamış filtre kağıdı.", ["100 adet", "Boyut: 02", "Beyazlatılmamış", "Düşük kağıt tadı"]),
            ("Chemex Filtre Kağıdı 100'lü", 310, 350, 29, "Kalın yapılı Chemex filtreleriyle ekstra temiz fincan.", ["100 adet", "Kare kesim", "Kalın lif", "Uyum: 6-10 fincan"]),
            ("French Press 1L", 890, None, 26, "Çift duvarlı paslanmaz gövde ile sıcak kalan French press.", ["Kapasite: 1 L", "Çift duvar", "Paslanmaz çelik", "Ince filtre"]),
            ("Moka Pot 6 Fincan", 790, 890, 20, "Klasik İtalyan moka pot, ocakta yoğun kahve.", ["6 fincan", "Alüminyum", "Ocak uyumlu", "Güvenlik valfi"]),
            ("Cam Demlik Sunucu 600ml", 590, None, 5, "Chemex ve V60 altına uygun şeffaf cam sunucu.", ["Kapasite: 600 ml", "Borosilikat", "Ölçek çizgili", "Isıya dayanıklı"]),
            ("AeroPress Go Seyahat", 1890, None, 16, "Kendi kupasıyla gelen seyahat versiyonu.", ["Dahili kupa", "Ağırlık: 350 g", "Kapasite: 237 ml", "Filtre dahil"]),
            ("Cold Brew Karaf 1L", 1190, 1390, 10, "12 saatte yumuşak içimli soğuk demleme.", ["Kapasite: 1 L", "Paslanmaz süzgeç", "Cam karaf", "Sızdırmaz kapak"]),
        ],
        "Barista Aksesuarları": [
            ("Paslanmaz Süt Potu 600ml", 490, None, 35, "Latte art için ideal ağız yapısına sahip süt potu.", ["Kapasite: 600 ml", "304 çelik", "Konik ağız", "Ergonomik sap"]),
            ("Hassas Barista Terazisi", 1290, 1490, 14, "0,1 g hassasiyet ve zamanlayıcılı su geçirmez terazi.", ["Hassasiyet: 0,1 g", "Zamanlayıcı", "Su geçirmez", "USB-C şarj"]),
            ("Dağıtıcı (Distribütör) 58mm", 890, None, 22, "Kahveyi homojen dağıtan ayarlanabilir derinlikli aparat.", ["58 mm", "Ayarlanabilir derinlik", "Çelik", "3 kanatlı"]),
            ("Ceviz Tamper 58mm", 790, 890, 3, "Ceviz saplı, düz tabanlı hassas tamper.", ["58 mm", "Çelik taban", "Ceviz sap", "Düz taban"]),
            ("Knock Box Siyah", 690, None, 18, "Kullanılmış kahveyi toplayan darbeye dayanıklı kutu.", ["Silikon bar", "Ağırlık: 900 g", "Kaymaz taban", "Kolay temizlik"]),
            ("Gooseneck Elektrikli Kettle", 2490, 2790, 9, "Sıcaklık ayarlı kuğu boyunlu elektrikli ısıtıcı.", ["Kapasite: 0,9 L", "Sıcaklık: 40-100 °C", "Sıcak tutma", "Paslanmaz çelik"]),
            ("Latte Art Kalemi", 150, None, 55, "Köpük üzerine detay çizmek için paslanmaz çelik kalem.", ["Çelik", "İki uç", "Uzunluk: 16 cm", "Kolay temizlik"]),
            ("Espresso Fincan Seti 6'lı", 890, 990, 24, "Porselen fincan ve tabaklı 6'lı espresso seti.", ["6 fincan", "Porselen", "Hacim: 80 ml", "Bulaşık makinesi uyumlu"]),
            ("Deri Barista Önlüğü", 1190, None, 7, "Bakır perçinli, ayarlanabilir deri barista önlüğü.", ["Gerçek deri", "Bakır perçin", "Ayarlanabilir", "2 cep"]),
            ("Kahve Termometresi", 290, None, 48, "Süt köpürtmede kolay okunabilir analog termometre.", ["Aralık: 0-100 °C", "Klipsli", "Paslanmaz", "Büyük kadran"]),
        ],
    }
    pool = []
    for cat in CATEGORIES:
        for name, price, old, stock, desc, specs in data[cat]:
            pool.append({"name": name, "category": cat, "price": price, "old_price": old,
                         "stock": stock, "description": desc, "specs": specs})
    return pool


def make_image(name):
    return IMG_FMT.format(quote_plus(name))


def normalize_products(items):
    out, seen_ids = [], set()
    for p in items:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        try:
            price = float(p.get("price"))
        except (TypeError, ValueError):
            continue
        pid = p.get("id")
        if not isinstance(pid, int) or pid in seen_ids:
            pid = max(seen_ids, default=0) + 1
        seen_ids.add(pid)
        old = p.get("old_price")
        try:
            old = float(old) if old not in (None, "", 0) else None
        except (TypeError, ValueError):
            old = None
        if old is not None and old <= price:
            old = None
        try:
            stock = max(0, int(p.get("stock", 10)))
        except (TypeError, ValueError):
            stock = 10
        specs = p.get("specs") if isinstance(p.get("specs"), list) else []
        out.append({
            "id": pid, "name": str(p["name"]), "category": str(p.get("category") or CATEGORIES[0]),
            "price": int(price) if price == int(price) else price,
            "old_price": (int(old) if old is not None and old == int(old) else old),
            "stock": stock, "image": make_image(str(p["name"])),
            "description": str(p.get("description", "")), "specs": [str(s) for s in specs],
        })
    return out


def top_up(products):
    if len(products) >= MIN_PRODUCTS:
        return products, 0
    have = {p["name"].lower() for p in products}
    extra = [p for p in _pool() if p["name"].lower() not in have]
    added = 0
    for p in extra:
        if len(products) >= MIN_PRODUCTS:
            break
        p = dict(p)
        p["id"] = max((x["id"] for x in products), default=0) + 1
        products.append(normalize_products([p])[0] | {"id": p["id"]})
        added += 1
    return products, added


# --------------------------------------------------------------------------
# YEDEK HTML SABLONLARI
# --------------------------------------------------------------------------
CSS = """
:root{--bg:#0f0c0a;--card:#1c1613;--copper:#d97706;--gold:#fbbf24;--text:#f5ebe0;--muted:#a8998a;--line:#2e251f}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;line-height:1.55}
a{color:inherit;text-decoration:none}
.container{max-width:1180px;margin:0 auto;padding:0 20px}
nav{background:var(--card);border-bottom:2px solid var(--copper);position:sticky;top:0;z-index:10}
nav .container{display:flex;align-items:center;justify-content:space-between;height:64px}
.logo{font-size:1.4rem;font-weight:800;color:var(--gold);letter-spacing:.5px}
.logo span{color:var(--copper)}
.nav-links{display:flex;gap:26px;align-items:center}
.nav-links a:hover{color:var(--gold)}
.cart{background:var(--copper);color:#fff;padding:7px 14px;border-radius:999px;font-weight:600}
.cart span{background:var(--bg);color:var(--gold);border-radius:999px;padding:1px 9px;margin-left:6px}
.btn{display:inline-block;border:none;cursor:pointer;border-radius:8px;padding:10px 16px;font-weight:600;font-size:.95rem;transition:.15s}
.btn-primary{background:linear-gradient(135deg,var(--copper),var(--gold));color:#1a0f05}
.btn-primary:hover{filter:brightness(1.1);transform:translateY(-1px)}
.btn-ghost{background:transparent;border:1px solid var(--copper);color:var(--gold)}
.btn-ghost:hover{background:var(--copper);color:#fff}
.btn:disabled{opacity:.4;cursor:not-allowed}
.hero{background:radial-gradient(circle at 20% 20%,#3a2410,var(--bg) 70%);padding:70px 0;text-align:center;border-bottom:1px solid var(--line)}
.hero h1{font-size:2.6rem;color:var(--gold)}
.hero p{color:var(--muted);max-width:620px;margin:14px auto 22px}
.toolbar{padding:28px 0 10px}
.search{width:100%;padding:13px 16px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--text);font-size:1rem}
.search:focus,input:focus,textarea:focus{outline:2px solid var(--copper)}
.filters{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px}
.chip{background:var(--card);border:1px solid var(--line);color:var(--text);padding:8px 16px;border-radius:999px;cursor:pointer}
.chip.active,.chip:hover{background:var(--copper);border-color:var(--copper);color:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:22px;padding:20px 0 60px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;position:relative;display:flex;flex-direction:column;transition:.2s}
.card:hover{border-color:var(--copper);transform:translateY(-3px)}
.card img{width:100%;aspect-ratio:3/2;object-fit:cover}
.card .body{padding:14px;display:flex;flex-direction:column;gap:6px;flex:1}
.cat{color:var(--copper);font-size:.8rem;text-transform:uppercase;letter-spacing:.6px}
.name{font-weight:700}
.price{color:var(--gold);font-size:1.2rem;font-weight:800}
.old{color:var(--muted);text-decoration:line-through;font-size:.9rem;margin-left:8px;font-weight:400}
.actions{display:flex;gap:8px;margin-top:auto;padding-top:10px}
.actions .btn{flex:1;text-align:center}
.badge{position:absolute;top:10px;padding:4px 10px;border-radius:6px;font-size:.78rem;font-weight:700}
.badge.disc{left:10px;background:var(--copper);color:#fff}
.badge.stock{right:10px;background:#7f1d1d;color:#fecaca}
.empty{text-align:center;color:var(--muted);padding:50px 0;grid-column:1/-1}
.toast{position:fixed;bottom:24px;right:24px;background:var(--gold);color:#1a0f05;padding:12px 18px;border-radius:10px;font-weight:700;opacity:0;transform:translateY(10px);transition:.25s;pointer-events:none}
.toast.show{opacity:1;transform:none}
footer{border-top:1px solid var(--line);padding:26px 0;text-align:center;color:var(--muted);font-size:.9rem}
.detail{display:grid;grid-template-columns:1fr 1fr;gap:40px;padding:50px 0}
.detail img{width:100%;border-radius:16px;border:1px solid var(--line)}
.detail h1{color:var(--gold);margin:6px 0 10px}
.detail ul{margin:14px 0 20px 22px;color:var(--muted)}
.detail ul li{margin:4px 0}
.qty{display:inline-flex;align-items:center;border:1px solid var(--copper);border-radius:10px;overflow:hidden;margin-right:12px}
.qty button{background:var(--card);color:var(--gold);border:none;width:40px;height:42px;font-size:1.2rem;cursor:pointer}
.qty button:disabled{opacity:.35;cursor:not-allowed}
.qty span{min-width:46px;text-align:center;font-weight:700}
.notfound{text-align:center;padding:100px 0}
.notfound h2{color:var(--gold);margin-bottom:12px}
.info-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;padding:40px 0 10px}
.info{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--copper);border-radius:12px;padding:20px}
.info h3{color:var(--gold);margin-bottom:6px}
.info p{color:var(--muted)}
h2.sec{color:var(--gold);margin:36px 0 16px}
.acc-item{background:var(--card);border:1px solid var(--line);border-radius:10px;margin-bottom:10px;overflow:hidden}
.acc-q{width:100%;text-align:left;background:none;border:none;color:var(--text);padding:15px 18px;font-size:1rem;font-weight:600;cursor:pointer;display:flex;justify-content:space-between}
.acc-q::after{content:'+';color:var(--copper);font-size:1.3rem}
.acc-item.open .acc-q::after{content:'\\2212'}
.acc-a{max-height:0;overflow:hidden;color:var(--muted);padding:0 18px;transition:max-height .3s,padding .3s}
.acc-item.open .acc-a{max-height:200px;padding:0 18px 16px}
form{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;margin-bottom:60px}
.field{margin-bottom:16px}
label{display:block;margin-bottom:6px;font-weight:600}
input,textarea{width:100%;padding:11px 13px;background:var(--bg);border:1px solid var(--line);border-radius:8px;color:var(--text);font:inherit}
textarea{min-height:130px;resize:vertical}
.err{color:#fca5a5;font-size:.85rem;min-height:1.1em;margin-top:4px}
.invalid{border-color:#ef4444}
.success{background:#14532d;color:#bbf7d0;padding:14px;border-radius:10px;margin-bottom:16px;display:none}
@media(max-width:760px){.detail{grid-template-columns:1fr}.hero h1{font-size:2rem}.nav-links{gap:14px}}
""".strip()

NAV = """<nav><div class="container">
  <a href="index.html" class="logo">Nordic<span>Brew</span></a>
  <div class="nav-links">
    <a href="index.html">Anasayfa</a>
    <a href="contact.html">İletişim</a>
    <a href="index.html" class="cart">🛒 Sepet<span id="sepet-sayac">0</span></a>
  </div></div></nav>"""

FOOTER = '<footer><div class="container">© 2026 NordicBrew — Nitelikli kahve, profesyonel ekipman.</div></footer><div class="toast" id="toast"></div>'

CART_JS = """
const CART_KEY='nordicbrew_cart';
function getCart(){try{return JSON.parse(localStorage.getItem(CART_KEY))||[]}catch(e){return[]}}
function saveCart(c){try{localStorage.setItem(CART_KEY,JSON.stringify(c))}catch(e){}updateBadge()}
function updateBadge(){const n=getCart().reduce((s,i)=>s+i.qty,0);const el=document.getElementById('sepet-sayac');if(el)el.textContent=n}
function toast(msg){const t=document.getElementById('toast');if(!t)return;t.textContent=msg;t.classList.add('show');setTimeout(()=>t.classList.remove('show'),1800)}
function addToCart(p,qty){
  qty=qty||1;const cart=getCart();const it=cart.find(i=>i.id===p.id);const cur=it?it.qty:0;
  if(cur+qty>p.stock){toast('Stok sınırı: en fazla '+p.stock+' adet');return false}
  if(it)it.qty+=qty;else cart.push({id:p.id,qty:qty});
  saveCart(cart);toast(p.name+' sepete eklendi');return true}
const fmt=n=>new Intl.NumberFormat('tr-TR').format(n)+' ₺';
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
updateBadge();
""".strip()

INDEX_TPL = """<!DOCTYPE html>
<html lang="tr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NordicBrew — Nitelikli Kahve & Barista Ekipmanları</title><style>__CSS__</style></head><body>
__NAV__
<header class="hero"><div class="container">
<h1>Fincanındaki Kuzey Işığı ☕</h1>
<p>Dünyanın dört bir yanından nitelikli çekirdekler ve profesyonel barista ekipmanları. Evinde kafe kalitesini yakala.</p>
<a href="#urunler" class="btn btn-primary">Ürünleri Keşfet</a></div></header>
<main class="container" id="urunler">
<div class="toolbar"><input id="arama" class="search" type="search" placeholder="Ürün ara: espresso, V60, Etiyopya...">
<div class="filters" id="filtreler"></div></div>
<div class="grid" id="grid"></div></main>
__FOOTER__
<script>
__CARTJS__
let products=[],activeCat='Tümü',query='';
function card(p){
  const disc=p.old_price?Math.round((1-p.price/p.old_price)*100):0;
  const low=p.stock>0&&p.stock<=10;
  return `<article class="card">
    ${disc?`<span class="badge disc">%${disc} indirim</span>`:''}
    ${low?`<span class="badge stock">Son ${p.stock} ürün!</span>`:''}
    <img src="${esc(p.image)}" alt="${esc(p.name)}" loading="lazy">
    <div class="body"><span class="cat">${esc(p.category)}</span><div class="name">${esc(p.name)}</div>
    <div class="price">${fmt(p.price)}${p.old_price?`<span class="old">${fmt(p.old_price)}</span>`:''}</div>
    <div class="actions"><a class="btn btn-ghost" href="product.html?id=${p.id}">Detaylar</a>
    <button class="btn btn-primary" data-add="${p.id}" ${p.stock===0?'disabled':''}>${p.stock===0?'Tükendi':'Sepete Ekle'}</button></div></div></article>`}
function render(){
  const q=query.trim().toLocaleLowerCase('tr');
  const list=products.filter(p=>(activeCat==='Tümü'||p.category===activeCat)&&(!q||(p.name+' '+p.category+' '+p.description).toLocaleLowerCase('tr').includes(q)));
  document.getElementById('grid').innerHTML=list.length?list.map(card).join(''):'<div class="empty">Aramanızla eşleşen ürün bulunamadı.</div>'}
function buildFilters(){
  const cats=['Tümü',...new Set(products.map(p=>p.category))];
  const box=document.getElementById('filtreler');
  box.innerHTML=cats.map(c=>`<button class="chip ${c===activeCat?'active':''}" data-cat="${esc(c)}">${esc(c)}</button>`).join('')}
document.getElementById('filtreler').addEventListener('click',e=>{const b=e.target.closest('[data-cat]');if(!b)return;activeCat=b.dataset.cat;buildFilters();render()});
document.getElementById('arama').addEventListener('input',e=>{query=e.target.value;render()});
document.getElementById('grid').addEventListener('click',e=>{const b=e.target.closest('[data-add]');if(!b)return;const p=products.find(x=>x.id===+b.dataset.add);if(p)addToCart(p,1)});
fetch('products.json').then(r=>r.json()).then(d=>{products=d;buildFilters();render()})
.catch(()=>{document.getElementById('grid').innerHTML='<div class="empty">Ürünler yüklenemedi. Siteyi bir yerel sunucu veya GitHub Pages üzerinden açın.</div>'});
</script></body></html>"""

PRODUCT_TPL = """<!DOCTYPE html>
<html lang="tr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ürün Detayı — NordicBrew</title><style>__CSS__</style></head><body>
__NAV__
<main class="container" id="icerik"></main>
__FOOTER__
<script>
__CARTJS__
const id=parseInt(new URLSearchParams(location.search).get('id'),10);
const root=document.getElementById('icerik');
function notFound(){root.innerHTML='<div class="notfound"><h2>Ürün bulunamadı</h2><p>Aradığınız ürün mevcut değil veya kaldırılmış olabilir.</p><br><a class="btn btn-primary" href="index.html">Mağazaya Dön</a></div>'}
fetch('products.json').then(r=>r.json()).then(list=>{
  const p=list.find(x=>x.id===id);if(!id||!p){notFound();return}
  document.title=p.name+' — NordicBrew';
  const disc=p.old_price?Math.round((1-p.price/p.old_price)*100):0;
  let qty=p.stock>0?1:0;
  root.innerHTML=`<section class="detail"><img src="${esc(p.image)}" alt="${esc(p.name)}">
  <div><span class="cat">${esc(p.category)}</span><h1>${esc(p.name)}</h1>
  <div class="price">${fmt(p.price)}${p.old_price?`<span class="old">${fmt(p.old_price)}</span> <span class="badge disc" style="position:static;display:inline-block;margin-left:8px">%${disc} indirim</span>`:''}</div>
  <p style="margin-top:12px;color:var(--muted)">${esc(p.description)}</p>
  <h3 style="margin-top:18px;color:var(--gold)">Teknik Özellikler</h3>
  <ul>${p.specs.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>
  <p style="margin-bottom:14px">${p.stock===0?'<strong style="color:#fca5a5">Tükendi</strong>':p.stock<=10?`<strong style="color:#fca5a5">Son ${p.stock} ürün!</strong>`:`Stok: ${p.stock} adet`}</p>
  <div class="qty"><button id="eksi" aria-label="Azalt">-</button><span id="adet">${qty}</span><button id="arti" aria-label="Artır">+</button></div>
  <button class="btn btn-primary" id="ekle" ${p.stock===0?'disabled':''}>Sepete Ekle</button></div></section>`;
  const adet=document.getElementById('adet'),eksi=document.getElementById('eksi'),arti=document.getElementById('arti');
  function sync(){adet.textContent=qty;eksi.disabled=qty<=1;arti.disabled=qty>=p.stock}
  eksi.onclick=()=>{if(qty>1){qty--;sync()}};arti.onclick=()=>{if(qty<p.stock){qty++;sync()}};sync();
  document.getElementById('ekle').onclick=()=>{if(qty>0)addToCart(p,qty)};
}).catch(notFound);
</script></body></html>"""

CONTACT_TPL = """<!DOCTYPE html>
<html lang="tr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>İletişim — NordicBrew</title><style>__CSS__</style></head><body>
__NAV__
<main class="container">
<div class="info-grid">
 <div class="info"><h3>🚚 Kargo Bilgisi</h3><p>Siparişler 24 saat içinde kargolanır. 1.500 ₺ üzeri alışverişlerde kargo ücretsizdir. Çekirdek kahveler kavurma tarihiyle taze gönderilir.</p></div>
 <div class="info"><h3>🛡️ Garanti</h3><p>Espresso makineleri ve öğütücülerde 2 yıl yetkili servis garantisi. Aksesuarlarda 14 gün koşulsuz iade.</p></div>
 <div class="info"><h3>☎️ Destek</h3><p>Hafta içi 09:00–18:00 arası destek@nordicbrew.example adresinden bize ulaşın.</p></div>
</div>
<h2 class="sec">Sıkça Sorulan Sorular</h2>
<div id="sss">
 <div class="acc-item"><button class="acc-q">Kahve çekirdekleri ne zaman kavruluyor?</button><div class="acc-a">Her sipariş, kargolanmadan en fazla 3 gün önce kavrulmuş çekirdeklerle hazırlanır.</div></div>
 <div class="acc-item"><button class="acc-q">Espresso makinesi için kurulum desteği var mı?</button><div class="acc-a">Evet, ilk kurulum ve temizlik rehberi video bağlantısıyla birlikte gönderilir; ayrıca telefonla destek veriyoruz.</div></div>
 <div class="acc-item"><button class="acc-q">İade ve değişim koşulları nelerdir?</button><div class="acc-a">Açılmamış ekipmanlar 14 gün içinde iade edilebilir. Açılmış kahve paketleri hijyen nedeniyle iade alınmaz.</div></div>
 <div class="acc-item"><button class="acc-q">Hangi öğütme kalınlığını seçmeliyim?</button><div class="acc-a">Espresso için ince, V60 ve Chemex için orta, French press için kalın öğütme önerilir.</div></div>
 <div class="acc-item"><button class="acc-q">Toptan veya kafe siparişi verebilir miyim?</button><div class="acc-a">Kafe ve ofisler için özel fiyat sunuyoruz. İletişim formundan bize yazmanız yeterli.</div></div>
</div>
<h2 class="sec">Bize Yazın</h2>
<form id="form" novalidate>
 <div class="success" id="basari">Teşekkürler! Mesajınız bize ulaştı, en kısa sürede dönüş yapacağız.</div>
 <div class="field"><label for="ad">Ad Soyad</label><input id="ad" name="ad" type="text"><div class="err" data-for="ad"></div></div>
 <div class="field"><label for="eposta">E-posta</label><input id="eposta" name="eposta" type="email"><div class="err" data-for="eposta"></div></div>
 <div class="field"><label for="konu">Konu</label><input id="konu" name="konu" type="text"><div class="err" data-for="konu"></div></div>
 <div class="field"><label for="mesaj">Mesaj</label><textarea id="mesaj" name="mesaj"></textarea><div class="err" data-for="mesaj"></div></div>
 <button type="submit" class="btn btn-primary">Gönder</button>
</form></main>
__FOOTER__
<script>
__CARTJS__
document.querySelectorAll('.acc-q').forEach(b=>b.addEventListener('click',()=>{
  const item=b.parentElement,was=item.classList.contains('open');
  document.querySelectorAll('.acc-item').forEach(i=>i.classList.remove('open'));
  if(!was)item.classList.add('open')}));
const rules={
  ad:v=>v.trim().length>=3?'':'Ad soyad en az 3 karakter olmalı.',
  eposta:v=>/^[^\\s@]+@[^\\s@]+\\.[^\\s@]{2,}$/.test(v.trim())?'':'Geçerli bir e-posta adresi girin.',
  konu:v=>v.trim().length>=3?'':'Konu en az 3 karakter olmalı.',
  mesaj:v=>v.trim().length>=10?'':'Mesaj en az 10 karakter olmalı.'};
function check(name){
  const el=document.getElementById(name),msg=rules[name](el.value);
  document.querySelector('[data-for="'+name+'"]').textContent=msg;el.classList.toggle('invalid',!!msg);return !msg}
Object.keys(rules).forEach(n=>document.getElementById(n).addEventListener('input',()=>check(n)));
document.getElementById('form').addEventListener('submit',e=>{
  e.preventDefault();const ok=Object.keys(rules).map(check).every(Boolean);
  const s=document.getElementById('basari');
  if(ok){s.style.display='block';e.target.reset();window.scrollTo({top:s.offsetTop-100,behavior:'smooth'})}else s.style.display='none'});
</script></body></html>"""


def render_template(tpl):
    return (tpl.replace("__CSS__", CSS).replace("__NAV__", NAV)
               .replace("__FOOTER__", FOOTER).replace("__CARTJS__", CART_JS))


FALLBACK_HTML = {
    "index.html": INDEX_TPL, "product.html": PRODUCT_TPL, "contact.html": CONTACT_TPL,
}

# Gemini ciktisinin kabul icin icermesi gereken isaretler
REQUIRED = {
    "index.html": ["sepet-sayac", "Sepete Ekle", "Detaylar", "product.html?id=", "Son "],
    "product.html": ["Ürün bulunamadı", "URLSearchParams", "<ul", "sepet-sayac"],
    "contact.html": ["sepet-sayac", "<form", "addEventListener"],
}


def html_ok(name, html):
    low = html.lower()
    return "<html" in low and all(m.lower() in low for m in REQUIRED[name])


# --------------------------------------------------------------------------
# ANA AKIS
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="NordicBrew e-ticaret sitesi üretici")
    ap.add_argument("--auto", action="store_true", help="NordicBrew konseptiyle otomatik üret (varsayılan)")
    ap.add_argument("--offline", action="store_true", help="Gemini'yi atla, yerleşik şablonları kullan")
    ap.add_argument("--out", default=OUT_DIR, help="Çıktı klasörü")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    print(f"[+] Konsept: {BRAND} — {SECTOR}")

    sections, source = {}, "yerleşik şablon"
    if not args.offline:
        try:
            print(f"[+] Gemini isteği gönderiliyor ({MODEL}, temperature={TEMPERATURE}, max_output_tokens={MAX_OUTPUT_TOKENS})...")
            last_err = None
            for m in [MODEL] + FALLBACK_MODELS:
                try:
                    print(f"[+] Model: {m}")
                    sections = split_sections(call_gemini(PROMPT, m))
                    source = f"Gemini ({m})"
                    break
                except RuntimeError as e:
                    last_err = e
                    if "HTTP 404" not in str(e):
                        raise
                    print(f"[!] {m} kullanılamıyor (404), sıradaki model deneniyor...")
            else:
                raise last_err
        except Exception as e:
            print(f"[!] Gemini kullanılamadı: {e}\n[!] Yerleşik şablonlarla devam ediliyor.")

    # products.json
    products = []
    if SEPARATORS[0] in sections:
        try:
            raw = json.loads(sections[SEPARATORS[0]])
            if isinstance(raw, dict):
                raw = raw.get("products", [])
            products = normalize_products(raw)
        except json.JSONDecodeError as e:
            print(f"[!] Gemini products.json geçersiz: {e}")
    products, added = top_up(products)
    if added:
        print(f"[+] {added} ürün otomatik tamamlandı (toplam {len(products)}).")
    with open(os.path.join(args.out, "products.json"), "w", encoding="utf-8") as f:
        json.dump(products, f, ensure_ascii=False, indent=2)

    # HTML sayfaları
    mapping = {"index.html": SEPARATORS[1], "product.html": SEPARATORS[2], "contact.html": SEPARATORS[3]}
    for fname, sep in mapping.items():
        html = sections.get(sep, "")
        if html and html_ok(fname, html):
            print(f"[+] {fname}: Gemini çıktısı kullanıldı.")
        else:
            if html:
                print(f"[!] {fname}: Gemini çıktısı gereksinimleri karşılamıyor, yerleşik şablon kullanıldı.")
            html = render_template(FALLBACK_HTML[fname])
        with open(os.path.join(args.out, fname), "w", encoding="utf-8") as f:
            f.write(html)

    cats = sorted({p["category"] for p in products})
    print(f"\n[✓] Kaynak: {source} | Ürün: {len(products)} | Kategori: {len(cats)}")
    for c in cats:
        print(f"    - {c}: {sum(1 for p in products if p['category'] == c)}")
    print("[✓] Üretilen: products.json, index.html, product.html, contact.html")
    print("[i] Önizleme: python -m http.server 8000  →  http://localhost:8000")


if __name__ == "__main__":
    sys.exit(main())
