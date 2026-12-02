# -*- coding: utf-8 -*-
"""
NordicBrew - Adim 2/2: Sepet Yonetimi, Kupon Motoru ve Odeme Akisi

Tek bir Gemini istegiyle app.js, cart.html ve checkout.html uretir, ardindan
index.html / product.html / contact.html sayfalarini app.js'e baglar.

Kurulum:   pip install google-genai
Kullanim:  $env:GEMINI_API_KEY = "ANAHTAR"      (veya .env dosyasina GEMINI_API_KEY=...)
           python eticaret_adim2.py

Gemini'ye ulasilamazsa (anahtar yok / model kapali / ag hatasi) yerlesik sablonlar
kullanilir; boylece cikti her durumda calisir. API anahtari koda yazilmaz.
"""
import argparse
import os
import re
import sys

MODEL = "gemini-2.5-flash"
FALLBACK_MODELS = ["gemini-3.8-flash"]  # 2.5-flash yeni hesaplara kapaliysa (404) denenir
TEMPERATURE = 0.4
MAX_OUTPUT_TOKENS = 65536
BASE = os.path.dirname(os.path.abspath(__file__))
SEPARATORS = ["===APP.JS===", "===CART.HTML===", "===CHECKOUT.HTML==="]


# --------------------------------------------------------------------------
# yardimcilar
# --------------------------------------------------------------------------
def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def load_env(path):
    """Basit .env okuyucu (python-dotenv gerektirmez). Var olan ortam degiskenini ezmez."""
    if not os.path.isfile(path):
        return
    for line in read(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def strip_fence(text):
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text)
    return text.strip()


def split_sections(raw):
    out = {}
    parts = re.split("(" + "|".join(re.escape(s) for s in SEPARATORS) + ")", raw)
    for i in range(1, len(parts) - 1, 2):
        out[parts[i]] = strip_fence(parts[i + 1])
    return out


# --------------------------------------------------------------------------
# sayfalardan ortak tasarim parcalarini cikar (navbar / stil / footer)
# --------------------------------------------------------------------------
def extract_shell(index_html):
    css = re.search(r"<style>(.*?)</style>", index_html, re.S)
    nav = re.search(r"<nav>.*?</nav>", index_html, re.S)
    foot = re.search(r"<footer>.*?</footer>(?:\s*<div class=\"toast\"[^>]*></div>)?", index_html, re.S)
    if not (css and nav and foot):
        raise RuntimeError("index.html içinde <style>, <nav> veya <footer> bulunamadı. Önce 1. Adım dosyalarını üretin.")
    return css.group(1).strip(), nav.group(0), foot.group(0)


# --------------------------------------------------------------------------
# GEMINI (google-genai)
# --------------------------------------------------------------------------
def build_prompt():
    return """
NordicBrew e-ticaret sitesinin 2. adımını yaz: sepet yönetimi, kupon motoru ve ödeme akışı.
Yanıtı YALNIZCA şu 3 ayıraçla, bu sırayla ver; ayıraç dışında açıklama yazma:

===APP.JS===
(Ortak sepet motoru. Tüm sayfalarda <script src="app.js"></script> ile yüklenir. Fonksiyonları window'a ver.)
- localStorage anahtarı 'eticaret_sepet': [{id, ad, fiyat, gorsel, adet, stok}]. Kupon anahtarı 'eticaret_kupon'.
- sepetiGetir(), sepeteEkle(urun, adet): sepette varsa adedi artırır, stok sınırını ASLA aşmaz.
  urun nesnesi ad/name, fiyat/price, gorsel/image, stok/stock alanlarından hangisini taşırsa kabul et.
- adetDegistir(id, delta), urunuSil(id), sepetiTemizle()
- kuponUygula(kod) -> {ok, mesaj}: 'OGRENCI20' ara toplamdan %20, 'HOSGELDIN100' 100 TL sabit indirim; kuponGetir(), kuponKaldir()
- hesapla() -> {ara, indirim, kargo, kdv, toplam, kupon, adetToplam}
  Kargo: ara toplam 1500 TL ve üzeriyse 0, altında 75 TL (sepet boşsa 0). KDV %20 (indirimli tutar üzerinden). Toplam = ara - indirim + kargo + kdv.
- tl(sayi) -> "1.234,50 ₺" biçimi, bildirim(mesaj, tip) -> sağ üstte 3 saniye görünüp kaybolan modern Toast, rozetGuncelle()
- Tüm sayfalardaki #sepet-sayac rozetini anlık güncelle; sepet değişince document'e 'sepetDegisti' olayı gönder.
- Ürün eklenince Toast: "Ürün sepete eklendi!".
- Global değişken çakışmasını önlemek için kodu IIFE içine al; yalnızca fonksiyonları window'a ata.

===CART.HTML===
(Sepetim sayfası; <script src="app.js"></script> kullanır.)
- Sistem mesajındaki <style>, <nav> ve <footer> yapısını BİREBİR kullan (aynı renkler, aynı navbar/footer).
- Sepet tablosu: ürün görseli, adı, birim fiyat, stok sınırlı (- / +) adet kontrolü, satır toplamı, silme butonu.
- Sepet boşsa "Sepetiniz şu an boş" mesajı ve index.html'e giden "Alışverişe Dön" butonu.
- Kupon kutusu (geçersiz kodda kırmızı uyarı), sipariş özeti kartı: Ara Toplam, İndirim, Kargo, KDV (%20), Genel Toplam
  ve checkout.html'e giden "Ödemeye Geç" butonu. Hesaplamaları app.js'teki hesapla() ile yap.

===CHECKOUT.HTML===
(Ödeme sayfası; <script src="app.js"></script> kullanır; aynı navbar/footer/stil.)
- Sağda özet sipariş kartı. Sol tarafta teslimat formu: Ad Soyad, Telefon (05XX formatı kontrolü), İl, İlçe, Açık Adres (JavaScript doğrulamalı).
- Etkileşimli sanal kredi kartı: Kart Numarası (4'lü gruplu), Kart Sahibi, Son Kullanma Tarihi yazdıkça kart üzerinde anlık güncellensin;
  CVV alanına odaklanınca kartın arka yüzü CSS 3D flip (rotateY) animasyonuyla dönsün.
- "Siparişi Onayla": doğrulamalar geçince sepetiTemizle() çalışsın, rastgele #SP-2026-XXXX (4 haneli) sipariş numarası ve şık bir sipariş özet fişi gösterilsin.

Tüm metinler Türkçe, harici kütüphane yok. Sayfa renkleri: #0f0c0a, #1c1613, #d97706, #fbbf24.
""".strip()


