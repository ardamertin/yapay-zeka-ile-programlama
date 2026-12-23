"""AI destekli test otomasyon aracı.

Python kaynak kodunu analiz eder, OpenAI ile unittest testleri üretir,
subprocess ile çalıştırır, başarısızlıkları AI ile analiz eder ve rapor.txt'ye yazar.
"""

import ast
import os
import re
import subprocess
import sys
from datetime import datetime

KLASOR = os.path.dirname(os.path.abspath(__file__))
TEST_DOSYASI = "test_uretilen.py"
RAPOR_DOSYASI = "rapor.txt"
VARSAYILAN_HEDEF = "hedef.py"
VARSAYILAN_MODEL = "gpt-4o-mini"

# ANSI renkleri (Windows konsolunda etkinleştirmek için os.system(""))
os.system("")
RENK = {
    "OK": "\033[92m",
    "UYARI": "\033[93m",
    "HATA": "\033[91m",
    "AI": "\033[96m",
    "BASLIK": "\033[95m",
    "SIFIR": "\033[0m",
}

TEST_SISTEM_MESAJI = (
    "Sen bir Python test uzmanısın. YALNIZCA doğrudan çalıştırılabilir, unittest tabanlı "
    "Python kodu döndür. Markdown, ``` çitleri, açıklama veya yorum metni ekleme. "
    "Kurallar:\n"
    "- import unittest kullan ve en az 8 test metodu yaz (test_ ile başlayan).\n"
    "- Hedef modülü verilen modül adıyla import et (ör. from <modul> import <fonksiyon>).\n"
    "- Beklenen değerleri modülün docstring'indeki kurallara/şartnameye göre hesapla; "
    "koddaki mevcut davranışı körü körüne kopyalama.\n"
    "- Şu senaryoları kapsa: normal durum; sınır değerler (%0 indirim, %100 indirim, "
    "1000 TL kargo eşiği, 999 ve 1000 TL); hatalı girdi (negatif fiyat, adet<=0); "
    "geçersiz indirim oranı (<0, >100); ondalıklı değer (ör. 99.90); "
    "assertRaises(ValueError); kargo eşiğinin altı ve üstü; büyük değer.\n"
    "- Ondalıklı karşılaştırmalarda assertAlmostEqual kullan.\n"
    "- Dosyanın sonunda if __name__ == '__main__': unittest.main() olsun."
)

HATA_ANALIZ_SISTEM_MESAJI = (
    "Sen deneyimli bir Python yazılım test mühendisisin. Sana başarısız unittest çıktısı "
    "ve test edilen kaynak kod verilecek. Türkçe, kısa ve maddeli yanıt ver: "
    "1) Her başarısız test için hatanın nedeni, "
    "2) Hata kaynak kodda mı yoksa testte mi? (gerekçesiyle), "
    "3) Önerilen düzeltme."
)


# ---------------------------------------------------------------- yardımcılar
def yaz(etiket, mesaj):
    renk = RENK.get(etiket, "")
    print(f"{renk}[{etiket}]{RENK['SIFIR']} {mesaj}")


def girdi_al(istem):
    try:
        return input(istem).strip()
    except EOFError:
        return None


def yeni_durum(hedef):
    return {
        "hedef": hedef,
        "kaynak": None,
        "sozdizimi_ok": None,
        "test_kodu": None,
        "test_kaydedildi": False,
        "calistirma": None,
        "analiz": None,
        "ai_analizi": None,
    }


# ---------------------------------------------------------------- zorunlu fonksiyonlar
def baslik_yaz(metin):
    cizgi = "=" * 60
    print(f"\n{RENK['BASLIK']}{cizgi}\n  {metin}\n{cizgi}{RENK['SIFIR']}")


def kaynak_kodu_oku(dosya_adi):
    yol = os.path.join(KLASOR, dosya_adi)
    try:
        with open(yol, "r", encoding="utf-8") as f:
            icerik = f.read()
        yaz("OK", f"{dosya_adi} okundu ({len(icerik.splitlines())} satır).")
        return icerik
    except FileNotFoundError:
        yaz("HATA", f"Dosya bulunamadı: {dosya_adi}")
    except UnicodeDecodeError:
        yaz("HATA", f"{dosya_adi} UTF-8 olarak okunamadı.")
    except OSError as e:
        yaz("HATA", f"{dosya_adi} okunamadı: {e}")
    return None


