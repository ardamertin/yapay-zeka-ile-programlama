import csv
import os
from datetime import datetime

from ayarlar import GECMIS_DOSYASI

SUTUNLAR = ["zaman", "dosya", "dil", "durum", "sure_sn", "aciklama"]


def islem_kaydet(dosya_adi, dil, durum, sure, aciklama=""):
    try:
        os.makedirs(os.path.dirname(GECMIS_DOSYASI), exist_ok=True)
        yeni = not os.path.exists(GECMIS_DOSYASI)
        with open(GECMIS_DOSYASI, "a", encoding="utf-8-sig", newline="") as dosya:
            yazici = csv.writer(dosya)
            if yeni:
                yazici.writerow(SUTUNLAR)
            zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            yazici.writerow([zaman, dosya_adi, dil or "-", durum, f"{sure:.2f}", aciklama])
    except OSError:
        print("[UYARI] İşlem geçmişi yazılamadı (dosya Excel'de açık olabilir).")


def gecmis_goster():
    try:
        with open(GECMIS_DOSYASI, encoding="utf-8-sig", newline="") as dosya:
            kayitlar = list(csv.DictReader(dosya))
    except FileNotFoundError:
        print("Henüz işlem kaydı yok.")
        return
    except OSError:
        print("[HATA] İşlem geçmişi okunamadı.")
        return
    print("\nSon 5 işlem:")
    for k in kayitlar[-5:]:
        print(f"{k['zaman']} | {k['dosya']} | {k['dil']} | {k['durum']} | {k['sure_sn']} sn | {k['aciklama']}")
