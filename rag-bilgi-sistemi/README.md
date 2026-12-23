# Yapay Zekâ Destekli Kurumsal RAG Bilgi Sistemi

Kurum belgesi üzerinde çalışan soru-cevap sistemi. Kullanıcının sorusu doğrudan
modele gönderilmez; önce belge parçalara ayrılır, soruyla en ilgili en fazla 3 parça
seçilir (Retrieval) ve yalnızca bu parçalar bağlam olarak Gemini modeline iletilir (Generation).

## Dosyalar

| Dosya | Açıklama |
|---|---|
| `rag_sistemi.py` | Ana program |
| `kurum_belgesi.txt` | Kurgusal kurum belgesi (10 kural/bilgi) |
| `rag_log.txt` | Çalışma sırasında otomatik oluşur (soru, cevap, tarih/saat) |
| `test_raporu.txt` | `--test` ile otomatik oluşur |

## Kullanılan teknolojiler

- Python 3 (standart kütüphane: `json`, `math`, `re`, `os`, `sys`, `socket`, `urllib`, `datetime`).
  Ek kütüphane kurulumu **gerekmez**. Python sürümü: `python3 --version` çıktısına bakın.
- Gemini modeli: varsayılan `gemini-3.8-flash`; Raspberry Pi üzerindeki testlerde yanıt süresi
  uzun olduğu için `GEMINI_MODEL="gemini-3.1-flash-lite"` ile çalıştırılmıştır
  (REST `generateContent` uç noktası, `temperature = 0`).
- Çalıştırma ortamı: Raspberry Pi 2 Model B, DietPi (Debian 13), Python 3.13.
- Gemini API'ye `urllib` ile doğrudan REST isteği atılır (resmî SDK kullanılmaz).

## Çalıştırma

1. Google AI Studio'dan (aistudio.google.com/apikey) ücretsiz bir API anahtarı alın.
2. Anahtarı **ortam değişkeni** olarak tanımlayın (kod içine yazılmaz):

   ```bash
   export GEMINI_API_KEY="kendi_anahtarınız"
   ```

3. Programı çalıştırın:

   ```bash
   python3 rag_sistemi.py          # etkileşimli mod, çıkmak için q
   python3 rag_sistemi.py --test   # 9 hazır test sorusunu çalıştırır, test_raporu.txt üretir
   ```

İsteğe bağlı: başka bir model denemek için `export GEMINI_MODEL="model-adi"`.

## Nasıl çalışır?

1. `belgeyi_parcala()` belgeyi satır/cümle bazında parçalara ayırır.
2. `kelimelere_ayir()` metni (Türkçe kurallarıyla) küçük harfe çevirir, noktalamayı temizler, böler.
3. `benzerlik_hesapla()` soru ile parça arasında 0-1 arası puan üretir. Ortak kelimeler,
   az parçada geçen kelimelere daha çok ağırlık veren IDF ile tartılır. Türkçe ekler için
   kelimelerin ilk 4 harfi (gövde) karşılaştırılır; "ne", "kaç", "mı" gibi sık kelimeler atılır.
4. `ilgili_parcalari_getir()` tüm parçaları puanlar, sıralar, en iyi 3 parçayı seçer.
   Puanı 0 olan veya 0.30'dan düşük parçalar bağlama eklenmez. Hiç parça kalmazsa model
   çağrılmaz ve "Bu bilgi kurum belgesinde bulunmamaktadır." cevabı verilir.
5. `geminiye_sor()` yalnızca sistem kurallarını, soruyu ve seçilen parçaları modele gönderir.
   Sistem mesajı modelin kendi bilgisini kullanmasını yasaklar.
6. `sorguyu_kaydet()` her soruyu `rag_log.txt` dosyasına yazar.
7. `rag_sistemi_calistir()` tüm süreci yönetir; API ve beklenmeyen hatalar `try/except` ile yakalanır.

## Bilinen sınırlar

Arama kelime eşleşmesine dayanır (anlamsal arama değildir). Örneğin "Şirketin kaç çalışanı vardır?"
sorusunda "şirket" ve "çalışma" kelimeleri belgede geçtiği için bazı parçalar seçilebilir; bu durumda
belge dışı bilgiyi engelleyen ikinci katman Gemini'ye verilen sistem mesajıdır.
