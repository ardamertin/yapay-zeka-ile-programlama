# src/geometri.cpp (C++)

### Açıklama

#### Amaç
Bu program, C++ dilinde bir dikdörtgen sınıfını tanımlar ve bu sınıftan örnekler oluşturarak alan, çevresi ve kare mi durumu hesaplar. Yapıcı geçersiz kenar değerlerinde hata fırlatır; `main` bu hatayı yakalamaz.

#### Sınıflar/Fonksiyonlar/Metotlar
1. **Dikdortgen**
   - **Constructor**: `Dikdortgen(double en, double boy)`
     - Parametreler: `en` (en), `boy` (boy)
     - Görev: Dikdörtgen sınıfının constructoru, verilen en ve boy değerlerini alır ve sınıfın private alanlarına atar. Ayrıca, en ve boy değerlerinin pozitif olup olmadığını kontrol eder. Eğer en veya boy negatif veya sıfır ise, `std::invalid_argument` hatası fırlatır.
   - **alan() const**
     - Görev: Dikdörtgenin alanını hesaplar ve döndürür.
   - **cevre() const**
     - Görev: Dikdörtgenin çevresini hesaplar ve döndürür.
   - **kareMi() const**
     - Görev: Dikdörtgenin kare mi durumunu kontrol eder ve boolean olarak döndürür.

2. **main()**
   - Görev: Programın ana fonksiyonudur. Dikdörtgen sınıfının bir örneği oluşturulur ve bu örneğin alan, çevresi ve kare mi durumu hesaplanır ve ekrana yazdırılır.

#### Parametreler
- `en` ve `boy`: Dikdörtgenin en ve boy değerleri.

#### Dönüş Değerleri
- `alan()`: Dikdörtgenin alanını double olarak döndürür.
- `cevre()`: Dikdörtgenin çevresini double olarak döndürür.
- `kareMi()`: Dikdörtgenin kare mi durumunu bool olarak döndürür.

#### Bağımlılıklar
- `#include <iostream>`: Standart giriş/çıkış kütüphanesi.
- `#include <stdexcept>`: Standart hata yönetimi kütüphanesi.

#### Hata Durumları
- `std::invalid_argument`: En veya boy negatif veya sıfır olursa fırlatılır.

#### Sınırlamalar
- En ve boy değerleri pozitif olmalıdır.
- `kareMi()` iki `double` değeri `==` ile karşılaştırır.
- `main()` sabit 3 ve 4 değerlerini kullanır, kullanıcıdan girdi almaz.