def call_gemini(system_context, model):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY tanımlı değil (ortam değişkeni veya .env)")
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise RuntimeError("google-genai kurulu değil: pip install google-genai")
    client = genai.Client(api_key=key)
    resp = client.models.generate_content(
        model=model,
        contents=build_prompt(),
        config=types.GenerateContentConfig(
            system_instruction=system_context,
            temperature=TEMPERATURE,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        ),
    )
    return resp.text or ""


# --------------------------------------------------------------------------
# YEDEK SABLONLAR
# --------------------------------------------------------------------------
APP_JS = r"""/* NordicBrew - Ortak Sepet & Durum Motoru (eticaret_sepet) */
(function () {
  'use strict';
  var SEPET = 'eticaret_sepet', KUPON = 'eticaret_kupon';
  var KUPONLAR = {
    OGRENCI20: { tip: 'yuzde', deger: 20, aciklama: '%20 öğrenci indirimi' },
    HOSGELDIN100: { tip: 'sabit', deger: 100, aciklama: '100 TL hoş geldin indirimi' }
  };
  var KARGO_LIMIT = 1500, KARGO_UCRET = 75, KDV = 0.20;

  function oku(k, v) { try { var r = localStorage.getItem(k); return r === null ? v : JSON.parse(r); } catch (e) { return v; } }
  function yaz(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  function sil(k) { try { localStorage.removeItem(k); } catch (e) {} }
  function yuvarla(n) { return Math.round(n * 100) / 100; }
  function tl(n) { return new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n || 0) + ' ₺'; }

  /* ---------- sepet ---------- */
  function sepetiGetir() {
    var s = oku(SEPET, []);
    return Array.isArray(s) ? s.filter(function (i) { return i && i.id != null && i.adet > 0; }) : [];
  }
  function sepetiKaydet(s) {
    yaz(SEPET, s);
    rozetGuncelle();
    document.dispatchEvent(new CustomEvent('sepetDegisti'));
  }
  function normalize(u) {
    var stok = parseInt(u.stok != null ? u.stok : u.stock, 10);
    return {
      id: u.id,
      ad: u.ad || u.name || 'Ürün',
      fiyat: Number(u.fiyat != null ? u.fiyat : u.price) || 0,
      gorsel: u.gorsel || u.image || '',
      adet: 0,
      stok: isNaN(stok) ? 99 : stok
    };
  }
  function bul(s, id) {
    for (var i = 0; i < s.length; i++) if (String(s[i].id) === String(id)) return s[i];
    return null;
  }
  function sepeteEkle(urun, adet) {
    if (!urun || urun.id == null) return false;
    adet = parseInt(adet, 10);
    if (!(adet > 0)) adet = 1;
    var n = normalize(urun), s = sepetiGetir(), it = bul(s, n.id);
    if (n.stok <= 0) { bildirim('Bu ürün tükendi.', 'hata'); return false; }
    var mevcut = it ? it.adet : 0;
    if (mevcut >= n.stok) { bildirim('Stok sınırına ulaşıldı (en fazla ' + n.stok + ' adet).', 'hata'); return false; }
    var yeni = Math.min(mevcut + adet, n.stok);
    if (it) { it.adet = yeni; it.stok = n.stok; it.fiyat = n.fiyat; }
    else { n.adet = yeni; s.push(n); }
    sepetiKaydet(s);
    if (yeni < mevcut + adet) bildirim('Stok sınırı nedeniyle adet ' + yeni + ' olarak ayarlandı.', 'hata');
    else bildirim('Ürün sepete eklendi!');
    return true;
  }
  function adetDegistir(id, delta) {
    var s = sepetiGetir(), it = bul(s, id);
    if (!it) return false;
    var yeni = it.adet + (parseInt(delta, 10) || 0);
    if (yeni > it.stok) { yeni = it.stok; bildirim('Stok sınırı: en fazla ' + it.stok + ' adet.', 'hata'); }
    if (yeni < 1) yeni = 1;
    it.adet = yeni;
    sepetiKaydet(s);
    return true;
  }
  function urunuSil(id) {
    sepetiKaydet(sepetiGetir().filter(function (i) { return String(i.id) !== String(id); }));
  }
  function sepetiTemizle() {
    sil(KUPON);
    sepetiKaydet([]);
  }

  /* ---------- kupon & hesap ---------- */
  function kuponGetir() {
    var k = oku(KUPON, null);
    return k && KUPONLAR[k] ? k : null;
  }
  function kuponUygula(kod) {
    kod = String(kod || '').trim().toUpperCase();
    if (!kod) return { ok: false, mesaj: 'Lütfen bir kupon kodu girin.' };
    if (!KUPONLAR[kod]) return { ok: false, mesaj: 'Geçersiz kupon kodu.' };
    yaz(KUPON, kod);
    document.dispatchEvent(new CustomEvent('sepetDegisti'));
    return { ok: true, mesaj: kod + ' uygulandı: ' + KUPONLAR[kod].aciklama + '.' };
  }
  function kuponKaldir() {
    sil(KUPON);
    document.dispatchEvent(new CustomEvent('sepetDegisti'));
  }
  function hesapla() {
    var s = sepetiGetir(), ara = 0, adetToplam = 0;
    s.forEach(function (i) { ara += i.fiyat * i.adet; adetToplam += i.adet; });
    ara = yuvarla(ara);
    var kod = kuponGetir(), k = kod ? KUPONLAR[kod] : null, indirim = 0;
    if (k) indirim = k.tip === 'yuzde' ? ara * k.deger / 100 : Math.min(k.deger, ara);
    indirim = yuvarla(indirim);
    var net = ara - indirim;
    var kargo = s.length === 0 ? 0 : (ara >= KARGO_LIMIT ? 0 : KARGO_UCRET);
    var kdv = yuvarla(net * KDV);
    return { ara: ara, indirim: indirim, kargo: kargo, kdv: kdv, toplam: yuvarla(net + kargo + kdv), kupon: kod, adetToplam: adetToplam };
  }

  /* ---------- rozet & toast ---------- */
  function rozetGuncelle() {
    var n = sepetiGetir().reduce(function (t, i) { return t + i.adet; }, 0);
    var l = document.querySelectorAll('#sepet-sayac');
    for (var i = 0; i < l.length; i++) l[i].textContent = n;
  }
  function bildirim(msg, tip) {
    if (!document.body) return;
    if (!document.getElementById('app-toast-stil')) {
      var st = document.createElement('style');
      st.id = 'app-toast-stil';
      st.textContent = '#app-toast-kutu{position:fixed;top:80px;right:20px;z-index:99999;display:flex;flex-direction:column;gap:10px;pointer-events:none}' +
        '.app-toast{background:#1c1613;color:#f5ebe0;border:1px solid #d97706;border-left:5px solid #fbbf24;padding:13px 18px;border-radius:10px;font-weight:600;box-shadow:0 10px 30px rgba(0,0,0,.55);opacity:0;transform:translateX(30px);transition:opacity .3s,transform .3s;max-width:320px}' +
        '.app-toast.goster{opacity:1;transform:none}.app-toast.hata{border-left-color:#ef4444}';
      document.head.appendChild(st);
    }
    var kutu = document.getElementById('app-toast-kutu');
    if (!kutu) { kutu = document.createElement('div'); kutu.id = 'app-toast-kutu'; document.body.appendChild(kutu); }
    var t = document.createElement('div');
    t.className = 'app-toast' + (tip === 'hata' ? ' hata' : '');
    t.textContent = msg;
    kutu.appendChild(t);
    setTimeout(function () { t.classList.add('goster'); }, 10);
    setTimeout(function () { t.classList.remove('goster'); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 350); }, 3000);
  }

  /* ---------- dışa aç ---------- */
  var api = {
    sepetiGetir: sepetiGetir, sepeteEkle: sepeteEkle, adetDegistir: adetDegistir, urunuSil: urunuSil,
    sepetiTemizle: sepetiTemizle, kuponUygula: kuponUygula, kuponGetir: kuponGetir, kuponKaldir: kuponKaldir,
    hesapla: hesapla, tl: tl, bildirim: bildirim, rozetGuncelle: rozetGuncelle
  };
  Object.keys(api).forEach(function (k) { window[k] = api[k]; });

  /* 1. adımdaki sayfalar addToCart / updateBadge / toast çağırıyor olabilir: yeni motora yönlendir */
  function uyumluluk() {
    window.addToCart = sepeteEkle;
    window.updateBadge = rozetGuncelle;
    window.toast = bildirim;
    window.getCart = sepetiGetir;
  }
  uyumluluk();

  function baslat() {
    uyumluluk();
    var r = document.querySelectorAll('#sepet-sayac');
    for (var i = 0; i < r.length; i++) {
      var a = r[i].closest ? r[i].closest('a') : null;
      if (a) a.setAttribute('href', 'cart.html');
    }
    rozetGuncelle();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', baslat);
  else baslat();
  window.addEventListener('storage', rozetGuncelle);
})();
"""

