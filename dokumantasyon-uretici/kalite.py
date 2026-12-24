import re
from datetime import datetime

from ayarlar import BASLIKLAR, KALITE_RAPORU
from dosya_islemleri import dosya_kaydet

KOD_BLOGU = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def tablo_var_mi(metin):
    """Başlık satırı, --- ayracı ve en az bir veri satırı arar."""
    satirlar = [s.strip() for s in metin.splitlines()]
    for baslik, ayrac, veri in zip(satirlar, satirlar[1:], satirlar[2:]):
        if not (baslik.startswith("|") and veri.startswith("|")):
            continue
        ayrac_dogru = re.fullmatch(r"\|(\s*:?-+:?\s*\|)+", ayrac)
        if ayrac_dogru and baslik.count("|") == ayrac.count("|"):
            return True
    return False


def kalite_kontrol_et(metin):
    if not metin.strip():
        return {"puan": 0, "eksik_basliklar": list(BASLIKLAR), "eksikler": ["Belge boş"]}

    puan = 0
    eksik_basliklar = []
    eksikler = []
    # kod bloğunun içindeki # ve | işaretleri başlık veya tablo sayılmasın
    kodsuz = KOD_BLOGU.sub("", metin)
    basliklar = re.findall(r"^#{1,3}\s+(?:\d+[.)]\s*)?(.+?)\s*$", kodsuz, re.MULTILINE)

    for baslik in BASLIKLAR:
        if baslik in basliklar:
            puan += 10
        else:
            eksik_basliklar.append(baslik)
            eksikler.append(f"Eksik başlık: {baslik}")

    if tablo_var_mi(kodsuz):
        puan += 10
    else:
        eksikler.append("Geçerli Markdown tablosu yok")

    if any(blok.strip() for blok in KOD_BLOGU.findall(metin)):
        puan += 10
    else:
        eksikler.append("Kullanım örneği (dolu kod bloğu) yok")

    return {"puan": puan, "eksik_basliklar": eksik_basliklar, "eksikler": eksikler}


def kalite_raporu_yaz(belge, ilk, son, yeniden_uretim):
    def listele(ogeler):
        return ", ".join(ogeler) or "yok"

    dosya_kaydet(KALITE_RAPORU, "\n".join([
        f"Tarih: {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Belge: {belge}",
        f"İlk puan: {ilk['puan']}/100",
        f"Son puan: {son['puan']}/100",
        f"İlk belgede eksik başlıklar: {listele(ilk['eksik_basliklar'])}",
        f"Son belgede eksik başlıklar: {listele(son['eksik_basliklar'])}",
        f"Son belgedeki tüm eksikler: {listele(son['eksikler'])}",
        f"Yeniden üretim: {yeniden_uretim}",
        "Not: Puan yalnızca biçimi ölçer, açıklamaların doğruluğunu garanti etmez.",
    ]))
