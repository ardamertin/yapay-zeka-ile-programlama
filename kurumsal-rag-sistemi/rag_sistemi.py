# -*- coding: utf-8 -*-
"""
Yapay Zekâ Destekli Kurumsal RAG Bilgi Sistemi
==============================================
Kurum: KuzeyYıldızı Havacılık & Uzay Sistemleri A.Ş.
Belge: Hangar Güvenliği, İHA Uçuş Operasyonları ve Teknik Bakım Yönetmeliği

Akış (RAG = Retrieval-Augmented Generation):
  1) kurum_belgesi.txt okunur ve parçalara (chunk) bölünür.
  2) Kullanıcının sorusu ve her parça Türkçe uyumlu şekilde kelimelere ayrılır.
  3) TF-IDF ağırlıklı kosinüs benzerliğiyle her parçaya puan verilir.
  4) Puanı 0'dan büyük en ilgili en fazla 3 parça seçilir.
  5) Yalnızca soru + seçilen parçalar Gemini'ye (gemini-3.5-flash, temperature=0.0)
     "belge dışı bilgi kullanma" talimatıyla gönderilir.
  6) Soru, cevap, kullanılan parçalar ve tarih/saat rag_log.txt dosyasına eklenir.

Kullanım:
  python rag_sistemi.py          -> Etkileşimli mod ("q" ile çıkış)
  python rag_sistemi.py --test   -> 8 soruluk otomatik test modu (5 belge içi + 3 belge dışı)
"""

import math
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime

# google-genai kütüphanesi (yeni SDK). Kurulu değilse program çökmesin, kullanıcıya bildirilsin.
try:
    from google import genai
    from google.genai import types
    GENAI_SURUMU = getattr(genai, "__version__", "bilinmiyor")
except ImportError:  # pragma: no cover
    genai = None
    types = None
    GENAI_SURUMU = None

# ---------------------------------------------------------------------------
# Sabit ayarlar
# ---------------------------------------------------------------------------
PROJE_KLASORU = os.path.dirname(os.path.abspath(__file__))
BELGE_DOSYASI = os.path.join(PROJE_KLASORU, "kurum_belgesi.txt")
LOG_DOSYASI = os.path.join(PROJE_KLASORU, "rag_log.txt")
TEST_RAPORU_DOSYASI = os.path.join(PROJE_KLASORU, "TEST_RAPORU.md")
ENV_DOSYASI = os.path.join(PROJE_KLASORU, ".env")

# Not: Ödevde önerilen "gemini-2.5-flash" modeli Google tarafından yeni kullanıcılara kapatıldı
# (API 404 NOT_FOUND döndürüyor). Bu nedenle aynı Flash ailesinin güncel sürümü kullanılıyor.
MODEL_ADI = "gemini-3.5-flash"
SICAKLIK = 0.0  # temperature=0.0 -> deterministik ve halüsinasyona daha kapalı cevaplar
DUSUNME_BUTCESI = 0  # thinking_budget=0 -> modelin "düşünme" adımı kapalı: daha hızlı ve ucuz cevap
BULUNAMADI_MESAJI = "Bu bilgi kurum belgesinde bulunmamaktadır."

# Gemini'ye verilen sistem talimatı: modelin genel bilgisini kullanmasını kesin olarak yasaklar.
SISTEM_TALIMATI = (
    "Sen KuzeyYıldızı Havacılık & Uzay Sistemleri A.Ş.'nin kurumsal bilgi asistanısın.\n"
    "KURALLAR (kesinlikle uy):\n"
    "1. Yalnızca sana 'BAĞLAM' başlığı altında verilen kurum belgesi parçalarını kullanarak cevap ver.\n"
    "2. Kendi genel bilgini, tahminini, internetten veya eğitim verinden bildiklerini ASLA kullanma.\n"
    "3. Bağlam boşsa ya da sorunun cevabı bağlamda açıkça yer almıyorsa, hiçbir açıklama eklemeden "
    f"yalnızca şu cümleyi yaz: \"{BULUNAMADI_MESAJI}\"\n"
    "4. Cevabı kısa, net ve Türkçe yaz; sayı, saat, süre ve birimleri belgedeki gibi aynen aktar.\n"
    "5. Cevabın sonunda dayandığın parça numaralarını '(Kaynak: Parça X)' biçiminde belirt."
)