def kod_kontrol(kod, ad="kaynak"):
    if not kod or not kod.strip():
        yaz("HATA", f"{ad} kodu boş.")
        return False
    try:
        ast.parse(kod)
        yaz("OK", f"{ad} kodunda sözdizimi hatası yok.")
        return True
    except SyntaxError as e:
        yaz("HATA", f"{ad} kodunda sözdizimi hatası: satır {e.lineno}: {e.msg}")
        return False


def _ai_cagir(sistem, kullanici):
    """OpenAI'ye istek atar; hata durumunda None döner (program çökmez)."""
    anahtar = os.environ.get("OPENAI_API_KEY")
    if not anahtar:
        yaz("HATA", "OPENAI_API_KEY ortam değişkeni tanımlı değil. AI işlemi yapılamadı.")
        return None
    model = os.environ.get("OPENAI_MODEL") or VARSAYILAN_MODEL
    try:
        from openai import OpenAI

        istemci = OpenAI(api_key=anahtar, timeout=90)
        yaz("AI", f"{model} modeline istek gönderiliyor...")
        cevap = istemci.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": sistem},
                {"role": "user", "content": kullanici},
            ],
            temperature=0.2,
        )
        icerik = cevap.choices[0].message.content or ""
        if not icerik.strip():
            yaz("HATA", "AI boş cevap döndürdü.")
            return None
        return icerik
    except ImportError:
        yaz("HATA", "openai paketi yüklü değil (pip install openai).")
    except Exception as e:  # bağlantı, kimlik doğrulama, kota vb.
        yaz("HATA", f"AI isteği başarısız: {type(e).__name__}: {e}")
    return None


def _citleri_temizle(metin):
    eslesme = re.search(r"```(?:python|py)?\s*\n(.*?)```", metin, re.DOTALL)
    if eslesme:
        return eslesme.group(1).strip() + "\n"
    satirlar = [s for s in metin.splitlines() if not s.strip().startswith("```")]
    return "\n".join(satirlar).strip() + "\n"


def _sozdizimi_hatasi(kod):
    try:
        ast.parse(kod)
        return None
    except SyntaxError as e:
        return f"satır {e.lineno}: {e.msg}"


def test_kodu_uret(kaynak, hedef_dosya):
    """AI ile test kodu üretir. Geçerli kod veya None döner."""
    if _sozdizimi_hatasi(kaynak) is not None:
        yaz("HATA", "Sözdizimi hatalı kaynak kod AI'ya gönderilmez.")
        return None
    modul = os.path.splitext(hedef_dosya)[0]
    istek = (
        f"Hedef modül adı: {modul}\n"
        f"Test dosyası aynı klasörde çalışacak ve '{modul}' modülünü import etmeli.\n\n"
        f"Kaynak kod ({hedef_dosya}):\n{kaynak}"
    )
    cevap = _ai_cagir(TEST_SISTEM_MESAJI, istek)
    if cevap is None:
        return None
    kod = _citleri_temizle(cevap)
    hata = _sozdizimi_hatasi(kod)
    if hata is None:
        yaz("OK", "AI test kodu üretti, sözdizimi geçerli.")
        return kod

    yaz("UYARI", f"Üretilen test kodu bozuk ({hata}). AI'dan bir kez düzeltme isteniyor...")
    duzeltme = (
        f"Aşağıdaki Python unittest kodunda sözdizimi hatası var ({hata}). "
        f"Düzeltilmiş kodun tamamını yalnızca Python kodu olarak döndür.\n\n{kod}"
    )
    cevap = _ai_cagir(TEST_SISTEM_MESAJI, duzeltme)
    if cevap is None:
        return None
    kod = _citleri_temizle(cevap)
    hata = _sozdizimi_hatasi(kod)
    if hata is None:
        yaz("OK", "Düzeltilmiş test kodu geçerli.")
        return kod
    yaz("HATA", f"Düzeltilmiş kod da bozuk ({hata}). Sonraki aşamalar durduruldu.")
    return None


