# src/BankaHesabi.java (Java)

### Açıklama

#### Amaç
Bu program, bir banka hesapını temsil eden bir sınıf oluşturur. Hesap sahibi ve bakiye bilgilerini saklar ve hesap işlemlerini gerçekleştirebilir.

#### Sınıf
- **BankaHesabi**: Bu sınıf, banka hesapını temsil eder.

#### Fonksiyonlar/Metotlar
1. **BankaHesabi(String hesapSahibi, double ilkBakiye)**
   - **Parametreler**: `hesapSahibi` (String), `ilkBakiye` (double)
   - **Dönüş Değeri**: Yok
   - **Açıklama**: Hesap sahibi ve ilk bakiye bilgilerini alarak hesap nesnesi oluşturur.

2. **paraYatir(double miktar)**
   - **Parametreler**: `miktar` (double)
   - **Dönüş Değeri**: Yok
   - **Açıklama**: Belirtilen miktarı hesaba yatırır. Miktar pozitif olmalıdır. Eğer miktar pozitif değilse, `IllegalArgumentException` fırlatılır.

3. **paraCek(double miktar)**
   - **Parametreler**: `miktar` (double)
   - **Dönüş Değeri**: Boolean
   - **Açıklama**: Belirtilen miktarı hesaptan çekir. Miktar pozitifse ve bakiyeyi aşmıyorsa işlem başarılı olur ve `true` döner. Aksi takdirde, işlem başarısız olur ve `false` döner.

4. **getBakiye()**
   - **Parametreler**: Yok
   - **Dönüş Değeri**: double
   - **Açıklama**: Hesaptaki bakiye bilgisini döner.

5. **main(String[] args)**
   - **Parametreler**: `args` (String[])
   - **Dönüş Değeri**: Yok
   - **Açıklama**: Programın başlangıcında çalıştırılır. Bir hesap nesnesi oluşturulur, para yatırılır, para çekılır ve hesap bilgileri yazdırılır.

#### Bağımlılıklar
- Yalnızca Java'nın standart sınıfları

#### Hata Durumları
- `paraYatir`: Miktar 0 veya negatifse `IllegalArgumentException` fırlatılır.
- `paraCek`: Miktar geçersizse veya bakiye yetersizse `false` döner, hata fırlatmaz.

#### Sınırlamalar
- `hesapSahibi` alanı `private final` olduğu için sonradan değiştirilemez ve dışarıdan okunacağı bir metot yoktur.
- Başlangıç bakiyesi doğrulanmaz; negatif değer kabul edilir.