# Türkçe stop-word (etkisiz kelime) listesi: anlam taşımayan bağlaç, zamir ve soru kelimeleri.
STOP_WORDS = {
    "acaba", "ama", "ancak", "artık", "aslında", "az", "bana", "bazı", "belki", "ben", "beni",
    "benim", "bir", "biri", "birkaç", "birşey", "biz", "bize", "bizim", "bu", "buna", "bunda",
    "bundan", "bunu", "bunun", "da", "daha", "de", "değil", "diye", "en", "gibi", "göre", "hem",
    "hep", "hepsi", "her", "hiç", "için", "ile", "ise", "ve", "veya", "ya", "yani", "ki", "kim",
    "kimse", "mı", "mi", "mu", "mü", "nasıl", "ne", "neden", "nedir", "nerede", "nereye",
    "neresi", "neresidir", "niçin", "niye", "o", "on", "ona", "ondan", "onlar", "onu", "onun",
    "sanki", "siz", "şey", "şu", "şuna", "şunu", "tüm", "çok", "kaç", "kaçta", "kaça", "hangi",
    "hangisi", "olan", "olarak", "olur", "olmalı", "olmalıdır", "olmak", "oldu", "olduğu",
    "olduğunda", "edilir", "edilmeli", "edilmelidir", "edilen", "eder", "etmek", "yapılır",
    "yapılmalı", "yapılmalıdır", "gerekir", "gereklidir", "midir", "mıdır", "müdür", "mudur",
    "dır", "dir", "tır", "tir", "ise", "veya", "yahut", "yalnızca", "sadece", "kadar", "ait",
    "ilgili", "hakkında", "nelerdir", "neler", "şirket", "şirketin", "şirkete", "a", "ş",
}

# Türkçe çekim/yapım ekleri (uzundan kısaya sıralı). Kök sadeleştirmede sondan kırpılır.
TURKCE_EKLER = sorted(
    [
        "lardan", "lerden", "larını", "lerini", "larının", "lerinin", "larda", "lerde",
        "ları", "leri", "lar", "ler", "ndan", "nden", "nın", "nin", "nun", "nün",
        "dan", "den", "tan", "ten", "dır", "dir", "dur", "dür", "tır", "tir", "tur", "tür",
        "malı", "meli", "ması", "mesi", "mak", "mek", "yla", "yle", "sı", "si", "su", "sü",
        "da", "de", "ta", "te", "ya", "ye", "yı", "yi", "yu", "yü", "nı", "ni", "nu", "nü",
        "ın", "in", "un", "ün", "la", "le", "ı", "i", "u", "ü", "a", "e",
    ],
    key=len,
    reverse=True,
)

# Stop-word kontrolünün kökler üzerinde de çalışması için hesaplanır (aşağıda doldurulur).
_STOP_KOKLER = set()

# IDF hesaplamasını her soruda tekrar yapmamak için basit önbellek.
_IDF_ONBELLEK = {}


# ---------------------------------------------------------------------------
# Yardımcı fonksiyonlar
# ---------------------------------------------------------------------------
def turkce_kucuk_harf(metin):
    """Python'un lower() fonksiyonu 'I' ve 'İ' harflerini Türkçeye uygun çevirmez; önce düzeltiriz."""
    return metin.replace("I", "ı").replace("İ", "i").lower()


