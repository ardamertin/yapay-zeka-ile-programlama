# -*- coding: utf-8 -*-
"""
YAPAY ZEKÂ DESTEKLİ KURUMSAL RAG BİLGİ SİSTEMİ
==============================================
Akış:
  1) Kurum belgesi okunur ve küçük parçalara (chunk) ayrılır.
  2) Kullanıcının sorusu ile her parça arasında benzerlik puanı hesaplanır.
  3) En ilgili en fazla 3 parça seçilir (Retrieval).
  4) Soru + sistem kuralları + seçilen bağlam Gemini API'ye gönderilir (Generation).
  5) Cevap, kullanılan kaynak parçalar ve puanlarla birlikte ekrana yazılır.
  6) Soru, cevap ve tarih/saat rag_log.txt dosyasına kaydedilir.

Kullanım:
  export GEMINI_API_KEY="kendi_anahtarin"     # anahtar kod içinde TUTULMAZ
  python3 rag_sistemi.py                      # etkileşimli mod ("q" ile çıkış)
  python3 rag_sistemi.py --test               # hazır test sorularını çalıştırır

Dış kütüphane gerekmez: yalnızca Python standart kütüphanesi kullanılır.
"""

import json
import math
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime

# --------------------------------------------------------------------------
# AYARLAR
# --------------------------------------------------------------------------
KLASOR = os.path.dirname(os.path.abspath(__file__))
BELGE_DOSYASI = os.path.join(KLASOR, "kurum_belgesi.txt")
LOG_DOSYASI = os.path.join(KLASOR, "rag_log.txt")
TEST_RAPORU = os.path.join(KLASOR, "test_raporu.txt")

# Model adı ortam değişkeniyle değiştirilebilir (model kapatılırsa kodu düzenlemeye gerek kalmaz).
MODEL_ADI = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
SICAKLIK = float(os.environ.get("GEMINI_TEMPERATURE", "0"))  # 0 = daha tutarlı cevap
API_ADRESI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

EN_COK_PARCA = 3     # bağlama en fazla kaç parça eklenecek
MIN_SKOR = 0.30      # bundan düşük puanlı parçalar bağlama eklenmez
ISTEK_ZAMAN_ASIMI = 60  # saniye

BELGE_YOK_CEVABI = "Bu bilgi kurum belgesinde bulunmamaktadır."

# Modele verilen sistem kuralları: belge dışı bilgi kullanmasını engeller.
SISTEM_MESAJI = (
    "Sen bir kurum içi bilgi asistanısın. Sana verilen BAĞLAM, kurum belgesinden "
    "seçilmiş parçalardır.\n"
    "KURALLAR:\n"
    "1. Cevabı YALNIZCA BAĞLAM içindeki bilgilere dayanarak ver.\n"
    "2. Kendi genel bilgini kullanma, tahmin yürütme, bilgi uydurma.\n"
    "3. Sorunun cevabı BAĞLAM içinde açıkça yoksa tam olarak şu cümleyi yaz: "
    f"\"{BELGE_YOK_CEVABI}\"\n"
    "4. Cevabı Türkçe, kısa ve net yaz (en fazla 2-3 cümle)."
)

# Soruda anlam taşımayan, puanlamayı bozan sık kelimeler.
DURAK_KELIMELER = {
    "ne", "nedir", "neler", "nasıl", "neden", "niçin", "nerede", "kim", "kimin",
    "kimden", "kime", "hangi", "kaç", "kadar", "zaman", "mı", "mi", "mu", "mü",
    "midir", "mıdır", "mudur", "müdür", "var", "vardır", "yok", "ve", "veya",
    "ile", "için", "bu", "şu", "o", "bir", "de", "da", "ki", "gibi", "olarak",
    "ise", "ama", "fakat", "en", "çok", "daha", "her", "tüm", "bütün",
}


# --------------------------------------------------------------------------
# 1) BELGEYİ PARÇALAMA
# --------------------------------------------------------------------------
def belgeyi_parcala(metin):
    """Kurum belgesini anlamlı küçük parçalara ayırır.

    Belgedeki her satır tek bir kural/bilgi içerdiği için satır satır bölünür.
    Çok uzun satırlar ayrıca cümle sonlarından (. ! ?) bölünür.
    Çıktı: belge parçalarının listesi.
    """
    parcalar = []
    for satir in metin.splitlines():
        satir = satir.strip().lstrip("•-*").strip()  # madde işaretlerini temizle
        if not satir:
            continue
        if len(satir) > 300:
            cumleler = re.split(r"(?<=[.!?])\s+", satir)
            parcalar.extend(c.strip() for c in cumleler if c.strip())
        else:
            parcalar.append(satir)
    return parcalar


