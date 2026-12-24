# Teslim Notu

Arda Mert İnce - 363425012

## Kurulum (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

API anahtarı yalnızca `OPENAI_API_KEY` ortam değişkeninden okunur. "Hesabınız için ortam değişkenlerini
düzenleyin" penceresinde kullanıcı değişkeni olarak tanımlayın ve terminali yeniden açın.
Program `.env` dosyası okumaz; `.env.example` yalnızca değişken adlarını gösterir.

Varsayılan model `gpt-5.6-luna`. Değiştirmek için: `$env:OPENAI_MODEL = "model-adi"`

## Çalıştırma

```powershell
.venv\Scripts\python main.py
```

Örnek: 2'yi seçip `test_kaynaklari/proje` yazın, ardından 3 ile belgeyi denetleyin.

## Dosyalar

- `main.py`: menü ve ana akış
- `ayarlar.py`: yollar, model, sınırlar ve zorunlu başlıklar
- `dosya_islemleri.py`: okuma, tarama, kaydetme ve yedekleme
- `yapay_zeka.py`: API çağrıları ve hata yönetimi
- `kalite.py`: puanlama ve kalite raporu
- `gecmis.py`: CSV işlem geçmişi

## Notlar

- `BankaHesabi.java` ders dosyası elimde olmadığı için yeniden yazıldı.
- 20.000 karakteri aşan dosya kırpılmaz, bildirilip atlanır; yarım koddan yanlış analiz çıkmasın diye.
- Var olan README üzerine yazılmadan önce zaman damgalı yedeği alınır.
- `output/docs` içindeki eski belgeler silinmez, yalnızca aynı adlı olanlar yenilenir.

## Tamamlanmayanlar

- API anahtarının süresi dolmuş (401 `expired_secret_key`). T1 ve T2 denendi ama geçmedi; T8 yapılamadı;
  T5 ve T7'nin model gerektiren kısmı eksik.
- Bu yüzden `output/README.md` ve `output/docs/` yok. `output/kalite_raporu.txt` yalnızca T5'teki eksik
  örnek belgenin raporudur.
- `gpt-5.6-luna` modelinin hesapta erişilebilir olduğu doğrulanamadı.
- Anahtar yenilenince T1, T2, T5, T7 ve T8 tekrar çalıştırılmalı.
- İsteğe bağlı ek özellikler (Mermaid, dil seçimi) yapılmadı.