def koku_bul(kelime):
    """Basit Türkçe kök sadeleştirme: sondaki ekleri kırpar, sonra kökü en fazla 5 harfe indirir.

    Türkçe sondan eklemeli bir dil olduğu için 'batarya', 'bataryalar', 'bataryaların'
    kelimelerinin aynı köke ('batar') inmesi eşleşme başarısını ciddi şekilde artırır.
    Sayılar (ör. 72, 3,80) olduğu gibi korunur.
    """
    if kelime.isdigit():
        return kelime
    for _ in range(3):  # en fazla 3 ek katmanı kırp
        kirpildi = False
        for ek in TURKCE_EKLER:
            if kelime.endswith(ek) and len(kelime) - len(ek) >= 4:
                kelime = kelime[: -len(ek)]
                kirpildi = True
                break
        if not kirpildi:
            break
    return kelime[:5]  # Türkçe bilgi erişiminde yaygın "ilk 5 harf" (F5) kök yaklaşımı


def env_dosyasini_yukle():
    """.env dosyası varsa içindeki anahtarları ortam değişkenlerine yükler (anahtar koda gömülmez)."""
    try:
        from dotenv import load_dotenv  # python-dotenv kuruluysa onu kullan
        load_dotenv(ENV_DOSYASI)
        return
    except ImportError:
        pass
    # python-dotenv yoksa basit elle okuma
    try:
        if os.path.exists(ENV_DOSYASI):
            with open(ENV_DOSYASI, "r", encoding="utf-8") as dosya:
                for satir in dosya:
                    satir = satir.strip()
                    if satir and not satir.startswith("#") and "=" in satir:
                        anahtar, deger = satir.split("=", 1)
                        os.environ.setdefault(anahtar.strip(), deger.strip().strip('"').strip("'"))
    except OSError as hata:
        print(f"[UYARI] .env dosyası okunamadı: {hata}")


def belgeyi_oku(dosya_yolu=BELGE_DOSYASI):
    """Kurum belgesini UTF-8 olarak okur; dosya hatalarını yakalayıp anlaşılır mesaj verir."""
    try:
        with open(dosya_yolu, "r", encoding="utf-8") as dosya:
            return dosya.read()
    except FileNotFoundError:
        print(f"[HATA] Kurum belgesi bulunamadı: {dosya_yolu}")
    except UnicodeDecodeError:
        print("[HATA] Kurum belgesi UTF-8 formatında değil, okunamadı.")
    except OSError as hata:
        print(f"[HATA] Kurum belgesi okunurken hata oluştu: {hata}")
    return ""


# ---------------------------------------------------------------------------
# 1) belgeyi_parcala
# ---------------------------------------------------------------------------
def belgeyi_parcala(metin):
    """Kurum belgesini anlamlı parçalara (chunk) böler ve liste olarak döndürür.

    - Belgedeki her paragraf (boş satırla ayrılmış blok) bir madde/kural olduğundan
      doğal ve anlamlı bir parça kabul edilir.
    - Çok uzun paragraflar (500 karakterden uzun) cümle sınırlarından ikiye bölünür;
      böylece bir parça tek bir konuya odaklı kalır.
    """
    if not metin or not metin.strip():
        return []

    parcalar = []
    paragraflar = re.split(r"\n\s*\n", metin.strip())
    for paragraf in paragraflar:
        paragraf = " ".join(paragraf.split())  # satır içi fazla boşlukları temizle
        if not paragraf:
            continue
        if len(paragraf) <= 500:
            parcalar.append(paragraf)
            continue
        # Uzun paragrafı cümlelere ayırıp ~500 karakterlik gruplar halinde birleştir
        cumleler = re.split(r"(?<=[.!?;])\s+", paragraf)
        tampon = ""
        for cumle in cumleler:
            if tampon and len(tampon) + len(cumle) > 500:
                parcalar.append(tampon.strip())
                tampon = ""
            tampon += " " + cumle
        if tampon.strip():
            parcalar.append(tampon.strip())
    return parcalar