# --------------------------------------------------------------------------
# 2) KELİMELERE AYIRMA
# --------------------------------------------------------------------------
def kelimelere_ayir(metin):
    """Metni küçük harfe çevirir, noktalama işaretlerini temizler, kelimelere böler.

    Türkçe'ye özel küçük harf dönüşümü yapılır (I -> ı, İ -> i); aksi halde
    Python'un lower() fonksiyonu "İ" harfini bozar.
    Çıktı: kelime listesi.
    """
    metin = metin.replace("I", "ı").replace("İ", "i").lower()
    metin = re.sub(r"[^\w\s]", " ", metin)  # noktalama işaretlerini boşluğa çevir
    return metin.split()


def _govde(kelime):
    """Kelime eklerini basitçe yok saymak için kelimenin ilk 4 harfini alır.

    Türkçe ekli bir dildir: "personel", "personelin", "personellerin" aynı
    kökten gelir. Basit ama etkili bir yaklaşım olarak kök yerine ön ek kullanılır.
    """
    return kelime[:4]


def _govdeler_eslesir(a, b):
    """İki gövde eşleşiyor mu? 3 harfli kısa kelimeler ('gün' -> 'günü') için ön ek kontrolü yapar."""
    if a == b:
        return True
    if len(a) == 3 and b.startswith(a):
        return True
    if len(b) == 3 and a.startswith(b):
        return True
    return False


def _anahtar_govdeler(metin):
    """Metindeki anlamlı kelimelerin gövde kümesini döndürür (durak kelimeler atılır)."""
    return {_govde(k) for k in kelimelere_ayir(metin) if k not in DURAK_KELIMELER}


# --------------------------------------------------------------------------
# 3) BENZERLİK HESABI
# --------------------------------------------------------------------------
def idf_tablosu_olustur(parcalar):
    """Her gövdenin kaç parçada geçtiğine göre ağırlık (IDF) tablosu üretir.

    Az parçada geçen (ayırt edici) kelimeler daha yüksek ağırlık alır.
    """
    n = len(parcalar)
    belge_sayilari = {}
    for parca in parcalar:
        for g in _anahtar_govdeler(parca):
            belge_sayilari[g] = belge_sayilari.get(g, 0) + 1
    return {g: math.log((n + 1) / (sayi + 1)) + 1 for g, sayi in belge_sayilari.items()}


def benzerlik_hesapla(soru, parca, idf=None):
    """Soru ile bir belge parçası arasında 0 ile 1 arası benzerlik puanı üretir.

    Puan = (parçada da geçen soru kelimelerinin ağırlığı) / (tüm soru kelimelerinin ağırlığı)
    Ortak kelime yoksa puan 0'dır.
    """
    idf = idf or {}
    soru_govdeleri = _anahtar_govdeler(soru)
    parca_govdeleri = _anahtar_govdeler(parca)
    if not soru_govdeleri:
        return 0.0

    toplam = 0.0
    eslesen = 0.0
    for g in soru_govdeleri:
        agirlik = idf.get(g, math.log(2) + 1)  # belgede hiç geçmeyen kelimeye de ağırlık ver
        toplam += agirlik
        if any(_govdeler_eslesir(g, p) for p in parca_govdeleri):
            eslesen += agirlik
    return eslesen / toplam if toplam else 0.0


# --------------------------------------------------------------------------
# 4) RETRIEVAL
# --------------------------------------------------------------------------
def ilgili_parcalari_getir(soru, parcalar, en_cok=EN_COK_PARCA, min_skor=MIN_SKOR):
    """Tüm parçaları puanlar, büyükten küçüğe sıralar, en iyi parçaları seçer.

    Puanı sıfır olan veya min_skor'dan düşük parçalar elenir.
    Çıktı: [(parça_no, parça_metni, puan), ...] en fazla 'en_cok' elemanlı.
    """
    idf = idf_tablosu_olustur(parcalar)
    puanli = []
    for no, parca in enumerate(parcalar, start=1):
        puan = benzerlik_hesapla(soru, parca, idf)
        if puan > 0 and puan >= min_skor:
            puanli.append((no, parca, puan))
    puanli.sort(key=lambda x: x[2], reverse=True)
    return puanli[:en_cok]