def test_dosyasini_kaydet(test_kodu):
    if not test_kodu or not test_kodu.strip():
        yaz("UYARI", "Test kodu boş, dosya kaydedilmedi.")
        return False
    try:
        with open(os.path.join(KLASOR, TEST_DOSYASI), "w", encoding="utf-8") as f:
            f.write(test_kodu)
        yaz("OK", f"Testler {TEST_DOSYASI} dosyasına kaydedildi.")
        return True
    except OSError as e:
        yaz("HATA", f"Test dosyası kaydedilemedi: {e}")
        return False


def testleri_calistir():
    if not os.path.exists(os.path.join(KLASOR, TEST_DOSYASI)):
        yaz("UYARI", f"{TEST_DOSYASI} bulunamadı. Önce test üretin (3).")
        return None
    modul = os.path.splitext(TEST_DOSYASI)[0]
    ortam = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        sonuc = subprocess.run(
            [sys.executable, "-m", "unittest", "-v", modul],
            cwd=KLASOR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=ortam,
        )
    except subprocess.TimeoutExpired:
        yaz("HATA", "Testler zaman aşımına uğradı (120 sn).")
        return None
    except OSError as e:
        yaz("HATA", f"Testler çalıştırılamadı: {e}")
        return None

    cikti = (sonuc.stdout or "") + (sonuc.stderr or "")
    if sonuc.returncode == 0:
        yaz("OK", "Tüm testler geçti (returncode=0).")
    else:
        yaz("UYARI", f"Bazı testler geçmedi (returncode={sonuc.returncode}).")
    return {"returncode": sonuc.returncode, "cikti": cikti}


def test_sonucu_analiz_et(calistirma):
    cikti = calistirma["cikti"]
    m = re.search(r"Ran (\d+) tests?", cikti)
    toplam = int(m.group(1)) if m else 0
    basarisiz = int(re.search(r"failures=(\d+)", cikti).group(1)) if "failures=" in cikti else 0
    hatali = int(re.search(r"errors=(\d+)", cikti).group(1)) if "errors=" in cikti else 0
    atlanan = int(re.search(r"skipped=(\d+)", cikti).group(1)) if "skipped=" in cikti else 0
    basarili = max(toplam - basarisiz - hatali - atlanan, 0)

    ozet = f"{toplam} testin {basarili}'i geçti, {basarisiz}'si başarısız"
    if hatali:
        ozet += f", {hatali}'si hatalı"
    if atlanan:
        ozet += f", {atlanan}'si atlandı"

    analiz = {
        "toplam": toplam,
        "basarili": basarili,
        "basarisiz": basarisiz,
        "hatali": hatali,
        "atlanan": atlanan,
        "ozet": ozet,
    }
    print(f"  Toplam    : {toplam}")
    print(f"  Başarılı  : {basarili}")
    print(f"  Başarısız : {basarisiz}")
    print(f"  Hatalı    : {hatali}")
    yaz("OK" if basarisiz == 0 and hatali == 0 and toplam > 0 else "UYARI", ozet)
    return analiz


def hata_analizi(calistirma, kaynak, analiz):
    if analiz["basarisiz"] == 0 and analiz["hatali"] == 0:
        yaz("OK", "Başarısız test yok, AI hata analizine gerek yok.")
        return "Başarısız test yok."
    cikti = calistirma["cikti"]
    if len(cikti) > 8000:
        cikti = cikti[-8000:]
    istek = (
        "Başarısız test çıktısı:\n" + cikti +
        "\n\nTest edilen kaynak kod:\n" + kaynak +
        "\n\nHata kaynak kodda mı, testte mi? Değerlendir."
    )
    cevap = _ai_cagir(HATA_ANALIZ_SISTEM_MESAJI, istek)
    if cevap is None:
        return None
    yaz("AI", "Hata analizi:")
    print(cevap.strip())
    return cevap.strip()