# ---------------------------------------------------------------------------
# 2) kelimelere_ayir
# ---------------------------------------------------------------------------
def kelimelere_ayir(metin):
    """Metni Türkçe kurallarına uygun şekilde işleyip kök kelime listesi döndürür.

    Adımlar:
      a) Türkçe uyumlu küçük harfe çevirme (I->ı, İ->i)
      b) Kesme işaretli ekleri (ör. 'nin) ve noktalama işaretlerini temizleme (harf ve rakam dışındaki her şey boşluk olur)
      c) Stop-word (etkisiz kelime) temizliği
      d) Ek kırpma + 5 harfe indirme ile kök sadeleştirme
    """
    if not metin:
        return []
    metin = turkce_kucuk_harf(metin)
    # Kesme işaretinden sonraki özel isim eklerini at (ör. "türkiye'nin" -> "türkiye")
    metin = re.sub(r"['’]\w+", " ", metin)
    metin = re.sub(r"[^\w\s]|_", " ", metin)  # noktalama temizliği (Türkçe harfler \w kapsamında)
    kelimeler = []
    for kelime in metin.split():
        if kelime in STOP_WORDS or len(kelime) < 2:
            continue
        kok = koku_bul(kelime)
        if kok in _STOP_KOKLER:
            continue
        kelimeler.append(kok)
    return kelimeler


# Stop-word'lerin kök hallerini hesapla (ör. "olmalıdır" -> "olmal"); kök düzeyinde de elenir.
_STOP_KOKLER.update(koku_bul(k) for k in STOP_WORDS if len(k) > 3)


def _idf_hesapla(tum_parcalar):
    """Tüm parçalar üzerinden her kökün IDF (ters belge sıklığı) değerini hesaplar.

    IDF = ln((N + 1) / (df + 1)) + 1  (yumuşatılmış; her kelime pozitif ağırlık alır)
    Nadir geçen kelimeler (ör. 'batarya') yüksek, her yerde geçen kelimeler düşük ağırlık alır.
    """
    anahtar = tuple(tum_parcalar)
    if anahtar in _IDF_ONBELLEK:
        return _IDF_ONBELLEK[anahtar]
    n = len(tum_parcalar)
    belge_sikligi = Counter()
    for parca in tum_parcalar:
        belge_sikligi.update(set(kelimelere_ayir(parca)))
    idf = {kok: math.log((n + 1) / (df + 1)) + 1.0 for kok, df in belge_sikligi.items()}
    _IDF_ONBELLEK[anahtar] = idf
    return idf


# ---------------------------------------------------------------------------
# 3) benzerlik_hesapla
# ---------------------------------------------------------------------------
def benzerlik_hesapla(soru, parca, tum_parcalar=None):
    """Soru ile bir belge parçası arasındaki benzerliği 0.0 - 1.0 arası sayı olarak döndürür.

    - Soru ve parça köklerine ayrılır.
    - Hiç ortak kök yoksa parça alakasızdır ve doğrudan 0.0 döner.
    - tum_parcalar verilmişse TF-IDF vektörleri, verilmemişse yalnızca TF (terim sıklığı)
      vektörleri oluşturulur ve kosinüs benzerliği hesaplanır.
    """
    soru_kokleri = kelimelere_ayir(soru)
    parca_kokleri = kelimelere_ayir(parca)
    if not soru_kokleri or not parca_kokleri:
        return 0.0

    ortak = set(soru_kokleri) & set(parca_kokleri)
    if not ortak:
        return 0.0  # ortak kelime yok -> alakasız parça

    idf = _idf_hesapla(tum_parcalar) if tum_parcalar else {}
    soru_tf = Counter(soru_kokleri)
    parca_tf = Counter(parca_kokleri)

    def agirlik(tf, kok):
        # Bilinmeyen (belgede hiç geçmeyen) kök için IDF = 1.0 kabul edilir
        return tf * idf.get(kok, 1.0)

    soru_vektor = {k: agirlik(v, k) for k, v in soru_tf.items()}
    parca_vektor = {k: agirlik(v, k) for k, v in parca_tf.items()}

    pay = sum(soru_vektor[k] * parca_vektor[k] for k in ortak)
    soru_norm = math.sqrt(sum(v * v for v in soru_vektor.values()))
    parca_norm = math.sqrt(sum(v * v for v in parca_vektor.values()))
    if soru_norm == 0 or parca_norm == 0:
        return 0.0
    return round(pay / (soru_norm * parca_norm), 4)


