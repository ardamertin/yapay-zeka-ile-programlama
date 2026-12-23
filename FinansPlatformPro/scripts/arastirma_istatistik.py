"""Araştırma betiklerinin ortak, saf istatistik fonksiyonları (ağa ve veritabanına dokunmaz).

Bootstrap tasarımı (varlıklar arası bağımlılığı hesaba katar):
- Her tekrarda varlıklar iadeli yeniden örneklenir.
- Zaman, `n_blocks` adet ardışık bloğa bölünmüş kabul edilir; her tekrarda blok başlangıçları dönem içindeki
  KESİR (0–1) olarak bir kez çekilir ve TÜM varlıklarda aynı kesirler kullanılır. Böylece aynı takvim
  dönemine düşen varlıklar birlikte örneklenir (ortak piyasa şokları ayrışmaz), blok içi otokorelasyon korunur.
- Varlıkların mum sayıları farklı olabilir (kripto 7/24); blok boyu her varlıkta kendi uzunluğuna göre ölçeklenir.
"""
from __future__ import annotations

import math

import numpy as np

DEFAULT_BOOTSTRAP = 2000
DEFAULT_BLOCKS = 24  # 2 yıllık dönemde ~1 aylık bloklar
DEFAULT_SEED = 42


def sign_test_p(wins: int, n: int) -> float:
    """İki yönlü işaret testi p-değeri (H0: başarı olasılığı %50)."""
    if n == 0:
        return 1.0
    k = min(wins, n - wins)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _block_sums(cum: np.ndarray, starts_frac: np.ndarray, n_blocks: int) -> np.ndarray:
    """`cum` = [0, x0, x0+x1, ...] kümülatif toplam; her tekrar için seçilen blokların toplamını döner."""
    m = len(cum) - 1
    length = max(1, round(m / n_blocks))
    length = min(length, m)
    starts = np.floor(starts_frac * (m - length + 1)).astype(int)
    return (cum[starts + length] - cum[starts]).sum(axis=1)


def _shared_draws(n_assets: int, n_boot: int, n_blocks: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    starts_frac = rng.random((n_boot, n_blocks))
    asset_idx = rng.integers(0, n_assets, size=(n_boot, n_assets))
    return starts_frac, asset_idx


def excess_return_pct(strategy_returns: np.ndarray, benchmark_returns: np.ndarray) -> float:
    """Günlük basit getirilerden: (strateji toplam getirisi − karşılaştırma toplam getirisi) × 100 (puan)."""
    return float((np.prod(1 + strategy_returns) - np.prod(1 + benchmark_returns)) * 100)


def bootstrap_median_excess_ci(
    pairs: list[tuple[np.ndarray, np.ndarray]],
    n_boot: int = DEFAULT_BOOTSTRAP,
    n_blocks: int = DEFAULT_BLOCKS,
    seed: int = DEFAULT_SEED,
    level: float = 0.95,
) -> tuple[float, float, float] | None:
    """Varlıklar arası medyan fazla getirinin (puan) nokta tahmini ve yüzdelik bootstrap güven aralığı.

    `pairs`: her varlık için (strateji günlük getirileri, al-tut günlük getirileri); iki dizi aynı uzunlukta.
    Dönüş: (nokta, alt, üst) ya da veri yoksa None.
    """
    pairs = [(np.asarray(s, float), np.asarray(b, float)) for s, b in pairs if len(s) > 0]
    if not pairs:
        return None
    point = float(np.median([excess_return_pct(s, b) for s, b in pairs]))
    starts_frac, asset_idx = _shared_draws(len(pairs), n_boot, n_blocks, seed)
    per_asset = np.empty((len(pairs), n_boot))
    for a, (s, b) in enumerate(pairs):
        if len(s) != len(b):
            raise ValueError("Strateji ve al-tut getiri dizileri aynı uzunlukta olmalıdır.")
        cum_s = np.concatenate([[0.0], np.cumsum(np.log1p(s))])
        cum_b = np.concatenate([[0.0], np.cumsum(np.log1p(b))])
        per_asset[a] = (np.exp(_block_sums(cum_s, starts_frac, n_blocks)) - np.exp(_block_sums(cum_b, starts_frac, n_blocks))) * 100
    medians = np.median(per_asset[asset_idx.T, np.arange(n_boot)], axis=0)
    tail = (1 - level) / 2 * 100
    lo, hi = np.percentile(medians, [tail, 100 - tail])
    return point, float(lo), float(hi)


def bootstrap_pooled_mean_ci(
    samples: list[np.ndarray],
    n_boot: int = DEFAULT_BOOTSTRAP,
    n_blocks: int = DEFAULT_BLOCKS,
    seed: int = DEFAULT_SEED,
    level: float = 0.95,
) -> tuple[float, float, float] | None:
    """Varlık başına zaman sıralı gözlemlerin (ör. isabet 0/1, ertesi gün getirisi) havuzlanmış ortalaması
    ve aynı varlık + ortak zaman bloğu bootstrap'ıyla güven aralığı. Dönüş: (nokta, alt, üst) ya da None."""
    samples = [np.asarray(x, float) for x in samples if len(x) > 0]
    if not samples:
        return None
    point = float(np.concatenate(samples).mean())
    starts_frac, asset_idx = _shared_draws(len(samples), n_boot, n_blocks, seed)
    sums = np.empty((len(samples), n_boot))
    counts = np.empty((len(samples), n_boot))
    for a, x in enumerate(samples):
        sums[a] = _block_sums(np.concatenate([[0.0], np.cumsum(x)]), starts_frac, n_blocks)
        counts[a] = _block_sums(np.arange(len(x) + 1, dtype=float), starts_frac, n_blocks)
    cols = np.arange(n_boot)
    means = sums[asset_idx.T, cols].sum(axis=0) / counts[asset_idx.T, cols].sum(axis=0)
    tail = (1 - level) / 2 * 100
    lo, hi = np.percentile(means, [tail, 100 - tail])
    return point, float(lo), float(hi)


def ci_verdict(ci: tuple[float, float, float] | None, reference: float = 0.0,
               above: str = "al-tut'u geçti", below: str = "al-tut'un gerisinde") -> str:
    """Güven aralığı referansı (varsayılan 0) içeriyorsa "ayırt edilemez"; aksi halde yönü söyler."""
    if ci is None:
        return "veri yok"
    _, lo, hi = ci
    if lo <= reference <= hi:
        return "ayırt edilemez"
    return above if lo > reference else below