def rapor_olustur(durum):
    analiz = durum["analiz"] or {}
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    satirlar = [
        "",
        "=" * 60,
        f"TEST RAPORU - {zaman}",
        "=" * 60,
        f"Hedef dosya     : {durum['hedef']}",
        f"Sözdizimi       : {'Geçerli' if durum['sozdizimi_ok'] else 'Hatalı/Kontrol edilmedi'}",
        f"Toplam test     : {analiz.get('toplam', '-')}",
        f"Başarılı        : {analiz.get('basarili', '-')}",
        f"Başarısız       : {analiz.get('basarisiz', '-')}",
        f"Hatalı          : {analiz.get('hatali', '-')}",
        f"Özet            : {analiz.get('ozet', 'Analiz yapılmadı')}",
        "AI analizi      :",
        durum["ai_analizi"] or "(AI analizi yok)",
        "",
    ]
    try:
        with open(os.path.join(KLASOR, RAPOR_DOSYASI), "a", encoding="utf-8") as f:
            f.write("\n".join(satirlar))
        yaz("OK", f"Rapor {RAPOR_DOSYASI} dosyasına eklendi.")
        return True
    except OSError as e:
        yaz("HATA", f"Rapor yazılamadı: {e}")
        return False


# ---------------------------------------------------------------- menü işlemleri
def hedef_sec():
    dosyalar = sorted(
        d for d in os.listdir(KLASOR)
        if d.endswith(".py") and d not in ("main.py", TEST_DOSYASI)
    )
    baslik_yaz("HEDEF DOSYA SEÇİMİ")
    if not dosyalar:
        yaz("UYARI", f"Klasörde test edilecek .py dosyası yok. Varsayılan: {VARSAYILAN_HEDEF}")
        return VARSAYILAN_HEDEF
    for i, d in enumerate(dosyalar, 1):
        print(f"  {i}) {d}")
    secim = girdi_al(f"Hedef dosya numarası (Enter = {VARSAYILAN_HEDEF}): ")
    if secim and secim.isdigit() and 1 <= int(secim) <= len(dosyalar):
        hedef = dosyalar[int(secim) - 1]
    else:
        if secim:
            yaz("UYARI", "Geçersiz seçim, varsayılan kullanılıyor.")
        hedef = VARSAYILAN_HEDEF if VARSAYILAN_HEDEF in dosyalar else dosyalar[0]
    yaz("OK", f"Hedef dosya: {hedef}")
    return hedef


def _kaynak_hazirla(durum):
    if durum["kaynak"] is None:
        durum["kaynak"] = kaynak_kodu_oku(durum["hedef"])
    return durum["kaynak"] is not None


def islem_kaynak_goster(durum):
    if _kaynak_hazirla(durum):
        print(durum["kaynak"])


def islem_sozdizimi(durum):
    if _kaynak_hazirla(durum):
        durum["sozdizimi_ok"] = kod_kontrol(durum["kaynak"], durum["hedef"])


def islem_test_uret(durum):
    if not _kaynak_hazirla(durum):
        return False
    if durum["sozdizimi_ok"] is None:
        yaz("UYARI", "Sözdizimi henüz kontrol edilmemişti, şimdi kontrol ediliyor.")
        durum["sozdizimi_ok"] = kod_kontrol(durum["kaynak"], durum["hedef"])
    if not durum["sozdizimi_ok"]:
        yaz("HATA", "Kaynak kodda sözdizimi hatası var; AI'ya gönderilmedi.")
        return False
    kod = test_kodu_uret(durum["kaynak"], durum["hedef"])
    if kod is None:
        return False
    durum["test_kodu"] = kod
    durum["test_kaydedildi"] = test_dosyasini_kaydet(kod)
    durum["calistirma"] = durum["analiz"] = durum["ai_analizi"] = None
    return durum["test_kaydedildi"]


def islem_testleri_goster(durum):
    if not durum["test_kodu"]:
        yaz("UYARI", "Bu oturumda henüz test üretilmedi. Önce 3 ile test üretin.")
        return
    print(durum["test_kodu"])


def islem_calistir(durum):
    if not durum["test_kaydedildi"]:
        yaz("UYARI", "Test üretilmeden çalıştırma yapılamaz. Önce 3 ile test üretin.")
        return False
    durum["calistirma"] = testleri_calistir()
    durum["analiz"] = durum["ai_analizi"] = None
    if durum["calistirma"]:
        print(durum["calistirma"]["cikti"])
    return durum["calistirma"] is not None


