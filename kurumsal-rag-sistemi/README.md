# Yapay Zekâ Destekli Kurumsal RAG Bilgi Sistemi

**Kurum:** KuzeyYıldızı Havacılık & Uzay Sistemleri A.Ş.
**Belge:** Hangar Güvenliği, İHA Uçuş Operasyonları ve Teknik Bakım Yönetmeliği (`kurum_belgesi.txt`, 24 madde)

Bu proje, kurum içi bir yönetmelik belgesinden **yalnızca ilgili parçaları bulup** Google Gemini modeline
bağlam olarak veren bir **RAG (Retrieval-Augmented Generation)** sistemidir. Model, belgede olmayan bilgiler için
kendi genel bilgisini kullanamaz; bu durumda `"Bu bilgi kurum belgesinde bulunmamaktadır."` cevabını verir.

| Bileşen | Değer |
|---|---|
| LLM modeli | **`gemini-3.5-flash`** (ödevde önerilen `gemini-2.5-flash` erişilemez durumda, aşağıdaki nota bakın) |
| Temperature | `0.0` (deterministik, halüsinasyona kapalı) |
| Thinking budget | `0` (`types.ThinkingConfig(thinking_budget=0)` — düşünme adımı kapalı, daha hızlı yanıt) |
| SDK | **`google-genai` 3.6.1** (`from google import genai`, `types.GenerateContentConfig`) |
| Python | 3.10+ (3.12.10 ile test edildi) |
| Erişim (retrieval) | Saf Python, TF-IDF + kosinüs benzerliği (harici kütüphane yok) |