# --------------------------------------------------------------------------
# 5) GENERATION (GEMINI)
# --------------------------------------------------------------------------
def geminiye_sor(soru, secilen_parcalar):
    """Soruyu, sistem kurallarını ve seçilen bağlamı Gemini API'ye gönderir.

    API anahtarı kaynak kodda değil, GEMINI_API_KEY ortam değişkeninde tutulur.
    Çıktı: modelin cevap metni. Hata olursa RuntimeError fırlatır.
    """
    api_anahtari = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_anahtari:
        raise RuntimeError(
            "GEMINI_API_KEY tanımlı değil. Önce şu komutu çalıştırın:\n"
            '  export GEMINI_API_KEY="kendi_anahtarınız"'
        )

    baglam = "\n".join(f"[Parça {no}] {metin}" for no, metin, _ in secilen_parcalar)
    kullanici_mesaji = f"BAĞLAM:\n{baglam}\n\nSORU: {soru}"

    govde = {
        "systemInstruction": {"parts": [{"text": SISTEM_MESAJI}]},
        "contents": [{"role": "user", "parts": [{"text": kullanici_mesaji}]}],
        "generationConfig": {"temperature": SICAKLIK},
    }
    istek = urllib.request.Request(
        API_ADRESI.format(model=MODEL_ADI),
        data=json.dumps(govde).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_anahtari},
        method="POST",
    )

    try:
        veri = None
        for deneme in range(3):  # zaman aşımında en fazla 3 kez dene
            try:
                with urllib.request.urlopen(istek, timeout=ISTEK_ZAMAN_ASIMI) as yanit:
                    veri = json.loads(yanit.read().decode("utf-8"))
                break
            except (socket.timeout, TimeoutError):
                if deneme == 2:
                    raise
            except urllib.error.URLError as hata:
                if deneme == 2 or not isinstance(hata.reason, (socket.timeout, TimeoutError)):
                    raise
    except urllib.error.HTTPError as hata:
        ayrinti = ""
        try:
            ayrinti = json.loads(hata.read().decode("utf-8"))["error"]["message"]
        except Exception:
            pass
        ipucu = {
            400: "İstek geçersiz (model adı veya anahtar hatalı olabilir).",
            403: "API anahtarı geçersiz veya yetkisiz.",
            404: f"Model bulunamadı ({MODEL_ADI}). GEMINI_MODEL ile başka bir model deneyin.",
            429: "İstek sınırı aşıldı, biraz bekleyip tekrar deneyin.",
        }.get(hata.code, "Sunucu tarafında bir hata oluştu.")
        raise RuntimeError(f"Gemini API hatası (HTTP {hata.code}): {ipucu} {ayrinti}".strip())
    except (socket.timeout, TimeoutError):
        raise RuntimeError("Gemini API zaman aşımına uğradı. İnternet bağlantınızı kontrol edin.")
    except urllib.error.URLError as hata:
        raise RuntimeError(f"Gemini API'ye bağlanılamadı (internet bağlantısı?): {hata.reason}")
    except json.JSONDecodeError:
        raise RuntimeError("Gemini API'den okunamayan bir yanıt geldi.")

    adaylar = veri.get("candidates") or []
    if not adaylar:
        sebep = (veri.get("promptFeedback") or {}).get("blockReason", "bilinmiyor")
        raise RuntimeError(f"Gemini cevap üretmedi (neden: {sebep}).")

    parcalar = adaylar[0].get("content", {}).get("parts", [])
    metin = "".join(p.get("text", "") for p in parcalar if not p.get("thought")).strip()
    if not metin:
        raise RuntimeError("Gemini boş cevap döndürdü.")
    return metin


# --------------------------------------------------------------------------
# 6) KAYIT
# --------------------------------------------------------------------------
def sorguyu_kaydet(soru, cevap):
    """Soru, cevap ve tarih/saat bilgisini rag_log.txt dosyasına ekler."""
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_DOSYASI, "a", encoding="utf-8") as dosya:
        dosya.write(f"[{zaman}]\nSORU : {soru}\nCEVAP: {cevap}\n{'-' * 60}\n")