# ---------------------------------------------------------------------------
# 4) ilgili_parcalari_getir
# ---------------------------------------------------------------------------
def ilgili_parcalari_getir(soru, parcalar, en_fazla=3):
    """Tüm parçaları puanlar ve en ilgili parçaları döndürür.

    Dönüş biçimi: [(parca_no, parca_metni, puan), ...]
      - parca_no 1'den başlar (kullanıcıya gösterilen numara).
      - Yalnızca puanı 0'dan büyük olan parçalar alınır.
      - Puanlar büyükten küçüğe sıralanır, en fazla `en_fazla` (varsayılan 3) parça döner.
    """
    sonuclar = []
    for indeks, parca in enumerate(parcalar, start=1):
        puan = benzerlik_hesapla(soru, parca, parcalar)
        if puan > 0:
            sonuclar.append((indeks, parca, puan))
    sonuclar.sort(key=lambda x: x[2], reverse=True)
    return sonuclar[:en_fazla]


# ---------------------------------------------------------------------------
# 5) geminiye_sor
# ---------------------------------------------------------------------------
def geminiye_sor(soru, ilgili_parcalar):
    """Soruyu ve YALNIZCA seçilen bağlam parçalarını Gemini'ye gönderir, cevabı döndürür.

    - Sistem talimatı modelin genel bilgisini kullanmasını yasaklar; bağlam boşsa veya
      cevap bağlamda yoksa model "Bu bilgi kurum belgesinde bulunmamaktadır." demek zorundadır.
    - Model: gemini-3.5-flash (MODEL_ADI), temperature=0.0, thinking_budget=0
    - API anahtarı GEMINI_API_KEY ortam değişkeninden (veya .env dosyasından) okunur.
    - Tüm API hataları yakalanır; program çökmez.
    """
    # Bağlam metnini oluştur (sadece seçilen parçalar gönderilir, belgenin tamamı değil)
    if ilgili_parcalar:
        baglam = "\n\n".join(f"[Parça {no}] {metin}" for no, metin, _ in ilgili_parcalar)
    else:
        baglam = "(Bağlam boş: kurum belgesinde bu soruyla ilgili hiçbir parça bulunamadı.)"
    istem = f"BAĞLAM:\n{baglam}\n\nSORU: {soru}\n\nCEVAP:"

    api_anahtari = os.environ.get("GEMINI_API_KEY")
    if genai is None:
        if not ilgili_parcalar:
            return BULUNAMADI_MESAJI
        return "[HATA] google-genai kütüphanesi kurulu değil. Kurulum: pip install google-genai"
    if not api_anahtari:
        # Bağlam boşsa cevap zaten kesin: belge dışı soru. API'ye gerek kalmadan güvenli cevap.
        if not ilgili_parcalar:
            return BULUNAMADI_MESAJI
        return "[HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı."

    # Geçici sunucu hatalarında (503 yoğunluk, 429 kota, 500) birkaç kez bekleyip yeniden dene
    deneme_sayisi = 4
    for deneme in range(1, deneme_sayisi + 1):
        try:
            istemci = genai.Client(api_key=api_anahtari)
            yanit = istemci.models.generate_content(
                model=MODEL_ADI,
                contents=istem,
                config=types.GenerateContentConfig(
                    system_instruction=SISTEM_TALIMATI,
                    temperature=SICAKLIK,
                    thinking_config=types.ThinkingConfig(thinking_budget=DUSUNME_BUTCESI),
                ),
            )
            cevap = (yanit.text or "").strip()
            return cevap if cevap else BULUNAMADI_MESAJI
        except Exception as hata:  # ağ, kota, geçersiz anahtar, model hatası vb.
            hata_turu = type(hata).__name__
            gecici = getattr(hata, "code", None) in (429, 500, 503)
            if gecici and deneme < deneme_sayisi:
                bekleme = 10 * deneme
                print(f"  [UYARI] Geçici API hatası ({getattr(hata, 'code', '?')}), "
                      f"{bekleme} sn sonra tekrar denenecek ({deneme}/{deneme_sayisi - 1})...")
                time.sleep(bekleme)
                continue
            return f"[HATA] Gemini API çağrısı başarısız oldu ({hata_turu}): {hata}"


