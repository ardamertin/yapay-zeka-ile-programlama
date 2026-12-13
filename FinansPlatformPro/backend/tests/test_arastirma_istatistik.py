"""Araştırma istatistikleri — saf fonksiyonlar, ağsız."""
from __future__ import annotations

import numpy as np
import pytest

from scripts.arastirma_istatistik import (
    bootstrap_median_excess_ci, bootstrap_pooled_mean_ci, ci_verdict, excess_return_pct, sign_test_p,
)


def test_sign_test_p():
    assert sign_test_p(5, 10) == pytest.approx(1.0)
    assert sign_test_p(10, 10) == pytest.approx(2 / 1024)
    assert sign_test_p(0, 0) == 1.0


def test_excess_return_pct():
    s = np.array([0.10, 0.10])  # %21
    b = np.array([0.0, 0.10])   # %10
    assert excess_return_pct(s, b) == pytest.approx(11.0)


def test_bootstrap_ayni_seedle_tekrarlanabilir_ve_nokta_medyandir():
    rng = np.random.default_rng(0)
    pairs = [(rng.normal(0.001, 0.01, 250), rng.normal(0.0, 0.01, 250)) for _ in range(8)]
    a = bootstrap_median_excess_ci(pairs, n_boot=300, seed=7)
    b = bootstrap_median_excess_ci(pairs, n_boot=300, seed=7)
    assert a == b
    assert a[0] == pytest.approx(np.median([excess_return_pct(s, x) for s, x in pairs]))
    assert a[1] <= a[2]


def test_bootstrap_belirgin_ustunlukte_guven_araligi_sifiri_disarida_birakir():
    rng = np.random.default_rng(1)
    pairs = []
    for _ in range(12):
        bench = rng.normal(0.0, 0.01, 300)
        pairs.append((bench + 0.002, bench))  # her gün +0,2 puan: açık fark
    point, lo, hi = bootstrap_median_excess_ci(pairs, n_boot=500)
    assert lo > 0 and point > 0
    assert ci_verdict((point, lo, hi)) == "al-tut'u geçti"


def test_bootstrap_fark_yokken_guven_araligi_sifiri_icerir():
    rng = np.random.default_rng(2)
    pairs = [(rng.normal(0, 0.02, 300), rng.normal(0, 0.02, 300)) for _ in range(10)]
    ci = bootstrap_median_excess_ci(pairs, n_boot=500)
    assert ci[1] < 0 < ci[2]
    assert ci_verdict(ci) == "ayırt edilemez"


def test_bootstrap_farkli_uzunluktaki_varliklari_kabul_eder_ve_esit_olmayan_cifti_reddeder():
    rng = np.random.default_rng(3)
    pairs = [(rng.normal(0, 0.01, 250), rng.normal(0, 0.01, 250)), (rng.normal(0, 0.01, 365), rng.normal(0, 0.01, 365))]
    assert bootstrap_median_excess_ci(pairs, n_boot=100) is not None
    with pytest.raises(ValueError):
        bootstrap_median_excess_ci([(np.zeros(10), np.zeros(9))], n_boot=10)


def test_bootstrap_bos_girdide_none():
    assert bootstrap_median_excess_ci([]) is None
    assert bootstrap_pooled_mean_ci([]) is None


def test_havuzlanmis_ortalama_ve_guven_araligi():
    rng = np.random.default_rng(4)
    hits = [(rng.random(400) < 0.5).astype(float) for _ in range(10)]
    point, lo, hi = bootstrap_pooled_mean_ci(hits, n_boot=500)
    assert point == pytest.approx(np.concatenate(hits).mean())
    assert lo < 0.5 < hi
    assert ci_verdict((point, lo, hi), reference=0.5) == "ayırt edilemez"


def test_havuzlanmis_ortalama_belirgin_isabette_yuzde_elliyi_disarida_birakir():
    rng = np.random.default_rng(5)
    hits = [(rng.random(400) < 0.7).astype(float) for _ in range(10)]
    ci = bootstrap_pooled_mean_ci(hits, n_boot=500)
    assert ci_verdict(ci, reference=0.5, above="üstün", below="altında") == "üstün"


def test_ci_verdict_yon():
    assert ci_verdict((-5.0, -8.0, -1.0)) == "al-tut'un gerisinde"
    assert ci_verdict(None) == "veri yok"
