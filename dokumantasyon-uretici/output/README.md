# Örnek Kaynak Kodlar: Banka Hesabı, Dikdörtgen ve Not Hesaplama

## 1. Proje Açıklaması

Bu proje birbirinden bağımsız üç kaynak dosyadan oluşur: bir banka hesabı sınıfı (Java), bir dikdörtgen sınıfı (C++) ve not hesaplama fonksiyonları (Python). Dosyalar birbirini çağırmaz; her biri kendi örnek çalıştırma kodunu içerir.

## 2. Kullanılan Teknolojiler

- Java (yalnızca standart sınıflar)
- C++ (`iostream`, `stdexcept`)
- Python (standart kütüphanedeki `math` modülü)

## 3. Kurulum

Java için JDK, C++ için bir derleyici, Python için Python 3 gerekir. Ek paket gerekmez. Gerekli en düşük sürümler: Koddan belirlenemedi.

## 4. Kullanım

Java:

```java
BankaHesabi hesap = new BankaHesabi("Deneme", 100);
hesap.paraYatir(50);
System.out.println(hesap.paraCek(500)); // false, bakiye yetersiz
System.out.println(hesap.getBakiye());  // 150.0
```

C++:

```cpp
Dikdortgen d(3, 4);
std::cout << d.alan() << " " << d.cevre() << " " << d.kareMi(); // 12 14 0
```

Python:

```python
from hesaplama import ortalama, standart_sapma, harf_notu

print(ortalama([45, 72, 90]))  # 69.0
print(harf_notu(72))           # B
```

## 5. Dosya Yapısı

- `src/BankaHesabi.java`: Para yatırma, para çekme ve bakiye okuma işlemlerini yapan sınıf.
- `src/geometri.cpp`: Alan, çevre ve kare kontrolü yapan dikdörtgen sınıfı.
- `src/hesaplama.py`: Ortalama, standart sapma ve harf notu fonksiyonları.

## 6. Sınıf ve Metotlar

| Ad | Görev | Parametre | Dönüş Değeri |
|---|---|---|---|
| `BankaHesabi` (yapıcı) | Hesap nesnesi oluşturur | `String hesapSahibi`, `double ilkBakiye` | Yok |
| `BankaHesabi.paraYatir` | Miktarı bakiyeye ekler | `double miktar` | `void` |
| `BankaHesabi.paraCek` | Uygunsa miktarı bakiyeden düşer | `double miktar` | `boolean` |
| `BankaHesabi.getBakiye` | Güncel bakiyeyi verir | Yok | `double` |
| `BankaHesabi.main` | Örnek hesap işlemlerini çalıştırır | `String[] args` | `void` |
| `Dikdortgen` (yapıcı) | Dikdörtgen nesnesi oluşturur | `double en`, `double boy` | Yok |
| `Dikdortgen.alan` | Alanı hesaplar | Yok | `double` |
| `Dikdortgen.cevre` | Çevreyi hesaplar | Yok | `double` |
| `Dikdortgen.kareMi` | Kenarların eşit olup olmadığını bildirir | Yok | `bool` |
| `main` (C++) | Örnek dikdörtgenin değerlerini yazdırır | Yok | `int` |
| `ortalama` | Notların ortalamasını hesaplar | `notlar` | Sayı |
| `standart_sapma` | Notların standart sapmasını hesaplar (n'e bölerek) | `notlar` | `float` |
| `harf_notu` | Puanı harf notuna çevirir | `puan` | `"A"`, `"B"`, `"C"`, `"F"` veya `None` |

## 7. Hata ve Sınır Durumları

- `paraYatir`: Miktar 0 veya negatifse `IllegalArgumentException` fırlatır.
- `paraCek`: Miktar 0 veya negatifse ya da bakiyeyi aşıyorsa `false` döner, bakiye değişmez; hata fırlatmaz.
- `BankaHesabi` yapıcısı başlangıç bakiyesini doğrulamaz, negatif değer kabul edilir.
- `Dikdortgen` yapıcısı kenarlardan biri 0 veya negatifse `std::invalid_argument` fırlatır.
- `ortalama` boş listede `ValueError` fırlatır; `standart_sapma` da `ortalama` işlevini çağırdığı için aynı hatayı verir.
- `harf_notu` 0-100 dışındaki puanlarda `None` döner. Sınırlar: 85 ve üstü A, 70 ve üstü B, 50 ve üstü C, altı F.

## 8. Geliştirme Önerileri

Aşağıdakiler mevcut özellik değildir.

- Öneri: `BankaHesabi` yapıcısında negatif başlangıç bakiyesi reddedilebilir.
- Öneri: Her dil için birim testleri eklenebilir.