PAGE_HEAD = ('<!DOCTYPE html>\n<html lang="tr"><head><meta charset="UTF-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
             '<title>__TITLE__</title><style>__CSS__\n__EXTRA__</style></head><body>\n__NAV__\n')
PAGE_TAIL = '\n__FOOTER__\n<script src="app.js"></script>\n<script>\n__JS__\n</script></body></html>'

CART_EXTRA = """
.page-title{color:var(--gold);margin:34px 0 18px}
.cart-layout{display:grid;grid-template-columns:2fr 1fr;gap:28px;align-items:start;padding-bottom:60px}
.tablo-kap{overflow-x:auto;border:1px solid var(--line);border-radius:14px;background:var(--card)}
table.cart{width:100%;border-collapse:collapse}
.cart th{text-align:left;color:var(--muted);font-size:.8rem;text-transform:uppercase;letter-spacing:.6px;padding:12px 14px;background:#150f0c}
.cart td{padding:14px;border-top:1px solid var(--line);vertical-align:middle}
.cart img{width:86px;border-radius:8px;display:block}
.prod{display:flex;gap:14px;align-items:center}
.sum{background:var(--card);border:1px solid var(--line);border-top:3px solid var(--copper);border-radius:14px;padding:22px;position:sticky;top:84px}
.sum h3{color:var(--gold);margin-bottom:14px}
.row{display:flex;justify-content:space-between;gap:12px;padding:7px 0;color:var(--muted)}
.row.total{border-top:1px solid var(--line);margin-top:8px;padding-top:14px;color:var(--text);font-size:1.2rem;font-weight:800}
.row.total span:last-child{color:var(--gold)}
.row.disc span:last-child{color:#86efac}
.coupon{display:flex;gap:8px;margin:10px 0 4px}
.coupon input{flex:1;text-transform:uppercase}
.msg{font-size:.85rem;min-height:1.2em;margin-bottom:12px}
.msg.ok{color:#86efac}.msg.bad{color:#fca5a5}
.del{background:none;border:1px solid #7f1d1d;color:#fca5a5;border-radius:8px;padding:7px 10px;cursor:pointer}
.del:hover{background:#7f1d1d;color:#fff}
.empty-cart{text-align:center;padding:90px 0}
.stack{display:flex;flex-direction:column;gap:10px;margin-top:14px}
.stack .btn{text-align:center}
@media(max-width:860px){.cart-layout{grid-template-columns:1fr}.sum{position:static}}
"""