def islem_analiz(durum):
    if not durum["calistirma"]:
        yaz("UYARI", "Analiz için önce testleri çalıştırın (5).")
        return False
    durum["analiz"] = test_sonucu_analiz_et(durum["calistirma"])
    return True


def islem_hata_analizi(durum):
    if not durum["calistirma"]:
        yaz("UYARI", "AI hata analizi için önce testleri çalıştırın (5).")
        return
    if not durum["analiz"]:
        yaz("UYARI", "Sonuçlar henüz analiz edilmemişti, şimdi analiz ediliyor.")
        durum["analiz"] = test_sonucu_analiz_et(durum["calistirma"])
    durum["ai_analizi"] = hata_analizi(durum["calistirma"], durum["kaynak"], durum["analiz"])


def islem_rapor(durum):
    if not durum["analiz"]:
        yaz("UYARI", "Henüz analiz edilmiş test sonucu yok; rapor eksik bilgiyle oluşturulacak.")
    rapor_olustur(durum)
    try:
        with open(os.path.join(KLASOR, RAPOR_DOSYASI), "r", encoding="utf-8") as f:
            print(f.read())
    except OSError as e:
        yaz("HATA", f"Rapor okunamadı: {e}")


def islem_hepsi(durum):
    baslik_yaz("AŞAMA 1: Kaynak kod okunuyor")
    durum["kaynak"] = None
    if not _kaynak_hazirla(durum):
        return
    baslik_yaz("AŞAMA 2: Sözdizimi kontrolü")
    durum["sozdizimi_ok"] = kod_kontrol(durum["kaynak"], durum["hedef"])
    if not durum["sozdizimi_ok"]:
        yaz("HATA", "Sözdizimi hatası nedeniyle işlem durduruldu.")
        return
    baslik_yaz("AŞAMA 3: AI ile test üretimi ve kaydetme")
    if not islem_test_uret(durum):
        yaz("HATA", "Test üretilemedi, sonraki aşamalar durduruldu.")
        return
    baslik_yaz("AŞAMA 4: Üretilen testler")
    islem_testleri_goster(durum)
    baslik_yaz("AŞAMA 5: Testler çalıştırılıyor")
    if not islem_calistir(durum):
        return
    baslik_yaz("AŞAMA 6: Sonuç analizi")
    islem_analiz(durum)
    baslik_yaz("AŞAMA 7: AI hata analizi ve rapor")
    durum["ai_analizi"] = hata_analizi(durum["calistirma"], durum["kaynak"], durum["analiz"])
    rapor_olustur(durum)


def menu():
    baslik_yaz("AI TEST OTOMASYON ARACI - MENÜ")
    print("  1) Kaynak kodu göster")
    print("  2) Sözdizimi kontrolü")
    print("  3) AI ile test üret")
    print("  4) Üretilen testleri göster")
    print("  5) Testleri çalıştır")
    print("  6) Sonuçları analiz et")
    print("  7) AI hata analizi")
    print("  8) Rapor oluştur / göster")
    print("  9) Hepsini sırayla çalıştır")
    print("  0) Çıkış")
    return girdi_al("Seçiminiz: ")


def main():
    baslik_yaz("AI DESTEKLİ TEST OTOMASYON ARACI")
    durum = yeni_durum(hedef_sec())
    islemler = {
        "1": islem_kaynak_goster,
        "2": islem_sozdizimi,
        "3": islem_test_uret,
        "4": islem_testleri_goster,
        "5": islem_calistir,
        "6": islem_analiz,
        "7": islem_hata_analizi,
        "8": islem_rapor,
        "9": islem_hepsi,
    }
    while True:
        secim = menu()
        if secim is None or secim == "0":
            yaz("OK", "Çıkılıyor.")
            break
        islem = islemler.get(secim)
        if islem is None:
            yaz("UYARI", "Geçersiz seçim. Lütfen 0-9 arasında bir numara girin.")
            continue
        try:
            islem(durum)
        except Exception as e:  # beklenmeyen durumlarda menüye dön
            yaz("HATA", f"Beklenmeyen hata: {type(e).__name__}: {e}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        yaz("OK", "Kullanıcı tarafından durduruldu.")