# ---------------------------------------------------------------------------
# 6) sorguyu_kaydet
# ---------------------------------------------------------------------------
def sorguyu_kaydet(soru, cevap, kullanilan_parcalar):
    """Soru, cevap, kullanılan parça numaraları ve tarih/saat bilgisini rag_log.txt'ye ekler.

    kullanilan_parcalar: (parca_no, parca_metni, puan) demetlerinden oluşan liste.
    """
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if kullanilan_parcalar:
        parca_bilgisi = ", ".join(f"Parça {no} (puan: {puan:.4f})" for no, _, puan in kullanilan_parcalar)
    else:
        parca_bilgisi = "Yok (ilgili parça bulunamadı)"
    kayit = (
        f"[{zaman}]\n"
        f"Soru: {soru}\n"
        f"Kullanılan parçalar: {parca_bilgisi}\n"
        f"Cevap: {cevap}\n"
        f"{'-' * 70}\n"
    )
    try:
        with open(LOG_DOSYASI, "a", encoding="utf-8") as dosya:
            dosya.write(kayit)
        return True
    except OSError as hata:
        print(f"[HATA] Log dosyasına yazılamadı: {hata}")
        return False


# ---------------------------------------------------------------------------
# Test modu için soru listesi ve rapor üretimi
# ---------------------------------------------------------------------------
TEST_SORULARI = [
    # (soru, tür, beklenen parça no) -> Parça 1 başlık olduğu için Madde N = Parça N+1
    ("Kayıp hangar giriş kartı kaç saat içinde bildirilmelidir?", "Belge içi", 3),
    ("Lityum-polimer bataryalar hangi sıcaklık aralığında depolanmalıdır?", "Belge içi", 14),
    ("Rüzgar hızı kaç km/sa olduğunda İHA uçuşları durdurulur?", "Belge içi", 10),
    ("Gece vardiyasında bakım kayıt defteri saat kaça kadar teslim edilmelidir?", "Belge içi", 16),
    ("Kara kutu verileri uçuştan sonra ne kadar sürede yedeklenmeli ve kaç yıl saklanır?", "Belge içi", 20),
    ("Şirket çalışanlarının yıllık izin hakkı kaç gündür?", "Belge dışı", None),
    ("Personel yemekhanesinde öğle yemeği saat kaçta verilir?", "Belge dışı", None),
    ("Türkiye'nin başkenti neresidir?", "Belge dışı", None),
]


