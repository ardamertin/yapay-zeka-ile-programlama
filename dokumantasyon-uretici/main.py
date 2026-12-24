import os
import time

from ayarlar import BELGE_KLASORU, MODEL, README_YOLU
from dosya_islemleri import (belge_adi_uret, dil_belirle, dosya_kaydet,
                             dosyalari_tara, kaynak_dosya_oku, readme_yedekle)
from gecmis import gecmis_goster, islem_kaydet
from kalite import kalite_kontrol_et, kalite_raporu_yaz
from yapay_zeka import YapayZekaHatasi, kod_analiz_et, readme_duzelt, readme_uret

son_analizler = []


def menu_goster():
    print("\n=== Kod Dokümantasyon Üretici ===")
    print("1 - Tek kaynak dosyadan dokümantasyon üret")
    print("2 - Klasördeki kaynak dosyaları analiz et")
    print("3 - Son oluşturulan belgeyi doğrula")
    print("4 - İşlem geçmişini görüntüle")
    print("0 - Çıkış")


def yol_al(mesaj):
    return input(mesaj).strip().strip('"')


def dosyalari_isle(yollar, kok, belge_yaz):
    """Dosyaları tek tek analiz eder; (analizler, kapsam_disi) döndürür."""
    analizler, kapsam_disi, belge_adlari = [], [], set()
    atlanan = basarisiz = 0

    for yol in yollar:
        ad = os.path.relpath(yol, kok).replace("\\", "/")
        dil = dil_belirle(yol)
        baslangic = time.time()

        kod, neden = kaynak_dosya_oku(yol)
        if neden:
            print(f"[ATLANDI] {ad} | {neden}")
            islem_kaydet(ad, dil, "ATLANDI", time.time() - baslangic, neden)
            kapsam_disi.append(f"{ad}: {neden}")
            atlanan += 1
            continue

        satir = len(kod.splitlines())
        print(f"Gönderiliyor: {ad} | {dil} | {satir} satır | {len(kod)} karakter")
        try:
            analiz = kod_analiz_et(ad, dil, kod)
            if belge_yaz:
                belge_adi = belge_adi_uret(ad, belge_adlari)
                dosya_kaydet(os.path.join(BELGE_KLASORU, belge_adi), f"# {ad} ({dil})\n\n{analiz}")
        except (YapayZekaHatasi, OSError) as hata:
            neden = str(hata) if isinstance(hata, YapayZekaHatasi) else "Belge yazılamadı"
            print(f"[HATA] {ad} | {neden}")
            islem_kaydet(ad, dil, "BAŞARISIZ", time.time() - baslangic, neden)
            kapsam_disi.append(f"{ad}: {neden}")
            basarisiz += 1
            continue

        analizler.append({"ad": ad, "dil": dil, "analiz": analiz})
        print(f"[OK] {ad} | {dil} | {satir} satır")
        islem_kaydet(ad, dil, "BAŞARILI", time.time() - baslangic)

    print(f"Sonuç: {len(analizler)} başarılı, {atlanan} atlanan, {basarisiz} başarısız")
    return analizler, kapsam_disi


def kapsam_disi_ekle(belge, kapsam_disi):
    if not kapsam_disi:
        return belge
    liste = "\n".join(f"- {k}" for k in kapsam_disi)
    return f"{belge}\n\n---\n\n**Kapsam dışı dosyalar (analiz edilmedi):**\n\n{liste}"


def denetle_ve_duzelt(belge, analizler):
    """Belgeyi puanlar; 100'ün altındaysa bir kez düzelttirir. (belge, ilk, son, durum) döndürür."""
    ilk = kalite_kontrol_et(belge)
    print(f"Kalite: {ilk['puan']}/100")
    if ilk["puan"] == 100:
        return belge, ilk, ilk, "gerekmedi"

    for eksik in ilk["eksikler"]:
        print(f"  - {eksik}")
    print("Eksikler modele gönderiliyor (en fazla 1 kez)...")
    try:
        yeni_belge = readme_duzelt(belge, ilk["eksikler"], analizler)
    except YapayZekaHatasi as hata:
        print(f"[HATA] Yeniden üretim yapılamadı: {hata}")
        return belge, ilk, ilk, f"başarısız ({hata})"

    son = kalite_kontrol_et(yeni_belge)
    print(f"Yeniden üretim sonrası kalite: {son['puan']}/100")
    if son["puan"] <= ilk["puan"]:
        return belge, ilk, ilk, "yapıldı, puan artmadığı için ilk belge korundu"
    return yeni_belge, ilk, son, "yapıldı"


