# Canlı Yayın Rehberi

Mimari: **Supabase** (PostgreSQL) → **Render** veya **Railway** (FastAPI arka uç) → **Vercel** (Next.js ön yüz) → **.com.tr** alan adı.

> Marka adı yalnızca `APP_NAME` ortam değişkeninden okunur. Aşağıdaki `alanadiniz.com.tr` ifadesini kendi alan adınızla değiştirin.

---

## 0. Hazırlık — GitHub

```powershell
git init
git add .
git commit -m "İlk sürüm"
git branch -M main
git remote add origin https://github.com/KULLANICI/DEPO.git
git push -u origin main
```

`.env`, `*.db`, `.venv/` ve `node_modules/` `.gitignore` sayesinde depoya **gönderilmez**. Örnek değerler `.env.example` ve `frontend/.env.example` dosyalarındadır.

---

## 1. Veritabanı — Supabase

1. [supabase.com](https://supabase.com) → **New project**. Bölge: **Central EU (Frankfurt)**. Güçlü bir veritabanı şifresi belirleyin.
2. **Connect** → **Session pooler** sekmesindeki bağlantı adresini kopyalayın:
   `postgresql://postgres.PROJE_ID:SIFRE@aws-0-eu-central-1.pooler.supabase.com:5432/postgres`
   - *Direct connection* yalnızca IPv6 destekler; Render/Railway için **Session pooler** kullanın.
   - `postgres://` / `postgresql://` ön eki uygulama tarafından otomatik olarak `postgresql+psycopg://` sürücüsüne çevrilir.
3. Tablo oluşturmanıza gerek yoktur: arka uç ilk açılışta tabloları kurar, eski veritabanlarına eksik sütunları (ör. `pin_hash`, `credential_kind`) otomatik ekler.

---

## 2. Arka Uç — Render (önerilen)

1. [render.com](https://render.com) → **New → Blueprint** → GitHub deposunu seçin. Kök dizindeki `render.yaml` okunur.
2. İstenen değişkenleri girin:

| Değişken | Değer |
|---|---|
| `APP_NAME` | Marka adınız |
| `APP_DOMAIN` | `alanadiniz.com.tr` |
| `DATABASE_URL` | Supabase Session pooler adresi |
| `ALLOWED_ORIGINS` | `https://finans-platform-pro.vercel.app,https://alanadiniz.com.tr,https://www.alanadiniz.com.tr` (yalnızca bu adresler kabul edilir) |
| `SECRET_KEY` | Render otomatik üretir (oturumları imzalar — **değiştirmeyin**, değişirse herkes yeniden giriş yapar) |
| `RECAPTCHA_SECRET_KEY` | Google reCAPTCHA v2 gizli anahtarı (aşağıdaki 3.1 adımı) |
| `RECAPTCHA_ALLOWED_HOSTNAMES` | `finans-platform-pro.vercel.app,alanadiniz.com.tr` |
| `ENV` | `production` (Swagger/ReDoc kapanır, sağlık yanıtı sadeleşir) |
| `ADMIN_TOKEN` | Render otomatik üretir; güvenlik denetim kaydını okumak, platform acil durdurması ve uygunsuz profil fotoğrafını kaldırmak için |

3. Dağıtım bitince `https://<servis>.onrender.com/api/v1/health` adresi şunu döndürmelidir:
   `{"status": "ok"}` (üretimde altyapı ayrıntısı gösterilmez; `/docs` ve `/redoc` kapalıdır)

> Ücretsiz planda servis 15 dakika boşta kalınca uyur; ilk istek ~30–60 sn sürebilir. Canlı yayın için **Starter** plan önerilir.

### Alternatif — Railway

**New Project → Deploy from GitHub repo**. Kök dizindeki `Dockerfile` ve `railway.json` kullanılır (sağlık kontrolü: `/api/v1/health`). Yukarıdaki değişkenleri **Variables** sekmesine girin. `SECRET_KEY` için:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

---

## 3. Ön Yüz — Vercel

1. [vercel.com](https://vercel.com) → **Add New → Project** → aynı depo.
2. **Root Directory:** `frontend` (çerçeve otomatik olarak Next.js algılanır; `frontend/vercel.json` geçerlidir).
3. **Environment Variables** (Production + Preview):

| Değişken | Değer |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://api.alanadiniz.com.tr` (alan adı bağlanana kadar `https://<servis>.onrender.com`) |
| `APP_NAME` | Marka adınız (yalnızca arka uca ulaşılamazsa kullanılan yedek ad) |

4. **Deploy**. `NEXT_PUBLIC_API_URL` tanımlı değilse üretim derlemesi bilerek hata verir.

Marka adı, sayfa başlığı ve logo çalışma anında `GET /api/v1/config` uç noktasından okunur. Arka uçta `APP_NAME` değiştirdiğinizde ön yüzü yeniden derlemeniz gerekmez (sunucu tarafı başlık saatlik yenilenir).

---

### 3.1 Google reCAPTCHA v2 ("Ben robot değilim")

1. [google.com/recaptcha/admin](https://www.google.com/recaptcha/admin) → **v2 → "Ben robot değilim" onay kutusu**.
2. Alan adları: `finans-platform-pro.vercel.app`, `alanadiniz.com.tr` (yerel deneme için `localhost`).
3. **Site anahtarı** → Vercel'de `NEXT_PUBLIC_RECAPTCHA_SITE_KEY` (ardından **Redeploy**).
4. **Gizli anahtar** → Render'da `RECAPTCHA_SECRET_KEY`.
5. İkisini birlikte tanımlayın: yalnızca gizli anahtar girilirse kayıt/giriş reddedilir (form belirteç gönderemez);
   yalnızca site anahtarı girilirse kutu görünür ama sunucu doğrulamaz.

---

## 4. Alan Adı — .com.tr

1. Alan adını TRABİS'e akredite bir kayıt firmasından alın.
2. **Vercel → Project → Settings → Domains:** `alanadiniz.com.tr` ve `www.alanadiniz.com.tr` ekleyin.
3. **Render → Service → Settings → Custom Domains:** `api.alanadiniz.com.tr` ekleyin.
4. Kayıt firmanızın DNS panelinde:

| Tür | Ad | Değer |
|---|---|---|
| A | `@` | `76.76.21.21` (Vercel) |
| CNAME | `www` | `cname.vercel-dns.com` |
| CNAME | `api` | `<servis>.onrender.com` |

5. SSL sertifikaları Vercel ve Render tarafından otomatik üretilir (DNS yayılımı birkaç dakika ile birkaç saat sürebilir).
6. Son olarak Vercel'de `NEXT_PUBLIC_API_URL=https://api.alanadiniz.com.tr` yapıp **Redeploy** edin; Render'da `ALLOWED_ORIGINS` değerinin alan adınızı içerdiğini doğrulayın.

---

## 5. Yayın Sonrası Kontrol Listesi

- [ ] `https://api.alanadiniz.com.tr/api/v1/health` → `{"status": "ok"}`; `/docs` → 404
- [ ] Denetim kaydı: `curl -H "X-Admin-Token: <ADMIN_TOKEN>" https://api.alanadiniz.com.tr/api/v1/security/logs`
- [ ] Ana sayfada üst şerit fiyatları ve başlıktaki marka adı görünüyor
- [ ] Giriş yapmadan site yalnızca giriş/kayıt ekranını gösteriyor; `curl https://api.../api/v1/market/catalog` → 401
- [ ] Güçlü şifreli yeni hesap açılıyor ("Ben robot değilim" doğrulamasıyla); çıkış yapıp şifreyle tekrar giriş yapılabiliyor
- [ ] Alım-satım ve döviz takası çalışıyor; işlem geçmişi Supabase'de kalıcı (servis yeniden başlatılınca kaybolmuyor)
- [ ] "Canlı Haber & Duygu Analizi" kartı haber listeliyor

## 6. Önemli Notlar

- **Gizli bilgiler:** `DATABASE_URL` ve `SECRET_KEY` yalnızca platform panellerine girilir; depoya eklenmez.
- **Veri kaynağı lisansları:** Yahoo Finance (yfinance) ve varsayılan Google Haberler RSS yedeği kişisel/ticari olmayan kullanım koşullarına tabidir. Ticari yayında lisanslı bir veri/haber sağlayıcısına geçin; RSS yedeği `NEWS_RSS_TEMPLATE` değişkeniyle değiştirilebilir veya boş bırakılarak kapatılabilir.
- **Güvenlik:** Giriş yapmadan hiçbir içerik görüntülenemez. Yeni hesaplarda güçlü şifre zorunludur; eski PIN'li hesaplar PIN'leriyle giriş yapar ve şifre belirlemeden işlem yapamaz. IP başına dakikada kayıt 3, giriş 10, işlem 30, yapay zekâ 40 istekle sınırlıdır (aşımda `429`). Sınırlar `RATE_LIMIT_*` değişkenleriyle ayarlanır.
- **Ölçekleme:** Hatalı giriş deneme sınırı ve IP hız sınırları süreç belleğinde tutulur; birden fazla örnek (instance) çalıştırırsanız sınırlar örnek başına uygulanır (gerekirse Redis tabanlı sınırlayıcıya geçin).