# --------------------------------------------------------------------------
# 7) ANA AKIŞ
# --------------------------------------------------------------------------
def belgeyi_yukle():
    """Belge dosyasını okuyup parçalara ayırır."""
    with open(BELGE_DOSYASI, "r", encoding="utf-8") as dosya:
        return belgeyi_parcala(dosya.read())


def soruyu_isle(soru, parcalar):
    """Tek bir sorunun tüm RAG sürecini çalıştırır, ekrana yazar ve cevabı döndürür."""
    print(f"\nSoru: {soru}")
    print(f"Belgedeki toplam parça sayısı: {len(parcalar)}")

    secilen = ilgili_parcalari_getir(soru, parcalar)
    if secilen:
        print("\nBulunan en ilgili belge parçaları:")
        for no, metin, puan in secilen:
            print(f"  [Parça {no}] (benzerlik puanı: {puan:.2f}) {metin}")
    else:
        print("\nSoruyla yeterince ilgili belge parçası bulunamadı.")

    try:
        if secilen:
            cevap = geminiye_sor(soru, secilen)
        else:
            # Hiç ilgili parça yoksa modele bağlam gönderilmez, sabit cevap verilir.
            cevap = BELGE_YOK_CEVABI
    except RuntimeError as hata:
        cevap = f"HATA: {hata}"
    except Exception as hata:  # beklenmeyen hatalar
        cevap = f"HATA: Beklenmeyen bir sorun oluştu ({type(hata).__name__}: {hata})"

    print(f"\nCevap: {cevap}")
    if secilen:
        kaynaklar = ", ".join(f"Parça {no}" for no, _, _ in secilen)
        print(f"Kullanılan kaynaklar: {kaynaklar}")

    try:
        sorguyu_kaydet(soru, cevap)
    except OSError as hata:
        print(f"Uyarı: Kayıt dosyasına yazılamadı ({hata})")
    return cevap, secilen


TEST_SORULARI = [
    # Belge içi
    "Yarı zamanlı personelin mesai saatleri nedir?",
    "Yıllık izin talebi ne zaman yapılmalıdır?",
    "Sağlık raporu kaç gün içinde teslim edilmelidir?",
    "Uzaktan çalışma için kimden onay alınmalıdır?",
    "Yarı zamanlı personellerin puantaj kayıtları ne zaman sisteme girilmelidir?",
    "Bilgi güvenliği ihlali olursa kime bildirilmelidir?",
    # Belge dışı
    "Çalışanlara yemek kartı veriliyor mu?",
    "Şirketin kaç çalışanı vardır?",
    "Maaşlar hangi gün ödenmektedir?",
]


def testleri_calistir(parcalar):
    """Hazır test sorularını çalıştırır; sonuçları test_raporu.txt dosyasına da yazar."""
    satirlar = [f"RAG TEST RAPORU - {datetime.now():%Y-%m-%d %H:%M:%S}", f"Model: {MODEL_ADI}", ""]
    for i, soru in enumerate(TEST_SORULARI, start=1):
        cevap, secilen = soruyu_isle(soru, parcalar)
        kaynak = ", ".join(f"Parça {no} ({p:.2f})" for no, _, p in secilen) or "-"
        satirlar += [f"{i}. SORU : {soru}", f"   KAYNAK: {kaynak}", f"   CEVAP : {cevap}", ""]
    with open(TEST_RAPORU, "w", encoding="utf-8") as dosya:
        dosya.write("\n".join(satirlar))
    print(f"\nTest raporu kaydedildi: {TEST_RAPORU}")


def rag_sistemi_calistir():
    """Tüm RAG sürecini yönetir: belgeyi yükler, 'q' girilene kadar soru alır."""
    print("=" * 60)
    print("   YAPAY ZEKÂ DESTEKLİ KURUMSAL RAG BİLGİ SİSTEMİ")
    print("=" * 60)

    try:
        parcalar = belgeyi_yukle()
    except OSError as hata:
        print(f"Belge okunamadı: {hata}")
        return
    print(f"Belge yüklendi, {len(parcalar)} parçaya ayrıldı. Model: {MODEL_ADI}")

    if "--test" in sys.argv:
        testleri_calistir(parcalar)
        return

    while True:
        try:
            soru = input("\nSorunuzu yazın (çıkmak için q): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nÇıkılıyor...")
            break
        if soru.lower() == "q":
            print("Görüşmek üzere!")
            break
        if not soru:
            continue
        soruyu_isle(soru, parcalar)


if __name__ == "__main__":
    rag_sistemi_calistir()