def readme_kaydet(belge):
    yedek = readme_yedekle(README_YOLU)
    if yedek:
        print(f"Eski README yedeklendi: {os.path.basename(yedek)}")
    dosya_kaydet(README_YOLU, belge)


def readme_olustur(analizler, kapsam_disi):
    if not analizler:
        print("Başarılı analiz olmadığı için README oluşturulmadı, eski belgeye dokunulmadı.")
        return
    son_analizler[:] = analizler
    baslangic = time.time()
    try:
        belge = readme_uret(analizler)
        belge, ilk, son, durum = denetle_ve_duzelt(belge, analizler)
        readme_kaydet(kapsam_disi_ekle(belge, kapsam_disi))
        kalite_raporu_yaz("README.md", ilk, son, durum)
    except (YapayZekaHatasi, OSError) as hata:
        neden = str(hata) if isinstance(hata, YapayZekaHatasi) else "README yazılamadı"
        print(f"[HATA] README.md | {neden}")
        islem_kaydet("README.md", "Markdown", "BAŞARISIZ", time.time() - baslangic, neden)
        return
    print(f"[OK] README.md oluşturuldu. Kalite: {son['puan']}/100")
    islem_kaydet("README.md", "Markdown", "BAŞARILI", time.time() - baslangic, f"Kalite {son['puan']}/100")


def tek_dosya_modu():
    yol = yol_al("Kaynak dosya yolu: ")
    if not os.path.isfile(yol):
        neden = "Bu bir klasör, 2. seçeneği kullanın" if os.path.isdir(yol) else "Dosya bulunamadı"
        print(f"[HATA] {yol} | {neden}")
        islem_kaydet(os.path.basename(yol) or "-", dil_belirle(yol), "BAŞARISIZ", 0, neden)
        return
    analizler, kapsam_disi = dosyalari_isle([yol], os.path.dirname(yol) or ".", belge_yaz=False)
    readme_olustur(analizler, kapsam_disi)


def klasor_modu():
    yol = yol_al("Klasör yolu: ")
    if not os.path.isdir(yol):
        print(f"[HATA] {yol} | Klasör bulunamadı")
        islem_kaydet(os.path.basename(yol) or "-", None, "BAŞARISIZ", 0, "Klasör bulunamadı")
        return
    analizler, kapsam_disi = dosyalari_isle(dosyalari_tara(yol), yol, belge_yaz=True)
    readme_olustur(analizler, kapsam_disi)


def belge_dogrula():
    baslangic = time.time()
    try:
        with open(README_YOLU, encoding="utf-8") as dosya:
            belge = dosya.read()
    except FileNotFoundError:
        print("[HATA] Henüz oluşturulmuş bir README yok.")
        return
    except (OSError, UnicodeDecodeError):
        print("[HATA] README okunamadı.")
        return
    print("Denetlenen belge: output/README.md")
    try:
        yeni_belge, ilk, son, durum = denetle_ve_duzelt(belge, son_analizler)
        if yeni_belge != belge:
            readme_kaydet(yeni_belge)
        kalite_raporu_yaz("README.md", ilk, son, durum)
    except OSError:
        print("[HATA] Belge veya kalite raporu yazılamadı.")
        return
    print(f"Son puan: {son['puan']}/100 | Yeniden üretim: {durum}")
    print("Rapor: output/kalite_raporu.txt")
    islem_kaydet("README.md", "Markdown", "DENETLENDİ", time.time() - baslangic,
                 f"İlk {ilk['puan']}, son {son['puan']}")


def main():
    print(f"Kullanılan model: {MODEL}")
    secenekler = {"1": tek_dosya_modu, "2": klasor_modu, "3": belge_dogrula, "4": gecmis_goster}
    while True:
        menu_goster()
        try:
            secim = input("Seçiminiz: ").strip()
            if secim == "0":
                print("Program kapatıldı.")
                break
            if secim in secenekler:
                secenekler[secim]()
            else:
                print("Geçersiz seçim. Lütfen 0-4 arasında bir sayı girin.")
        except (EOFError, KeyboardInterrupt):
            print("\nProgram kapatıldı.")
            break


if __name__ == "__main__":
    main()