CART_BODY = """<main class="container" id="kok"></main>"""

CART_JS = r"""
var K = document.getElementById('kok');
var kmsg = null;
function kac(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
function ciz() {
  var s = sepetiGetir();
  if (!s.length) {
    K.innerHTML = '<div class="empty-cart"><h2 class="page-title">Sepetiniz şu an boş</h2>' +
      '<p style="color:var(--muted);margin-bottom:22px">Henüz sepetinize ürün eklemediniz.</p>' +
      '<a class="btn btn-primary" href="index.html">Alışverişe Dön</a></div>';
    return;
  }
  var h = hesapla();
  var satirlar = s.map(function (i) {
    return '<tr data-id="' + kac(i.id) + '"><td><div class="prod"><img src="' + kac(i.gorsel) + '" alt="' + kac(i.ad) + '">' +
      '<div><div class="name">' + kac(i.ad) + '</div><small style="color:var(--muted)">Stok: ' + i.stok + '</small></div></div></td>' +
      '<td>' + tl(i.fiyat) + '</td>' +
      '<td><div class="qty"><button data-act="eksi" aria-label="Azalt"' + (i.adet <= 1 ? ' disabled' : '') + '>-</button><span>' + i.adet +
      '</span><button data-act="arti" aria-label="Artır"' + (i.adet >= i.stok ? ' disabled' : '') + '>+</button></div></td>' +
      '<td><strong style="color:var(--gold)">' + tl(i.fiyat * i.adet) + '</strong></td>' +
      '<td><button class="del" data-act="sil">Sil</button></td></tr>';
  }).join('');
  var kod = h.kupon;
  K.innerHTML = '<h1 class="page-title">Sepetim</h1><div class="cart-layout">' +
    '<div class="tablo-kap"><table class="cart"><thead><tr><th>Ürün</th><th>Birim Fiyat</th><th>Adet</th><th>Toplam</th><th></th></tr></thead><tbody>' + satirlar + '</tbody></table></div>' +
    '<aside class="sum"><h3>Sipariş Özeti</h3>' +
    '<div class="coupon"><input id="kupon" type="text" placeholder="Kupon kodu" value="' + (kod ? kac(kod) : '') + '"><button class="btn btn-ghost" data-act="kupon">Uygula</button></div>' +
    '<div class="msg ' + (kmsg ? (kmsg.ok ? 'ok' : 'bad') : '') + '" id="kmsg">' + (kmsg ? kac(kmsg.mesaj) : '') + '</div>' +
    '<div class="row"><span>Ara Toplam</span><span>' + tl(h.ara) + '</span></div>' +
    (h.indirim > 0 ? '<div class="row disc"><span>İndirim (' + kac(kod) + ')</span><span>-' + tl(h.indirim) + '</span></div>' : '') +
    '<div class="row"><span>Kargo</span><span>' + (h.kargo === 0 ? 'Ücretsiz' : tl(h.kargo)) + '</span></div>' +
    '<div class="row"><span>KDV (%20)</span><span>' + tl(h.kdv) + '</span></div>' +
    '<div class="row total"><span>Genel Toplam</span><span>' + tl(h.toplam) + '</span></div>' +
    '<div class="stack"><a class="btn btn-primary" href="checkout.html">Ödemeye Geç</a>' +
    (kod ? '<button class="btn btn-ghost" data-act="kuponkaldir">Kuponu Kaldır</button>' : '') +
    '<button class="btn btn-ghost" data-act="temizle">Sepeti Temizle</button></div>' +
    '<p style="color:var(--muted);font-size:.8rem;margin-top:12px">1.500 ₺ ve üzeri siparişlerde kargo ücretsizdir.</p></aside></div>';
}
function kuponDene() {
  var el = document.getElementById('kupon');
  kmsg = kuponUygula(el ? el.value : '');
  ciz();
}
K.addEventListener('click', function (e) {
  var b = e.target.closest('[data-act]');
  if (!b) return;
  var tr = b.closest('tr'), id = tr ? tr.dataset.id : null, a = b.dataset.act;
  if (a === 'eksi') adetDegistir(id, -1);
  else if (a === 'arti') adetDegistir(id, 1);
  else if (a === 'sil') urunuSil(id);
  else if (a === 'temizle') { kmsg = null; sepetiTemizle(); }
  else if (a === 'kupon') kuponDene();
  else if (a === 'kuponkaldir') { kmsg = null; kuponKaldir(); }
});
K.addEventListener('keydown', function (e) {
  if (e.key === 'Enter' && e.target.id === 'kupon') { e.preventDefault(); kuponDene(); }
});
var ilkKez = true;
document.addEventListener('sepetDegisti', ciz);
window.addEventListener('storage', ciz);
ciz();
"""

