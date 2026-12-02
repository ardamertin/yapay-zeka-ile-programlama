/* NordicBrew - Ortak Sepet & Durum Motoru (eticaret_sepet) */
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
