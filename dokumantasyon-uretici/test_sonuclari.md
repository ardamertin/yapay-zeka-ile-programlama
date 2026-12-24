# Test Sonuçları

Son çalıştırma: 24.12.2026, Windows 11, Python 3.12.10, openai 3.76.1. Saatler yereldir.
İlk çalıştırma 23.12.2026'da Linux'ta yapıldı; CSV'deki 23.12 satırları ona aittir ve UTC'dir.

`OPENAI_API_KEY` tanımlı ama **süresi dolmuş**: OpenAI her isteğe 401 `expired_secret_key` döndürdü.
Model listesi de alınamadığı için `gpt-5.6-luna` erişimi doğrulanamadı ve başka model denenemedi.
Model yanıtı gerektiren testler bu yüzden geçmedi. Ağ hatası testi kapalı bir yerel adresle yapıldı.

| Test | Girdi / koşul | Gerçek sonuç | Durum |
|---|---|---|---|
| T1 | Geçerli Java dosyası | Dosya okundu, API isteği 401 ile reddedildi; README oluşmadı | BAŞARISIZ |
| T2 | Python + C++ + Java klasörü | Üç dosya okundu ve dilleri doğru belirlendi; istekler 401 ile reddedildi, analiz ve belge oluşmadı | BAŞARISIZ |
| T3 | `hatali/` (boş .py ve .txt) | İkisi de atlandı, nedenleri yazıldı, program menüye döndü | BAŞARILI |
| T4 | `olmayan.java` | "Dosya bulunamadı" mesajı verildi, menüye dönüldü | BAŞARILI |
| T5 | `eksik_readme.md` | Puan 40/100, 4 eksik başlık ile tablo ve kod bloğu eksikleri bildirildi; modelle düzeltme denendi, 401 ile reddedildi, yeniden puanlama yapılamadı | KISMEN |
| T6 | Ağ yok / süresi dolmuş anahtar | Hatalar kaydedildi, mevcut README'nin MD5 özeti değişmedi | BAŞARILI |
| T7 | `a/hesap.py` ve `b/hesap.py` | Ad üretimi çakışmadı: `a_hesap_py.md`, `b_hesap_py.md`; analiz 401 ile reddedildiği için belgeler yazılamadı | KISMEN |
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
2026-12-24 13:39:49,src/BankaHesabi.java,Java,BAŞARISIZ,7.85,Ağ hatası: API'ye bağlanılamadı
2026-12-24 13:39:30,proje/src/BankaHesabi.java,Java,BAŞARISIZ,0.12,Kimlik doğrulama hatası: API anahtarı geçersiz veya yetkisiz
```

README'nin MD5 özeti hatalardan önce ve sonra aynıydı: `6cbe9ccb7ffae0a0c262b682d9ad79f2`

**Notlar**

- T5 ve T6'da `output/README.md` yerine `eksik_readme.md` kopyası kullanıldı. Üretilmiş belge sanılmasın diye
  testten sonra silindi. `output/kalite_raporu.txt` bu örnek belgenin T5 raporudur.
- Ekran görüntüleri gerçek Windows konsol penceresindendir; menü girdilerini bir test betiği verdi.

## T8 için kaynaktaki doğru değerler

Karşılaştırma README üretilince yapılacak. Kaynak kodda olması gerekenler:

| Kod öğesi | Parametre | Dönüş | Koddaki davranış | README'de |
|---|---|---|---|---|
| `BankaHesabi.paraYatir` | `double miktar` | `void` | Miktar 0 veya negatifse `IllegalArgumentException` | bakılmadı |
| `BankaHesabi.paraCek` | `double miktar` | `boolean` | Miktar geçersizse veya bakiyeyi aşıyorsa `false`, bakiye değişmez | bakılmadı |
| `harf_notu` | `puan` | harf veya `None` | 0-100 dışında `None`; 85, 70 ve 50 sınırları | bakılmadı |
| `Dikdortgen.cevre` | yok | `double` | `2 * (en + boy)` | bakılmadı |
