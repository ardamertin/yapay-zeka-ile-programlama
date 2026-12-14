AI TEST OTOMASYON ARACI
=======================

Python kaynak kodunu analiz eden, OpenAI ile unittest testleri üreten, bu testleri
subprocess ile çalıştıran, başarısızlıkları AI ile analiz edip rapor.txt'ye yazan
konsol uygulaması.

DOSYALAR
  main.py           : Ana program (menülü konsol uygulaması)
  hedef.py          : Test edilecek doğru siparis_tutari() fonksiyonu
  hedef_hatali.py   : Bilerek mantık hatası içeren kopya (başarısız senaryo denemesi)
  test_uretilen.py  : Program tarafından AI ile üretilen test dosyası
  rapor.txt         : Program tarafından eklenen (append) test raporları

KURULUM
  pip install openai

  Windows (PowerShell):
    $env:OPENAI_API_KEY = "anahtarınız"
    $env:OPENAI_MODEL   = "gpt-4o-mini"     (isteğe bağlı, varsayılan gpt-4o-mini)

  Linux/macOS:
    export OPENAI_API_KEY="anahtarınız"

  API anahtarını asla koda veya repoya yazmayın (.env dosyası .gitignore'dadır).

ÇALIŞTIRMA
  python main.py

  Başlangıçta klasördeki .py dosyaları listelenir; hedef dosya seçilir
  (Enter = hedef.py).

MENÜ
  1 Kaynak kodu göster          6 Sonuçları analiz et
  2 Sözdizimi kontrolü          7 AI hata analizi
  3 AI ile test üret            8 Rapor oluştur / göster
  4 Üretilen testleri göster    9 Hepsini sırayla çalıştır (AŞAMA 1..7)
  5 Testleri çalıştır           0 Çıkış

NOTLAR
  - Sözdizimi hatalı kaynak kod AI'ya gönderilmez.
  - AI cevabındaki ``` çitleri temizlenir, kod ast.parse ile doğrulanır; bozuksa
    AI'dan bir kez düzeltme istenir, yine bozuksa işlem durdurulur.
  - API anahtarı yoksa veya bağlantı hatası olursa [HATA] verilir, program çökmez.
