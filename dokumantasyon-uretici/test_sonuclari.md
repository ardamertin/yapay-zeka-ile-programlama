# Test Sonuçları

Çalıştırma: 23.12.2026, Linux, Python 3.13, openai 3.76.1. Saatler UTC'dir.

Bu testler geçerli bir API anahtarı olmadan çalıştırıldı. Model yanıtı gerektiren testler **yapılmadı** ve
aşağıda böyle işaretlendi. Hata testlerinde bilerek geçersiz bir anahtar veya kapalı bir adres kullanıldı.

| Test | Girdi / koşul | Gerçek sonuç | Durum |
|---|---|---|---|
| T1 | Geçerli Java dosyası | Geçerli anahtar gerekiyor | YAPILMADI |
| T2 | Python + C++ + Java klasörü | Üç dosya okundu ve dilleri doğru belirlendi; analiz ve belgeler için geçerli anahtar gerekiyor | YAPILMADI |
| T3 | `hatali/` (boş .py ve .txt) | İkisi de atlandı, nedenleri yazıldı, program menüye döndü | BAŞARILI |
| T4 | `olmayan.java` | "Dosya bulunamadı" mesajı verildi, menüye dönüldü | BAŞARILI |
| T5 | `eksik_readme.md` | Puan 40/100, 4 eksik başlık ile tablo ve kod bloğu eksikleri bildirildi; modelle düzeltme ve yeniden puanlama denenemedi | KISMEN |
| T6 | Ağ yok / geçersiz anahtar | Hatalar kaydedildi, mevcut README'nin MD5 özeti değişmedi | BAŞARILI |
| T7 | `a/hesap.py` ve `b/hesap.py` | Ad üretimi çakışmadı: `a_hesap_py.md`, `b_hesap_py.md`; belgelerin yazılması denenemedi | KISMEN |
| T8 | Üç kod öğesini README ile karşılaştırma | README üretilemediği için karşılaştırılamadı | YAPILMADI |

## Kanıtlar

**T3**

```text
[ATLANDI] bos.py | Dosya boş
[ATLANDI] notlar.txt | Desteklenmeyen uzantı
Sonuç: 0 başarılı, 2 atlanan, 0 başarısız
```

**T4**

```text
[HATA] olmayan.java | Dosya bulunamadı
```

**T5** (ekran görüntüsü: `ekran_goruntuleri/kalite_kontrol.png`)

```text
Kalite: 40/100
  - Eksik başlık: Dosya Yapısı
  - Eksik başlık: Sınıf ve Metotlar
  - Eksik başlık: Hata ve Sınır Durumları
  - Eksik başlık: Geliştirme Önerileri
  - Geçerli Markdown tablosu yok
  - Kullanım örneği (dolu kod bloğu) yok
```

**T6** (`logs/islem_gecmisi.csv` satırları; ekran görüntüsü: `ekran_goruntuleri/klasor_analizi_hata_yonetimi.png`)

```text
2026-12-23 12:08:39,src/BankaHesabi.java,Java,BAŞARISIZ,1.31,Ağ hatası: API'ye bağlanılamadı
2026-12-23 12:08:43,BankaHesabi.java,Java,BAŞARISIZ,0.54,Kimlik doğrulama hatası: API anahtarı geçersiz veya yetkisiz
```

README'nin MD5 özeti iki hatadan önce ve sonra aynıydı: `6a16beda1a977f9e3e2f831c2cff5e8c`

## T8 için kaynaktaki doğru değerler

Karşılaştırma README üretilince yapılacak. Kaynak kodda olması gerekenler:

| Kod öğesi | Parametre | Dönüş | Koddaki davranış | README'de |
|---|---|---|---|---|
| `BankaHesabi.paraYatir` | `double miktar` | `void` | Miktar 0 veya negatifse `IllegalArgumentException` | bakılmadı |
| `BankaHesabi.paraCek` | `double miktar` | `boolean` | Miktar geçersizse veya bakiyeyi aşıyorsa `false`, bakiye değişmez | bakılmadı |
| `harf_notu` | `puan` | harf veya `None` | 0-100 dışında `None`; 85, 70 ve 50 sınırları | bakılmadı |
| `Dikdortgen.cevre` | yok | `double` | `2 * (en + boy)` | bakılmadı |
