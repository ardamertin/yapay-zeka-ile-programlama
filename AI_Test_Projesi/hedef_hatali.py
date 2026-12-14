"""Sipariş tutarı hesaplama modülü (BİLEREK HATALI sürüm - başarısız senaryo denemesi için).

Beklenen kurallar (şartname):
- fiyat negatif olamaz, adet 1 veya daha büyük olmalı, indirim oranı 0-100 arasında olmalı;
  aksi halde ValueError fırlatılır.
- İndirim, fiyat * adet toplamına yüzde olarak uygulanır.
- İndirimli toplam 1000 TL ve üzeriyse kargo ücretsizdir; altındaysa 50 TL kargo eklenir.
- Sonuç 2 ondalık basamağa yuvarlanır.
"""

KARGO_ESIGI = 1000
KARGO_UCRETI = 50


def siparis_tutari(fiyat, adet, indirim_orani):
    if fiyat < 0:
        raise ValueError("Fiyat negatif olamaz.")
    if adet <= 0:
        raise ValueError("Adet 0'dan büyük olmalıdır.")
    if indirim_orani < 0 or indirim_orani > 100:
        raise ValueError("İndirim oranı 0 ile 100 arasında olmalıdır.")

    ara_toplam = fiyat * adet
    # HATA 1: indirim toplam yerine yalnızca birim fiyata uygulanıyor
    indirimli = ara_toplam - fiyat * indirim_orani / 100

    # HATA 2: eşik dahil edilmiyor (>= yerine >), tam 1000 TL'de kargo ekleniyor
    if indirimli > KARGO_ESIGI:
        toplam = indirimli
    else:
        toplam = indirimli + KARGO_UCRETI

    return round(toplam, 2)
