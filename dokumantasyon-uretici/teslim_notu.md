# Teslim Notu

Arda Mert İnce - 363425012

## Kurulum (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Kullanılan model

Testler ve belgeler **OpenAI modeliyle değil, bilgisayarda ücretsiz çalışan yerel Ollama modeliyle**
(`qwen2.5-coder:3b`) üretildi. Program `openai` kütüphanesini kullanır; adres ortam değişkeniyle Ollama'ya yönlendirilir.
Kodda yalnızca zaman aşımı `OPENAI_TIMEOUT` ile ayarlanabilir yapıldı.

Modeli bir kez hazırlamak için:

```powershell
winget install --id Ollama.Ollama -e
ollama pull qwen2.5-coder:3b
ollama create dokuman-uretici -f Modelfile
```

## Çalıştırma ve gösterim

Aşağıdaki değerler yalnızca açık olan PowerShell penceresinde geçerlidir:

```powershell
$env:OPENAI_BASE_URL = "http://localhost:11434/v1/"
$env:OPENAI_API_KEY = "ollama"
$env:OPENAI_MODEL = "dokuman-uretici"
$env:OPENAI_TIMEOUT = "900"
.venv\Scripts\python main.py
```

1. Ollama'nın açık olduğunu `ollama list` ile kontrol edin.
2. Menüden 1'i seçip `test_kaynaklari/proje/src/BankaHesabi.java` yazın (bu bilgisayarda yaklaşık 4 dakika).
3. `output/README.md` dosyasını açıp gösterin.
4. Menüden 3 ile kalite kontrolünü, 4 ile işlem geçmişini gösterin.

Klasör analizi için 2'yi seçip `test_kaynaklari/proje` yazın (yaklaşık 12 dakika). Gösterim `output/README.md`
dosyasını yeniler; eskisi zaman damgalı yedeklenir.

OpenAI ile çalıştırmak için `OPENAI_BASE_URL` tanımlanmaz, geçerli bir `OPENAI_API_KEY` ve model adı verilir.
Program `.env` dosyası okumaz; `.env.example` yalnızca değişken adlarını gösterir.

## Dosyalar

- `main.py`: menü ve ana akış
- `ayarlar.py`: yollar, model, sınırlar ve zorunlu başlıklar
- `dosya_islemleri.py`: okuma, tarama, kaydetme ve yedekleme
- `yapay_zeka.py`: API çağrıları ve hata yönetimi
- `kalite.py`: puanlama ve kalite raporu
- `gecmis.py`: CSV işlem geçmişi
- `Modelfile`: yerel Ollama modelinin ayarları

## Notlar

- `BankaHesabi.java` ders dosyası elimde olmadığı için yeniden yazıldı.
- 20.000 karakteri aşan dosya kırpılmaz, bildirilip atlanır; yarım koddan yanlış analiz çıkmasın diye.
- Var olan README üzerine yazılmadan önce zaman damgalı yedeği alınır.
- `output/docs` içindeki eski belgeler silinmez, yalnızca aynı adlı olanlar yenilenir.
- `output/` belgelerindeki model hataları elle düzeltildi; ayrıntılar `test_sonuclari.md` dosyasında.

## Tamamlanmayanlar ve kısıtlar

- OpenAI modelleriyle başarılı çalıştırma yapılmadı (hesapta kredi yok).
- 3B'lik yerel model hata yapabiliyor ve başlıkları her zaman doğru yazmıyor (ham puanlar 60-90 arası).
- İsteğe bağlı ek özellikler (Mermaid, dil seçimi) yapılmadı.
