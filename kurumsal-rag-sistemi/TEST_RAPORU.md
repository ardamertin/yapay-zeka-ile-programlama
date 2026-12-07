# TEST RAPORU — Kurumsal RAG Bilgi Sistemi

- **Test tarihi:** 2026-12-07 14:02:53
- **Kurum belgesi:** `kurum_belgesi.txt` (25 parça)
- **Model:** `gemini-2.5-flash` (temperature=0.0)
- **google-genai sürümü:** `3.6.1`
- **GEMINI_API_KEY durumu:** TANIMLI DEĞİL — belge içi sorularda Gemini çağrılamadı (cevap sütununda hata mesajı görünür). Erişim (retrieval) adımı ve loglama yine de çalıştırıldı. Anahtarı tanımlayıp `python rag_sistemi.py --test` komutunu tekrar çalıştırarak bu raporu yeniden üretebilirsiniz.
- **Komut:** `python rag_sistemi.py --test`

## Özet Tablo

| # | Tür | Soru | Beklenen parça | Eşleşen parçalar (puan) | Erişim | Yanıt |
|---|-----|------|----------------|-------------------------|--------|-------|
| 1 | Belge içi | Kayıp hangar giriş kartı kaç saat içinde bildirilmelidir? | P3 (Madde 2) | P3 (0.6010), P2 (0.4660), P4 (0.2441) | ✅ 1. sırada | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 2 | Belge içi | Lityum-polimer bataryalar hangi sıcaklık aralığında depolanmalıdır? | P14 (Madde 13) | P14 (0.6427), P6 (0.1574), P15 (0.1379) | ✅ 1. sırada | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 3 | Belge içi | Rüzgar hızı kaç km/sa olduğunda İHA uçuşları durdurulur? | P10 (Madde 9) | P10 (0.6811), P7 (0.1309), P8 (0.1111) | ✅ 1. sırada | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 4 | Belge içi | Gece vardiyasında bakım kayıt defteri saat kaça kadar teslim edilmelidir? | P16 (Madde 15) | P16 (0.6555), P17 (0.1880), P8 (0.1010) | ✅ 1. sırada | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 5 | Belge içi | Kara kutu verileri uçuştan sonra ne kadar sürede yedeklenmeli ve kaç yıl saklanır? | P20 (Madde 19) | P20 (0.7352), P13 (0.1498), P7 (0.1185) | ✅ 1. sırada | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 6 | Belge dışı | Şirket çalışanlarının yıllık izin hakkı kaç gündür? | — | P6 (0.1073), P16 (0.1022) | Belge dışı → modelin reddetmesi beklenir | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 7 | Belge dışı | Personel yemekhanesinde öğle yemeği saat kaçta verilir? | — | P2 (0.1685), P17 (0.1227), P22 (0.0973) | Belge dışı → modelin reddetmesi beklenir | [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı. |
| 8 | Belge dışı | Türkiye'nin başkenti neresidir? | — | — (eşleşme yok) | Belge dışı → modelin reddetmesi beklenir | Bu bilgi kurum belgesinde bulunmamaktadır. |

**Erişim başarısı (belge içi):** 5/5 sorunun doğru parçası en yüksek puanla 1. sırada bulundu.

## Ayrıntılı Sonuçlar

### Test 1 — Belge içi

**Soru:** Kayıp hangar giriş kartı kaç saat içinde bildirilmelidir?

**Eşleşen parçalar:**

- **Parça 3** — benzerlik puanı `0.6010`: Madde 2 - Kayıp Kart Bildirimi: Hangar giriş kartını kaybeden personel, kaybı fark ettiği andan itibaren en geç 2 saat içinde Güvenlik Kontrol Merkezi'ne (dahili hat 4400) bildirmek zorundadır; kayıp kart sistemde derhal iptal edilir ve yeni kart için 750 TL kart yenileme ücreti maaştan kesilir.
- **Parça 2** — benzerlik puanı `0.4660`: Madde 1 - Hangar Giriş Kartı: Hangar alanına yalnızca adına düzenlenmiş, fotoğraflı ve kırmızı şeritli KYH-H sınıfı hangar giriş kartı bulunan personel girebilir; kart her girişte turnikeye okutulmalı ve başka bir kişiye kesinlikle ödünç verilmemelidir.
- **Parça 4** — benzerlik puanı `0.2441`: Madde 3 - Ziyaretçi Refakati: Hangara gelen ziyaretçiler turuncu renkli geçici ziyaretçi kartı alır, kart yalnızca giriş günü saat 18:00'e kadar geçerlidir ve ziyaretçiler hangar içinde her an en az bir KYH-H kartlı personel refakatinde bulunmalıdır.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 2 — Belge içi

**Soru:** Lityum-polimer bataryalar hangi sıcaklık aralığında depolanmalıdır?

**Eşleşen parçalar:**

- **Parça 14** — benzerlik puanı `0.6427`: Madde 13 - Lityum-Polimer Batarya Depolama: Lityum-polimer (LiPo) bataryalar yalnızca yangına dayanıklı çelik batarya dolaplarında, 15°C ile 25°C arasındaki sıcaklıkta ve hücre başına 3,80 V depolama geriliminde saklanmalıdır; 40°C'nin üzerindeki ortamlarda batarya bırakmak kesinlikle yasaktır.
- **Parça 6** — benzerlik puanı `0.1574`: Madde 5 - Sıcak İş İzni: Hangar içinde kaynak, taşlama veya açık alevle yapılacak her türlü sıcak iş için Hangar Güvenlik Şefi'nden en az 24 saat önce yazılı Sıcak İş İzni alınmalı ve çalışma süresince 6 kg'lık kuru kimyevi tozlu yangın söndürücü 3 metre mesafede hazır bulundurulmalıdır.
- **Parça 15** — benzerlik puanı `0.1379`: Madde 14 - Batarya Şarj Kuralları: LiPo bataryalar yalnızca Şarj İstasyonu B-2'de, yanmaz şarj torbası içinde ve sürekli gözetim altında şarj edilebilir; şişmiş, ezilmiş veya 300 şarj döngüsünü doldurmuş bataryalar kırmızı etiketle işaretlenip 48 saat içinde Tehlikeli Atık Birimi'ne teslim edilir.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 3 — Belge içi

**Soru:** Rüzgar hızı kaç km/sa olduğunda İHA uçuşları durdurulur?

**Eşleşen parçalar:**

- **Parça 10** — benzerlik puanı `0.6811`: Madde 9 - Rüzgar ve Fırtına Limiti: Ortalama rüzgar hızı 35 km/sa değerini veya ani rüzgar (hamle) hızı 45 km/sa değerini aştığında tüm İHA uçuşları derhal durdurulur; Meteoroloji Genel Müdürlüğü tarafından turuncu veya kırmızı fırtına uyarısı yayımlandığında o gün hiçbir İHA uçuşu planlanamaz.
- **Parça 7** — benzerlik puanı `0.1309`: Madde 6 - İHA Uçuş İzni Başvurusu: Şirkete ait tüm insansız hava araçları (İHA) için uçuş izni talebi, planlanan uçuştan en az 72 saat önce Uçuş Operasyonları Birimi'ne UOB-7 formu ile yapılmalıdır; acil arama-kurtarma görevlerinde bu süre 4 saate indirilebilir.
- **Parça 8** — benzerlik puanı `0.1111`: Madde 7 - İHA Uçuş İzninin Geçerliliği: Onaylanan İHA uçuş izni yalnızca belirtilen tarih için 06:00 ile 20:00 saatleri arasında geçerlidir; gece uçuşları için Operasyon Direktörü'nün ayrıca ıslak imzalı onayı gereklidir.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 4 — Belge içi

**Soru:** Gece vardiyasında bakım kayıt defteri saat kaça kadar teslim edilmelidir?

**Eşleşen parçalar:**

- **Parça 16** — benzerlik puanı `0.6555`: Madde 15 - Bakım Kayıt Defteri Teslimi: Her vardiya sonunda teknisyenler yaptıkları tüm işlemleri Teknik Bakım Kayıt Defteri'ne işlemeli ve defteri gündüz vardiyası için en geç saat 17:30'da, gece vardiyası için en geç saat 07:30'da Bakım Planlama Ofisi'ne teslim etmelidir.
- **Parça 17** — benzerlik puanı `0.1880`: Madde 16 - Periyodik Bakım Aralıkları: Her İHA 50 uçuş saatinde bir A-tipi bakıma, 200 uçuş saatinde bir C-tipi kapsamlı bakıma alınır; pervaneler ise uçuş saatinden bağımsız olarak her 25 uçuş saatinde bir çatlak ve balans kontrolünden geçirilir.
- **Parça 8** — benzerlik puanı `0.1010`: Madde 7 - İHA Uçuş İzninin Geçerliliği: Onaylanan İHA uçuş izni yalnızca belirtilen tarih için 06:00 ile 20:00 saatleri arasında geçerlidir; gece uçuşları için Operasyon Direktörü'nün ayrıca ıslak imzalı onayı gereklidir.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 5 — Belge içi

**Soru:** Kara kutu verileri uçuştan sonra ne kadar sürede yedeklenmeli ve kaç yıl saklanır?

**Eşleşen parçalar:**

- **Parça 20** — benzerlik puanı `0.7352`: Madde 19 - Kara Kutu Veri Yedekleme: Her İHA uçuşunun ardından uçuş veri kaydedicisindeki (kara kutu) veriler en geç 1 saat içinde şirketin şifreli sunucusuna yedeklenmelidir; bu veriler en az 5 yıl süreyle saklanır ve kaza durumunda 30 gün boyunca silinemez.
- **Parça 13** — benzerlik puanı `0.1498`: Madde 12 - Pilot Görev Süresi: Bir İHA pilotu bir vardiyada toplam 4 saatten fazla aktif uçuş yapamaz ve her 90 dakikalık kesintisiz uçuştan sonra en az 20 dakika dinlenme molası vermek zorundadır.
- **Parça 7** — benzerlik puanı `0.1185`: Madde 6 - İHA Uçuş İzni Başvurusu: Şirkete ait tüm insansız hava araçları (İHA) için uçuş izni talebi, planlanan uçuştan en az 72 saat önce Uçuş Operasyonları Birimi'ne UOB-7 formu ile yapılmalıdır; acil arama-kurtarma görevlerinde bu süre 4 saate indirilebilir.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 6 — Belge dışı

**Soru:** Şirket çalışanlarının yıllık izin hakkı kaç gündür?

**Eşleşen parçalar:**

- **Parça 6** — benzerlik puanı `0.1073`: Madde 5 - Sıcak İş İzni: Hangar içinde kaynak, taşlama veya açık alevle yapılacak her türlü sıcak iş için Hangar Güvenlik Şefi'nden en az 24 saat önce yazılı Sıcak İş İzni alınmalı ve çalışma süresince 6 kg'lık kuru kimyevi tozlu yangın söndürücü 3 metre mesafede hazır bulundurulmalıdır.
- **Parça 16** — benzerlik puanı `0.1022`: Madde 15 - Bakım Kayıt Defteri Teslimi: Her vardiya sonunda teknisyenler yaptıkları tüm işlemleri Teknik Bakım Kayıt Defteri'ne işlemeli ve defteri gündüz vardiyası için en geç saat 17:30'da, gece vardiyası için en geç saat 07:30'da Bakım Planlama Ofisi'ne teslim etmelidir.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 7 — Belge dışı

**Soru:** Personel yemekhanesinde öğle yemeği saat kaçta verilir?

**Eşleşen parçalar:**

- **Parça 2** — benzerlik puanı `0.1685`: Madde 1 - Hangar Giriş Kartı: Hangar alanına yalnızca adına düzenlenmiş, fotoğraflı ve kırmızı şeritli KYH-H sınıfı hangar giriş kartı bulunan personel girebilir; kart her girişte turnikeye okutulmalı ve başka bir kişiye kesinlikle ödünç verilmemelidir.
- **Parça 17** — benzerlik puanı `0.1227`: Madde 16 - Periyodik Bakım Aralıkları: Her İHA 50 uçuş saatinde bir A-tipi bakıma, 200 uçuş saatinde bir C-tipi kapsamlı bakıma alınır; pervaneler ise uçuş saatinden bağımsız olarak her 25 uçuş saatinde bir çatlak ve balans kontrolünden geçirilir.
- **Parça 22** — benzerlik puanı `0.0973`: Madde 21 - Alkol ve Uyuşturucu Yasağı: Uçuş ve bakım personelinin görev başlangıcından önceki 12 saat içinde alkol tüketmesi yasaktır; vardiya başında rastgele yapılan alkol testinde 0,00 promil dışındaki her sonuç görevden derhal uzaklaştırma ile sonuçlanır.

**Yanıt:** [HATA] GEMINI_API_KEY ortam değişkeni (veya .env dosyası) bulunamadı; Gemini'ye bağlanılamadı.

### Test 8 — Belge dışı

**Soru:** Türkiye'nin başkenti neresidir?

**Eşleşen parçalar:** Yok — hiçbir parça 0'dan büyük puan almadı.

**Yanıt:** Bu bilgi kurum belgesinde bulunmamaktadır.