> **Model notu:** Ödevde `gemini-2.5-flash` kullanılması istenmektedir. Ancak Google bu modeli (ve `gemini-2.5-flash-lite`'ı)
> yeni kullanıcılara kapatmıştır; API şu hatayı döndürür: `404 NOT_FOUND — This model models/gemini-2.5-flash is no longer
> available to new users`. Bu nedenle sistem aynı Flash ailesinin güncel sürümü olan **`gemini-3.5-flash`** ile çalıştırılmış ve
> test edilmiştir. Erişiminiz varsa `rag_sistemi.py` içindeki `MODEL_ADI` sabitini `"gemini-2.5-flash"` yapmanız yeterlidir.

## Mimari

```
kurum_belgesi.txt
      │  belgeyi_parcala()           → 25 parça (başlık + 24 madde; boş satırla ayrılmış paragraflar)
      ▼
 [Parça listesi] ──────────────┐
                               │
 Kullanıcı sorusu              │
      │  kelimelere_ayir()     │  Türkçe küçük harf (I→ı, İ→i), noktalama/kesme eki temizliği,
      │                        │  stop-word temizliği, ek kırpma + 5 harf kök (F5)
      ▼                        ▼
 benzerlik_hesapla(soru, parca, tum_parcalar)   → TF-IDF ağırlıklı kosinüs benzerliği (ortak kök yoksa 0.0)
      │
 ilgili_parcalari_getir(soru, parcalar, en_fazla=3) → puanı > 0 olanlar, büyükten küçüğe, en fazla 3 adet
      │                                               format: (parca_no, parca_metni, puan)
      ▼
 geminiye_sor(soru, ilgili_parcalar)  → Sistem talimatı + SADECE soru ve seçilen parçalar Gemini'ye gider
      │
 sorguyu_kaydet(soru, cevap, kullanilan_parcalar) → rag_log.txt (tarih/saat, soru, parça no + puan, cevap)
      │
 rag_sistemi_calistir()  → başlık, parça sayısı, soru, parçalar & puanlar, cevap; "q" ile çıkış; --test modu
```

### Zorunlu fonksiyonlar (`rag_sistemi.py`)

| # | Fonksiyon | Görevi |
|---|---|---|
| 1 | `belgeyi_parcala(metin)` | Belgeyi paragraf/madde bazında anlamlı parçalara böler; 500 karakteri aşan paragrafları cümle sınırından ayırır. |
| 2 | `kelimelere_ayir(metin)` | Türkçe uyumlu küçük harf, noktalama temizliği, stop-word temizliği ve ek/kök sadeleştirmesi yapar. |
| 3 | `benzerlik_hesapla(soru, parca, tum_parcalar=None)` | TF-IDF ağırlıklı kosinüs benzerliği (0.0–1.0); ortak kelime yoksa `0.0`. |
| 4 | `ilgili_parcalari_getir(soru, parcalar, en_fazla=3)` | Puanı 0'dan büyük en ilgili ≤3 parçayı `(parca_no, parca_metni, puan)` olarak döndürür. |
| 5 | `geminiye_sor(soru, ilgili_parcalar)` | Genel bilgiyi yasaklayan sistem talimatıyla Gemini'ye yalnızca soru + bağlamı gönderir. |
| 6 | `sorguyu_kaydet(soru, cevap, kullanilan_parcalar)` | Sorguyu tarih/saatle `rag_log.txt` dosyasına ekler. |
| 7 | `rag_sistemi_calistir()` | Ana döngü; `q` girilene kadar soru alır, `--test` ile otomatik test çalıştırır. |

### Halüsinasyon önleme önlemleri
- `temperature=0.0`, `thinking_budget=0`
- Sistem talimatı: yalnızca BAĞLAM kullanılır; cevap yoksa birebir `"Bu bilgi kurum belgesinde bulunmamaktadır."` yazılır.
- Gemini'ye belgenin tamamı değil, yalnızca puanı 0'dan büyük en fazla 3 parça gönderilir.
- Hiç ilgili parça yoksa bağlam açıkça "boş" olarak işaretlenir.

### Hata yönetimi
Belge okuma (`FileNotFoundError`, `UnicodeDecodeError`, `OSError`), `.env` okuma, log/rapor yazma ve tüm Gemini API
çağrıları (`ClientError`, ağ, kota, geçersiz anahtar vb.) `try/except` bloklarıyla yakalanır; program çökmez,
anlaşılır bir `[HATA]` mesajı verir.

## Kurulum

```powershell
git clone <depo-adresi>
cd KurumsalRAGProjesi
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### API anahtarı
API anahtarı **koda gömülmez**. İki yoldan biriyle verin:

1. Ortam değişkeni (PowerShell):
   ```powershell
   $env:GEMINI_API_KEY = "buraya-anahtariniz"
   ```
2. `.env` dosyası: `.env.example` dosyasını `.env` adıyla kopyalayıp anahtarı yazın (`.env` git'e eklenmez).

Anahtar <https://aistudio.google.com/apikey> adresinden ücretsiz alınabilir.

## Çalıştırma

Etkileşimli mod (çıkmak için `q`):
```powershell
python rag_sistemi.py
```

Otomatik test modu (5 belge içi + 3 belge dışı = 8 soru; sonuçlar ekrana basılır, `rag_log.txt`'ye eklenir ve
`TEST_RAPORU.md` yeniden üretilir):
```powershell
python rag_sistemi.py --test
```

### Örnek çıktı
```
Kullanıcı sorusu: Rüzgar hızı kaç km/sa olduğunda İHA uçuşları durdurulur?
Bulunan en ilgili parçalar:
  - Parça 10 | benzerlik puanı: 0.6811 | Madde 9 - Rüzgar ve Fırtına Limiti: ...
  - Parça  7 | benzerlik puanı: 0.1309 | Madde 6 - İHA Uçuş İzni Başvurusu: ...
  - Parça  8 | benzerlik puanı: 0.1111 | Madde 7 - İHA Uçuş İzninin Geçerliliği: ...
Gemini cevabı: ...
```

## Dosyalar

| Dosya | Açıklama |
|---|---|
| `rag_sistemi.py` | RAG sisteminin tamamı (7 zorunlu fonksiyon + test modu) |
| `kurum_belgesi.txt` | Özgün kurum belgesi (24 madde) |
| `rag_log.txt` | Sorgu kayıtları (teslim dosyası) |
| `TEST_RAPORU.md` | 8 test sorusunun parça numaraları, puanları ve yanıtları |
| `requirements.txt` | Bağımlılıklar |
| `.env.example` | API anahtarı şablonu |

> Not: Parça numaraları 1'den başlar. Parça 1 belge başlığıdır; bu yüzden **Madde N = Parça N+1**'dir.