CHECKOUT_EXTRA = """
.page-title{color:var(--gold);margin:34px 0 18px}
.co-layout{display:grid;grid-template-columns:1.6fr 1fr;gap:28px;align-items:start;padding-bottom:60px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px;margin-bottom:22px}
.panel h3{color:var(--gold);margin-bottom:16px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.sum{background:var(--card);border:1px solid var(--line);border-top:3px solid var(--copper);border-radius:14px;padding:22px;position:sticky;top:84px}
.sum h3{color:var(--gold);margin-bottom:14px}
.row{display:flex;justify-content:space-between;gap:12px;padding:7px 0;color:var(--muted)}
.row.total{border-top:1px solid var(--line);margin-top:8px;padding-top:14px;color:var(--text);font-size:1.2rem;font-weight:800}
.row.total span:last-child{color:var(--gold)}
.row.disc span:last-child{color:#86efac}
.mini{display:flex;gap:10px;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);font-size:.9rem}
.mini img{width:54px;border-radius:6px}
.mini .grow{flex:1}
.kart-sahne{perspective:1000px;width:100%;max-width:380px;height:220px;margin:0 auto 24px}
.kart-ic{position:relative;width:100%;height:100%;transition:transform .7s;transform-style:preserve-3d}
.kart-sahne.cevrildi .kart-ic{transform:rotateY(180deg)}
.yuz{position:absolute;top:0;left:0;right:0;bottom:0;border-radius:16px;backface-visibility:hidden;-webkit-backface-visibility:hidden;padding:22px;display:flex;flex-direction:column;justify-content:space-between;border:1px solid var(--copper);box-shadow:0 14px 34px rgba(0,0,0,.55)}
.on{background:linear-gradient(135deg,#3a2410,#1c1613 60%,#2a1a0c)}
.arka{background:linear-gradient(135deg,#2a1a0c,#1c1613);transform:rotateY(180deg);padding:22px 0;justify-content:flex-start;gap:20px}
.bant{height:44px;background:#000}
.cvvkutu{margin:0 22px;background:#f5ebe0;color:#111;text-align:right;padding:8px 12px;border-radius:6px;font-family:'Courier New',monospace;letter-spacing:3px;height:36px;font-weight:700}
.ust{display:flex;justify-content:space-between;align-items:center}
.cip{width:46px;height:34px;border-radius:6px;background:linear-gradient(135deg,var(--gold),var(--copper))}
.marka{color:var(--gold);font-weight:800;letter-spacing:.5px}
.kno{font-family:'Courier New',monospace;font-size:1.3rem;letter-spacing:2px;color:var(--gold)}
.alt{display:flex;justify-content:space-between;align-items:flex-end;gap:10px}
.alt small{display:block;color:var(--muted);font-size:.65rem;letter-spacing:1px}
.alt b{font-size:.95rem;letter-spacing:1px}
.fis{background:var(--card);border:1px solid var(--copper);border-radius:16px;padding:30px;max-width:720px;margin:34px auto 60px}
.fis h2{color:var(--gold);text-align:center}
.fisno{text-align:center;font-size:1.8rem;font-weight:800;color:var(--gold);margin:12px 0 4px;letter-spacing:1px}
.fis .ok{text-align:center;color:#86efac;margin-bottom:18px}
.fis table{width:100%;border-collapse:collapse;margin:14px 0}
.fis td{padding:8px 4px;border-bottom:1px dashed var(--line)}
.fis td:last-child{text-align:right}
.bilgi{color:var(--muted);margin:4px 0}
.fisbtn{display:flex;gap:10px;justify-content:center;margin-top:22px;flex-wrap:wrap}
.empty-cart{text-align:center;padding:90px 0}
@media(max-width:860px){.co-layout{grid-template-columns:1fr}.sum{position:static}.two{grid-template-columns:1fr}}
@media print{nav,footer,.fisbtn{display:none}}
"""