def _soruyu_isle(soru, parcalar):
    """Tek bir soruyu baştan sona işler: getir -> ekrana bas -> Gemini'ye sor -> logla."""
    print(f"\nKullanıcı sorusu: {soru}")
    ilgili = ilgili_parcalari_getir(soru, parcalar, en_fazla=3)
    if ilgili:
        print("Bulunan en ilgili parçalar:")
        for no, metin, puan in ilgili:
            ozet = metin if len(metin) <= 110 else metin[:107] + "..."
            print(f"  - Parça {no:>2} | benzerlik puanı: {puan:.4f} | {ozet}")
    else:
        print("Bulunan en ilgili parçalar: Yok (hiçbir parçanın puanı 0'dan büyük değil)")
    cevap = geminiye_sor(soru, ilgili)
    print(f"Gemini cevabı: {cevap}")
    if sorguyu_kaydet(soru, cevap, ilgili):
        print("(Sorgu rag_log.txt dosyasına kaydedildi.)")
    return ilgili, cevap


def _md_hucre(metin):
    """Markdown tablo hücresi için '|' ve satır sonlarını kaçışlar."""
    return str(metin).replace("|", "\\|").replace("\n", " ")


def _test_raporu_yaz(sonuclar, parca_sayisi, api_var):
    """Otomatik test sonuçlarını TEST_RAPORU.md dosyasına düzenli biçimde yazar."""
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    satirlar = [
        "# TEST RAPORU — Kurumsal RAG Bilgi Sistemi",
        "",
        f"- **Test tarihi:** {zaman}",
        f"- **Kurum belgesi:** `kurum_belgesi.txt` ({parca_sayisi} parça)",
        f"- **Model:** `{MODEL_ADI}` (temperature={SICAKLIK})",
        f"- **google-genai sürümü:** `{GENAI_SURUMU}`",
        f"- **GEMINI_API_KEY durumu:** {'Tanımlı — cevaplar Gemini API tarafından üretildi.' if api_var else 'TANIMLI DEĞİL — belge içi sorularda Gemini çağrılamadı (cevap sütununda hata mesajı görünür). Erişim (retrieval) adımı ve loglama yine de çalıştırıldı. Anahtarı tanımlayıp `python rag_sistemi.py --test` komutunu tekrar çalıştırarak bu raporu yeniden üretebilirsiniz.'}",
        "- **Komut:** `python rag_sistemi.py --test`",
        "",
        "## Özet Tablo",
        "",
        "| # | Tür | Soru | Beklenen parça | Eşleşen parçalar (puan) | Erişim | Yanıt |",
        "|---|-----|------|----------------|-------------------------|--------|-------|",
    ]
    dogru = 0
    for i, (soru, tur, beklenen, ilgili, cevap) in enumerate(sonuclar, start=1):
        eslesme = ", ".join(f"P{no} ({puan:.4f})" for no, _, puan in ilgili) or "— (eşleşme yok)"
        if beklenen is None:
            durum = "Belge dışı → modelin reddetmesi beklenir"
            beklenen_yazi = "—"
        else:
            basarili = bool(ilgili) and ilgili[0][0] == beklenen
            dogru += basarili
            durum = "✅ 1. sırada" if basarili else "❌"
            beklenen_yazi = f"P{beklenen} (Madde {beklenen - 1})"
        satirlar.append(
            f"| {i} | {tur} | {_md_hucre(soru)} | {beklenen_yazi} | {eslesme} | {durum} | {_md_hucre(cevap)} |"
        )
    belge_ici = sum(1 for s in sonuclar if s[2] is not None)
    satirlar += ["", f"**Erişim başarısı (belge içi):** {dogru}/{belge_ici} sorunun doğru parçası en yüksek puanla 1. sırada bulundu."]
    satirlar += ["", "## Ayrıntılı Sonuçlar", ""]
    for i, (soru, tur, _beklenen, ilgili, cevap) in enumerate(sonuclar, start=1):
        satirlar.append(f"### Test {i} — {tur}")
        satirlar.append("")
        satirlar.append(f"**Soru:** {soru}")
        satirlar.append("")
        if ilgili:
            satirlar.append("**Eşleşen parçalar:**")
            satirlar.append("")
            for no, metin, puan in ilgili:
                satirlar.append(f"- **Parça {no}** — benzerlik puanı `{puan:.4f}`: {metin}")
        else:
            satirlar.append("**Eşleşen parçalar:** Yok — hiçbir parça 0'dan büyük puan almadı.")
        satirlar.append("")
        satirlar.append(f"**Yanıt:** {cevap}")
        satirlar.append("")
    try:
        with open(TEST_RAPORU_DOSYASI, "w", encoding="utf-8") as dosya:
            dosya.write("\n".join(satirlar))
        print(f"\nTest raporu yazıldı: {os.path.basename(TEST_RAPORU_DOSYASI)}")
    except OSError as hata:
        print(f"[HATA] Test raporu yazılamadı: {hata}")


