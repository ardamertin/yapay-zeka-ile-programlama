# Test Sonuçları

Çalıştırma: 24.12.2026, Windows 11, Python 3.12.10, openai 3.76.1 (Python kütüphanesi).

**OpenAI modeli yerine yerel Ollama modeli kullanıldı:** Ollama 0.40.25, `qwen2.5-coder:3b` (`Modelfile` ile
bağlamı 8192 yapılan `dokuman-uretici` adıyla). OpenAI hesabında kredi olmadığı için OpenAI modelleriyle
başarılı bir çalıştırma yoktur. Program aynı `openai` kütüphanesiyle Ollama'nın uyumlu yerel adresine bağlandı.

| Test | Girdi / koşul | Gerçek sonuç | Durum |
|---|---|---|---|
| T1 | `BankaHesabi.java` | README oluştu, metot adları doğru; kalite 90/100 | BAŞARILI |
| T2 | `proje/` (Java + C++ + Python) | Üç analiz, birleşik README ve üç ek belge oluştu; kalite 90/100 | BAŞARILI |
| T3 | `hatali/` (boş .py ve .txt) | İkisi de atlandı, nedenleri yazıldı | BAŞARILI |
| T4 | `olmayan.java` | "Dosya bulunamadı" mesajı verildi, menüye dönüldü | BAŞARILI |
| T5 | `eksik_readme.md` | Puan 40/100, eksikler bildirildi; model düzeltti, yeniden denetimde 90/100 | BAŞARILI |
| T6 | Kapalı yerel adres (ağ yok) | Hatalar kaydedildi, README'nin MD5 özeti değişmedi | BAŞARILI |
| T7 | `a/hesap.py` ve `b/hesap.py` | `a_hesap_py.md` ve `b_hesap_py.md` ayrı oluştu; birleşik README yalnızca 60/100 aldı | BAŞARILI |
| T8 | Kod öğelerini README ile karşılaştırma | Ham README'de hatalar bulundu; elle düzeltildikten sonra kodla tutarlı | BAŞARILI (elle düzeltmeyle) |

Durum sütunu föydeki "beklenen davranış" ölçütüne göredir; model çıktısının hatasız olduğu anlamına gelmez.

## Kanıtlar

**T1**

```text
[OK] BankaHesabi.java | Java | 35 satır
Sonuç: 1 başarılı, 0 atlanan, 0 başarısız
Kalite: 90/100
  - Eksik başlık: Hata ve Sınır Durumları
Yeniden üretim sonrası kalite: 90/100
[OK] README.md oluşturuldu. Kalite: 90/100
```

**T2 ve T3** (ekran görüntüsü: `ekran_goruntuleri/klasor_analizi_hata_yonetimi.png`)

```text
[ATLANDI] bos.py | Dosya boş
[ATLANDI] notlar.txt | Desteklenmeyen uzantı
Sonuç: 0 başarılı, 2 atlanan, 0 başarısız
...
Sonuç: 3 başarılı, 0 atlanan, 0 başarısız
```

**T4**

```text
[HATA] olmayan.java | Dosya bulunamadı
```

**T5** (ekran görüntüsü: `ekran_goruntuleri/kalite_kontrol.png`)

```text
2026-12-24 14:08:55,README.md,Markdown,DENETLENDİ,42.20,"İlk 40, son 90"
```

**T6**

```text
2026-12-24 14:25:19,src/BankaHesabi.java,Java,BAŞARISIZ,7.53,Ağ hatası: API'ye bağlanılamadı
```

README'nin MD5 özeti önce ve sonra: `1a176a194de5df2da711f11da8b749fc`

**T7**

```text
2026-12-24 14:26:04,a/hesap.py,Python,BAŞARILI,28.96,
2026-12-24 14:26:37,b/hesap.py,Python,BAŞARILI,32.69,
```

## T8: Elle doğrulama

T2'de üretilen README kaynak kodla karşılaştırıldı:

| Kod öğesi | Koddaki davranış | Modelin yazdığı | Sonuç |
|---|---|---|---|
| `BankaHesabi.paraYatir(double)` | `void`; 0 veya negatifte `IllegalArgumentException` | Ad, parametre ve davranış doğru; "hesaptan yatırır" ifadesi yanlış | İfade düzeltildi |
| `BankaHesabi.paraCek(double)` | `boolean`; geçersiz miktar veya yetersiz bakiyede `false` | Doğru | Tutarlı |
| `Dikdortgen.cevre()` | `double`; `2 * (en + boy)` | Doğru | Tutarlı |
| `harf_notu(puan)` | Sınırlar 85, 70, 50; 0-100 dışında `None` | Sınırlar 90, 80, 70 yazılmış, C notu aralığı yanlış | Düzeltildi |

Teslim edilen `output/` belgelerinde elle yapılan düzeltmeler:

- README: Kaynağı yanlış kopyalayan uzun kod blokları kısa ve doğru kullanım örnekleriyle değiştirildi. Python'da
  olmayan `main()` ve C++'ta olmayan `static void main()` silindi. Eksik "Hata ve Sınır Durumları" bölümü yazıldı,
  başlıklar numaralandı, tablo ve öneriler düzenlendi. README'nin büyük bölümü bu nedenle elle yazılmıştır.
- `src_hesaplama_py.md`: Uydurma `main()` ve geçersiz puanda `ValueError` bilgisi düzeltildi.
- `src_BankaHesabi_java.md`, `src_geometri_cpp.md`, `b_hesap_py.md`: Yanlış sınırlama ve davranış cümleleri düzeltildi.

Python davranışları çalıştırılarak, Java ve C++ davranışları kaynak okunarak doğrulandı (bilgisayarda derleyici yok).

## Notlar

- `output/kalite_raporu.txt` elle düzeltilmiş son README'nin denetimidir (100/100). Modelin kendi puanları tablodadır.
- `output/README.md` T2'nin belgesidir; T1, T5 ve T7'nin README'leri sonraki çalıştırmalarda yenilenmiştir.
- CSV'deki 23.12 satırları Linux'taki ilk denemeye, 24.12 saat 13.39 civarındaki 401 hataları süresi dolmuş OpenAI anahtarına aittir.
- Ekran görüntüleri gerçek Windows konsol penceresindendir; menü girdilerini bir test betiği verdi.