CHECKOUT_BODY = """<main class="container" id="kok">
<h1 class="page-title">Ödeme</h1>
<div class="co-layout" id="duzen">
 <form id="odeme" novalidate>
  <div class="panel"><h3>Teslimat Adresi</h3>
   <div class="two">
    <div class="field"><label for="ad">Ad Soyad</label><input id="ad" autocomplete="name"><div class="err" data-for="ad"></div></div>
    <div class="field"><label for="tel">Telefon</label><input id="tel" inputmode="numeric" placeholder="05XX XXX XX XX" autocomplete="tel"><div class="err" data-for="tel"></div></div>
    <div class="field"><label for="il">İl</label><input id="il"><div class="err" data-for="il"></div></div>
    <div class="field"><label for="ilce">İlçe</label><input id="ilce"><div class="err" data-for="ilce"></div></div>
   </div>
   <div class="field"><label for="adres">Açık Adres</label><textarea id="adres" style="min-height:90px"></textarea><div class="err" data-for="adres"></div></div>
  </div>
  <div class="panel"><h3>Ödeme Bilgileri</h3>
   <div class="kart-sahne" id="sahne"><div class="kart-ic">
    <div class="yuz on"><div class="ust"><div class="cip"></div><div class="marka">NordicBrew</div></div>
     <div class="kno" id="vno">•••• •••• •••• ••••</div>
     <div class="alt"><div><small>KART SAHİBİ</small><b id="vad">AD SOYAD</b></div><div><small>SON KULLANMA</small><b id="vskt">AA/YY</b></div></div></div>
    <div class="yuz arka"><div class="bant"></div><div class="cvvkutu" id="vcvv">•••</div>
     <div style="padding:0 22px;color:var(--muted);font-size:.7rem">Güvenlik kodu (CVV) kartın arkasındaki 3 haneli koddur.</div></div>
   </div></div>
   <div class="field"><label for="kno">Kart Numarası</label><input id="kno" inputmode="numeric" placeholder="0000 0000 0000 0000" autocomplete="cc-number"><div class="err" data-for="kno"></div></div>
   <div class="field"><label for="kad">Kart Sahibi</label><input id="kad" autocomplete="cc-name"><div class="err" data-for="kad"></div></div>
   <div class="two">
    <div class="field"><label for="skt">Son Kullanma (AA/YY)</label><input id="skt" inputmode="numeric" placeholder="AA/YY" autocomplete="cc-exp"><div class="err" data-for="skt"></div></div>
    <div class="field"><label for="cvv">CVV</label><input id="cvv" inputmode="numeric" maxlength="3" placeholder="123" autocomplete="cc-csc"><div class="err" data-for="cvv"></div></div>
   </div>
  </div>
  <button type="submit" class="btn btn-primary" style="width:100%;padding:14px;font-size:1.05rem">Siparişi Onayla</button>
 </form>
 <aside class="sum" id="ozet"></aside>
</div></main>"""

