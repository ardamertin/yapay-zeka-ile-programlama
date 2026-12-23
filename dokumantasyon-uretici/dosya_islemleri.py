import os
import shutil
from datetime import datetime

from ayarlar import CIKTI_KLASORU, DILLER, HARIC_KLASORLER, KARAKTER_SINIRI


def dil_belirle(yol):
    uzanti = os.path.splitext(yol)[1].lower()
    return DILLER.get(uzanti)


def kaynak_dosya_oku(yol):
    """(kod, hata) döndürür; dosya uygunsa hata None olur."""
    if dil_belirle(yol) is None:
        return None, "Desteklenmeyen uzantı"
    try:
        with open(yol, encoding="utf-8-sig") as dosya:
            kod = dosya.read()
    except UnicodeDecodeError:
        return None, "Dosya UTF-8 olarak okunamadı"
    except OSError:
        return None, "Dosya okunamadı"
    if not kod.strip():
        return None, "Dosya boş"
    if len(kod) > KARAKTER_SINIRI:
        return None, f"{KARAKTER_SINIRI} karakter sınırını aşıyor ({len(kod)} karakter)"
    return kod, None


def dosyalari_tara(klasor):
    bulunanlar = []
    for kok, alt_klasorler, dosyalar in os.walk(klasor):
        # os.walk bu listeyi kullandığı için çıkarılan klasörlere hiç girilmez
        alt_klasorler[:] = sorted(a for a in alt_klasorler if a not in HARIC_KLASORLER)
        for ad in sorted(dosyalar):
            bulunanlar.append(os.path.join(kok, ad))
    return bulunanlar


def belge_adi_uret(goreli_yol, kullanilanlar):
    """src/Hesap.java -> src_Hesap_java.md; ad daha önce kullanıldıysa numara ekler."""
    temel = goreli_yol.replace("\\", "_").replace("/", "_").replace(".", "_")
    ad = temel + ".md"
    sayac = 2
    while ad.lower() in kullanilanlar:
        ad = f"{temel}_{sayac}.md"
        sayac += 1
    kullanilanlar.add(ad.lower())
    return ad


def dosya_kaydet(yol, metin):
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol, "w", encoding="utf-8") as dosya:
        dosya.write(metin.strip() + "\n")


def readme_yedekle(yol):
    if not os.path.exists(yol):
        return None
    zaman = datetime.now().strftime("%Y%m%d_%H%M%S")
    yedek = os.path.join(CIKTI_KLASORU, f"README_yedek_{zaman}.md")
    shutil.copy2(yol, yedek)
    return yedek
