# src/hesaplama.py (Python)

### Açıklama

#### Amac
Bu kod, matematiksel hesaplamaları yapmak için kullanılan fonksiyonları içerir. Özellikle, notların ortalamasını, standart sapmasını ve not puanını harf notuna dönüştürmek için kullanılan fonksiyonlar içerir.

#### Sınıflar/Fonksiyonlar/Metotlar
1. **ortalama(notlar):**
   - **Parametreler:** `notlar` (bir liste)
   - **Dönüş Değeri:** Bir sayı (ortalama)
   - **Açıklama:** Verilen not listesinin ortalamasını hesaplar. Eğer not listesi boşsa, ValueError hatası verir.

2. **standart_sapma(notlar):**
   - **Parametreler:** `notlar` (bir liste)
   - **Dönüş Değeri:** Bir sayı (standart sapma)
   - **Açıklama:** Verilen not listesinin standart sapmasını hesaplar. Eğer not listesi boşsa, ValueError hatası verir.

3. **harf_notu(puan):**
   - **Parametreler:** `puan` (bir sayı)
   - **Dönüş Değeri:** Bir karakter (harf notu)
   - **Açıklama:** Verilen puanı harf notuna dönüştürür. Puan 0-100 arasında değilse, None döndürür. 85 ve üstü A, 70 ve üstü B, 50 ve üstü C, altı F olur.

Dosyada `main()` fonksiyonu yoktur. `if __name__ == "__main__":` bloğu örnek bir not listesinin sonuçlarını yazdırır.

#### Bağımlılıklar
- `math` modülü: Standart sapma hesaplaması için kullanılır.

#### Hata Durumları
- `ValueError`: Yalnızca not listesi boşsa fırlatılır. Puan 0-100 dışındaysa hata fırlatılmaz, `None` döner.

#### Sınırlamalar
- Not listesi boş olamaz.
- `ortalama` ve `standart_sapma` notların 0-100 aralığında olup olmadığını denetlemez.