CHECKOUT_JS = r"""
var verildi = false;
function kac(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
function $(id) { return document.getElementById(id); }

function ozetCiz() {
  if (verildi) return;
  var s = sepetiGetir();
  if (!s.length) {
    $('kok').innerHTML = '<div class="empty-cart"><h2 class="page-title">Sepetiniz şu an boş</h2><p style="color:var(--muted);margin-bottom:22px">Ödeme yapabilmek için sepetinize ürün ekleyin.</p><a class="btn btn-primary" href="index.html">Alışverişe Dön</a></div>';
    return;
  }
  var h = hesapla();
  $('ozet').innerHTML = '<h3>Sipariş Özeti</h3>' + s.map(function (i) {
    return '<div class="mini"><img src="' + kac(i.gorsel) + '" alt=""><div class="grow">' + kac(i.ad) + '<br><small style="color:var(--muted)">' + i.adet + ' × ' + tl(i.fiyat) + '</small></div><strong>' + tl(i.fiyat * i.adet) + '</strong></div>';
  }).join('') +
  '<div class="row" style="margin-top:10px"><span>Ara Toplam</span><span>' + tl(h.ara) + '</span></div>' +
  (h.indirim > 0 ? '<div class="row disc"><span>İndirim (' + kac(h.kupon) + ')</span><span>-' + tl(h.indirim) + '</span></div>' : '') +
  '<div class="row"><span>Kargo</span><span>' + (h.kargo === 0 ? 'Ücretsiz' : tl(h.kargo)) + '</span></div>' +
  '<div class="row"><span>KDV (%20)</span><span>' + tl(h.kdv) + '</span></div>' +
  '<div class="row total"><span>Genel Toplam</span><span>' + tl(h.toplam) + '</span></div>' +
  '<a href="cart.html" class="btn btn-ghost" style="display:block;text-align:center;margin-top:14px">Sepete Dön</a>';
}

/* ----- sanal kart ----- */
function rakam(v, n) { return String(v).replace(/\D/g, '').slice(0, n); }
$('kno').addEventListener('input', function (e) {
  var d = rakam(e.target.value, 16);
  e.target.value = d.replace(/(.{4})/g, '$1 ').trim();
  var p = (d + '••••••••••••••••').slice(0, 16);
  $('vno').textContent = p.replace(/(.{4})/g, '$1 ').trim();
});
$('kad').addEventListener('input', function (e) { $('vad').textContent = e.target.value.trim().toLocaleUpperCase('tr') || 'AD SOYAD'; });
$('skt').addEventListener('input', function (e) {
  var d = rakam(e.target.value, 4);
  e.target.value = d.length > 2 ? d.slice(0, 2) + '/' + d.slice(2) : d;
  $('vskt').textContent = e.target.value || 'AA/YY';
});
$('cvv').addEventListener('input', function (e) { e.target.value = rakam(e.target.value, 3); $('vcvv').textContent = e.target.value || '•••'; });
$('cvv').addEventListener('focus', function () { $('sahne').classList.add('cevrildi'); });
$('cvv').addEventListener('blur', function () { $('sahne').classList.remove('cevrildi'); });

/* ----- doğrulama ----- */
var kurallar = {
  ad: function (v) { return /^\S+(\s+\S+)+$/.test(v.trim()) && v.trim().length >= 5 ? '' : 'Ad ve soyadınızı girin.'; },
  tel: function (v) { return /^05\d{9}$/.test(v.replace(/\D/g, '')) ? '' : 'Telefon 05XX ile başlayan 11 haneli olmalı.'; },
  il: function (v) { return v.trim().length >= 2 ? '' : 'İl giriniz.'; },
  ilce: function (v) { return v.trim().length >= 2 ? '' : 'İlçe giriniz.'; },
  adres: function (v) { return v.trim().length >= 10 ? '' : 'Açık adres en az 10 karakter olmalı.'; },
  kno: function (v) { return v.replace(/\D/g, '').length === 16 ? '' : 'Kart numarası 16 haneli olmalı.'; },
  kad: function (v) { return v.trim().length >= 3 ? '' : 'Kart sahibinin adını girin.'; },
  skt: function (v) {
    var m = /^(\d{2})\/(\d{2})$/.exec(v);
    if (!m) return 'AA/YY biçiminde girin.';
    var ay = +m[1], yil = 2000 + +m[2], now = new Date();
    if (ay < 1 || ay > 12) return 'Geçersiz ay.';
    if (yil * 12 + ay < now.getFullYear() * 12 + now.getMonth() + 1) return 'Kartın süresi dolmuş.';
    return '';
  },
  cvv: function (v) { return /^\d{3}$/.test(v) ? '' : 'CVV 3 haneli olmalı.'; }
};
function kontrol(n) {
  var el = $(n), msg = kurallar[n](el.value);
  document.querySelector('[data-for="' + n + '"]').textContent = msg;
  el.classList.toggle('invalid', !!msg);
  return !msg;
}
Object.keys(kurallar).forEach(function (n) { $(n).addEventListener('blur', function () { kontrol(n); }); $(n).addEventListener('input', function () { if ($(n).classList.contains('invalid')) kontrol(n); }); });

/* ----- sipariş onayı ----- */
$('odeme').addEventListener('submit', function (e) {
  e.preventDefault();
  var sonuc = Object.keys(kurallar).map(function (n) { return [n, kontrol(n)]; });
  var hatali = sonuc.filter(function (r) { return !r[1]; })[0];
  if (hatali) { $(hatali[0]).focus(); bildirim('Lütfen formdaki hataları düzeltin.', 'hata'); return; }
  var s = sepetiGetir(), h = hesapla();
  if (!s.length) { bildirim('Sepetiniz boş.', 'hata'); return; }
  var no = '#SP-2026-' + (Math.floor(Math.random() * 9000) + 1000);
  var adres = { ad: $('ad').value.trim(), tel: $('tel').value.trim(), il: $('il').value.trim(), ilce: $('ilce').value.trim(), adres: $('adres').value.trim() };
  var son4 = rakam($('kno').value, 16).slice(-4);
  verildi = true;
  sepetiTemizle();
  $('kok').innerHTML = '<section class="fis"><h2>Siparişiniz Alındı ☕</h2><div class="fisno">' + no + '</div>' +
    '<div class="ok">Teşekkürler! Siparişiniz hazırlanıyor, takip için sipariş numaranızı saklayın.</div>' +
    '<p class="bilgi"><strong>Tarih:</strong> ' + new Date().toLocaleString('tr-TR') + '</p>' +
    '<p class="bilgi"><strong>Teslimat:</strong> ' + kac(adres.ad) + ' · ' + kac(adres.tel) + '<br>' + kac(adres.adres) + ', ' + kac(adres.ilce) + ' / ' + kac(adres.il) + '</p>' +
    '<p class="bilgi"><strong>Ödeme:</strong> **** **** **** ' + son4 + '</p>' +
    '<table>' + s.map(function (i) { return '<tr><td>' + kac(i.ad) + ' × ' + i.adet + '</td><td>' + tl(i.fiyat * i.adet) + '</td></tr>'; }).join('') + '</table>' +
    '<div class="row"><span>Ara Toplam</span><span>' + tl(h.ara) + '</span></div>' +
    (h.indirim > 0 ? '<div class="row disc"><span>İndirim (' + kac(h.kupon) + ')</span><span>-' + tl(h.indirim) + '</span></div>' : '') +
    '<div class="row"><span>Kargo</span><span>' + (h.kargo === 0 ? 'Ücretsiz' : tl(h.kargo)) + '</span></div>' +
    '<div class="row"><span>KDV (%20)</span><span>' + tl(h.kdv) + '</span></div>' +
    '<div class="row total"><span>Genel Toplam</span><span>' + tl(h.toplam) + '</span></div>' +
    '<div class="fisbtn"><a class="btn btn-primary" href="index.html">Alışverişe Dön</a><button class="btn btn-ghost" onclick="window.print()">Fişi Yazdır</button></div></section>';
  window.scrollTo({ top: 0, behavior: 'smooth' });
});
document.addEventListener('sepetDegisti', ozetCiz);
ozetCiz();
"""


def render_page(title, css, extra, nav, body, footer, js):
    return (PAGE_HEAD + body + PAGE_TAIL).replace("__TITLE__", title).replace("__CSS__", css) \
        .replace("__EXTRA__", extra).replace("__NAV__", nav).replace("__FOOTER__", footer).replace("__JS__", js)


def fallback_files(css, nav, footer):
    return {
        "app.js": APP_JS,
        "cart.html": render_page("Sepetim — NordicBrew", css, CART_EXTRA, nav, CART_BODY, footer, CART_JS),
        "checkout.html": render_page("Ödeme — NordicBrew", css, CHECKOUT_EXTRA, nav, CHECKOUT_BODY, footer, CHECKOUT_JS),
    }


REQUIRED = {
    "app.js": ["eticaret_sepet", "sepeteEkle", "adetDegistir", "urunuSil", "sepetiTemizle", "sepet-sayac",
               "OGRENCI20", "HOSGELDIN100", "hesapla", "kuponUygula"],
    "cart.html": ["app.js", "Sepetiniz şu an boş", "Alışverişe Dön", "checkout.html", "Ödemeye Geç", "sepet-sayac"],
    "checkout.html": ["app.js", "SP-2026", "rotateY", "Siparişi Onayla", "sepetiTemizle", "sepet-sayac"],
}