# ---------------------------------------------------------------------------
# 7) rag_sistemi_calistir
# ---------------------------------------------------------------------------
def rag_sistemi_calistir():
    """Ana program: başlığı, parça sayısını, soruyu, ilgili parçaları, puanları ve cevabı basar.

    - Argümansız çalıştırılırsa kullanıcı "q" girene kadar soru kabul eder.
    - "--test" argümanıyla çalıştırılırsa 8 test sorusunu (5 belge içi + 3 belge dışı)
      etkileşim beklemeden işler ve TEST_RAPORU.md dosyasını üretir.
    """
    # Windows konsolunda Türkçe karakterlerin doğru görünmesi için UTF-8 çıktı
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    env_dosyasini_yukle()
    test_modu = "--test" in sys.argv[1:]

    print("=" * 78)
    print(" YAPAY ZEKÂ DESTEKLİ KURUMSAL RAG BİLGİ SİSTEMİ")
    print(" KuzeyYıldızı Havacılık & Uzay Sistemleri A.Ş.")
    print(" Hangar Güvenliği, İHA Uçuş Operasyonları ve Teknik Bakım Yönetmeliği")
    print("=" * 78)

    metin = belgeyi_oku()
    parcalar = belgeyi_parcala(metin)
    if not parcalar:
        print("[HATA] Belgeden parça üretilemedi; program sonlandırılıyor.")
        return
    print(f"Belgedeki toplam parça sayısı: {len(parcalar)}")
    print(f"Model: {MODEL_ADI} | temperature={SICAKLIK} | google-genai: {GENAI_SURUMU}")

    api_var = bool(os.environ.get("GEMINI_API_KEY"))
    if not api_var:
        print("[UYARI] GEMINI_API_KEY bulunamadı. Parça erişimi çalışır, ancak Gemini cevap üretemez.")

    if test_modu:
        print(f"\n*** OTOMATİK TEST MODU: {len(TEST_SORULARI)} soru (5 belge içi + 3 belge dışı) ***")
        sonuclar = []
        for sira, (soru, tur, beklenen) in enumerate(TEST_SORULARI, start=1):
            print("\n" + "-" * 78)
            print(f"TEST {sira}/{len(TEST_SORULARI)} [{tur}]")
            ilgili, cevap = _soruyu_isle(soru, parcalar)
            sonuclar.append((soru, tur, beklenen, ilgili, cevap))
        print("\n" + "=" * 78)
        _test_raporu_yaz(sonuclar, len(parcalar), api_var)
        print("Tüm test sonuçları rag_log.txt dosyasına kaydedildi.")
        return

    # Etkileşimli mod
    while True:
        try:
            soru = input("\nSorunuzu yazın (çıkmak için 'q'): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nProgram sonlandırıldı.")
            break
        if soru.lower() == "q":
            print("Çıkış yapılıyor. İyi çalışmalar!")
            break
        if not soru:
            print("Lütfen boş olmayan bir soru girin.")
            continue
        try:
            _soruyu_isle(soru, parcalar)
        except Exception as hata:  # beklenmeyen hatalarda döngü devam etsin
            print(f"[HATA] Soru işlenirken beklenmeyen hata: {hata}")


if __name__ == "__main__":
    rag_sistemi_calistir()