def output_ok(name, text):
    return bool(text) and all(m in text for m in REQUIRED[name])


# --------------------------------------------------------------------------
# onceki sayfalari app.js'e bagla
# --------------------------------------------------------------------------
def patch_page(html):
    # 1) eski satir ici sepet kodunu (nordicbrew_cart) kaldir; fmt/esc yardimcilari kalir
    html = re.sub(r"const CART_KEY='nordicbrew_cart';.*?(?=const fmt=)", "", html, flags=re.S)
    # 2) cagrilari sepeteEkle()'ye cevir (tanimlar degil)
    html = re.sub(r"(?<!function )\baddToCart\(", "sepeteEkle(", html)
    # 3) sepet linki cart.html'e gitsin
    def fix_link(m):
        tag = m.group(0)
        return re.sub(r'href="[^"]*"', 'href="cart.html"', tag, count=1) if "href=" in tag else tag
    html = re.sub(r'<a\b[^>]*>(?=(?:(?!</a>).)*?id="sepet-sayac")', fix_link, html, flags=re.S)
    # 4) app.js etiketi (ilk <script>'ten once; yoksa </body> oncesi)
    if 'src="app.js"' not in html:
        tag = '<script src="app.js"></script>\n'
        i = html.find("<script")
        html = html[:i] + tag + html[i:] if i != -1 else html.replace("</body>", tag + "</body>")
    return html


def check_page(name, html):
    ok_tag = 'src="app.js"' in html
    ok_link = bool(re.search(r'href="cart\.html"[^>]*>(?:(?!</a>).)*id="sepet-sayac"', html, re.S))
    ok_call = "sepeteEkle(" in html if name != "contact.html" else True
    return ok_tag, ok_link, ok_call


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="NordicBrew 2. adım: sepet, kupon ve ödeme")
    ap.add_argument("--offline", action="store_true", help="Gemini'yi atla, yerleşik şablonları kullan")
    ap.add_argument("--dir", default=BASE, help="Proje klasörü (varsayılan: betiğin klasörü)")
    args = ap.parse_args()
    root = args.dir

    load_env(os.path.join(root, ".env"))
    idx_path = os.path.join(root, "index.html")
    if not os.path.isfile(idx_path):
        sys.exit("[X] index.html bulunamadı. Önce 1. adımı (eticaret_adim1.py) çalıştırın.")

    # önce mevcut sayfaları yamala (navbar bağlamı da yamalı halinden alınır)
    pages = {}
    for name in ("index.html", "product.html", "contact.html"):
        p = os.path.join(root, name)
        if os.path.isfile(p):
            pages[name] = patch_page(read(p))
        else:
            print(f"[!] {name} bulunamadı, atlanıyor.")
    css, nav, footer = extract_shell(pages["index.html"])

    sections, source = {}, "yerleşik şablon"
    if not args.offline:
        context = ("Sen kıdemli bir front-end geliştiricisin. Mevcut NordicBrew sitesinin ortak tasarımı aşağıdadır; "
                   "yeni sayfalarda BİREBİR aynı <style>, <nav> ve <footer> yapısını kullan.\n\n"
                   "<style>\n" + css + "\n</style>\n\nNAVBAR:\n" + nav + "\n\nFOOTER:\n" + footer)
        last = None
        for m in [MODEL] + FALLBACK_MODELS:
            try:
                print(f"[+] Gemini isteği gönderiliyor ({m}, temperature={TEMPERATURE}, max_output_tokens={MAX_OUTPUT_TOKENS})...")
                sections = split_sections(call_gemini(context, m))
                source = f"Gemini ({m})"
                break
            except Exception as e:
                last = e
                if "404" in str(e) or "NOT_FOUND" in str(e):
                    print(f"[!] {m} kullanılamıyor (404), sıradaki model deneniyor...")
                    continue
                break
        if source == "yerleşik şablon":
            print(f"[!] Gemini kullanılamadı: {str(last)[:300]}\n[!] Yerleşik şablonlarla devam ediliyor.")

    fb = fallback_files(css, nav, footer)
    mapping = {"app.js": SEPARATORS[0], "cart.html": SEPARATORS[1], "checkout.html": SEPARATORS[2]}
    used = {}
    for fname, sep in mapping.items():
        text = sections.get(sep, "")
        if text and output_ok(fname, text):
            used[fname] = "Gemini"
        else:
            if text:
                print(f"[!] {fname}: Gemini çıktısı gereksinimleri karşılamıyor, yerleşik şablon kullanıldı.")
            text, used[fname] = fb[fname], "yerleşik"
        if fname.endswith(".html"):
            text = patch_page(text) if 'src="app.js"' not in text else text
        write(os.path.join(root, fname), text)

    for name, html in pages.items():
        write(os.path.join(root, name), html)

    gi = os.path.join(root, ".gitignore")
    if not os.path.isfile(gi):
        write(gi, ".env\n__pycache__/\n")

    print(f"\n[✓] Kaynak: {source}")
    for f, u in used.items():
        print(f"    {f:14s} ← {u}")
    for name, html in pages.items():
        t, l, c = check_page(name, html)
        print(f"    {name:14s} app.js: {'✓' if t else '✗'} | sepet→cart.html: {'✓' if l else '✗'} | sepeteEkle: {'✓' if c else '✗'}")
    print("[✓] Üretilen: app.js, cart.html, checkout.html (+ 3 sayfa güncellendi)")
    print("[i] Önizleme: python -m http.server 8000  →  http://localhost:8000")


if __name__ == "__main__":
    main()
