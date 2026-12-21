"""Stale-while-revalidate (SWR) bellek önbelleği ve arka plan görev havuzu.

- Taze kayıt  → anında döner.
- Bayat kayıt → anında (eski hâliyle) döner, yenileme arka planda bir kez tetiklenir.
- Kayıt yok   → hesaplanır; aynı anahtarı isteyen eşzamanlı çağrılar tek hesaplamayı bekler (single-flight).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable, Hashable

logger = logging.getLogger(__name__)

_background = ThreadPoolExecutor(max_workers=6, thread_name_prefix="arka-plan")
# Zaman aşımlı dış çağrılar ayrı havuzda koşar: arka plan işçileri bunları beklerken kilitlenme (deadlock) oluşmaz.
_io = ThreadPoolExecutor(max_workers=16, thread_name_prefix="dis-cagri")
_pending: set[Future] = set()
_pending_lock = threading.Lock()


def submit_background(fn: Callable[..., Any], *args: Any) -> Future:
    """Arka plan görevi başlatır; hata isteği etkilemez, yalnızca günlüğe yazılır."""
    def run() -> Any:
        try:
            return fn(*args)
        except Exception as exc:  # pragma: no cover - günlük
            logger.info("Arka plan görevi başarısız (%s): %s", getattr(fn, "__name__", fn), exc)
            return None

    future = _background.submit(run)
    with _pending_lock:
        _pending.add(future)
    future.add_done_callback(lambda f: _discard(f))
    return future


def _discard(future: Future) -> None:
    with _pending_lock:
        _pending.discard(future)


def drain_background(timeout: float = 10.0) -> None:
    """Bekleyen arka plan görevlerinin bitmesini bekler (testler ve kapanış için)."""
    deadline = time.monotonic() + timeout
    while True:
        with _pending_lock:
            futures = list(_pending)
        if not futures or time.monotonic() > deadline:
            return
        for f in futures:
            try:
                f.result(timeout=max(0.0, deadline - time.monotonic()))
            except (FutureTimeout, Exception):
                pass


def submit_io(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Future:
    """Dış ağ çağrısını ayrı havuzda başlatır (sonucu zaman aşımıyla beklemek çağıranın işidir)."""
    return _io.submit(fn, *args, **kwargs)


def call_with_timeout(fn: Callable[..., Any], timeout: float, *args: Any, **kwargs: Any) -> Any:
    """Dış ağ çağrısını en fazla `timeout` saniye bekler; aşılırsa TimeoutError yükseltir.
    (Çağrı arka planda bitebilir ama istek onu beklemez.)"""
    future = _io.submit(fn, *args, **kwargs)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout:
        raise TimeoutError(f"Dış kaynak {timeout:g} sn içinde yanıt vermedi.") from None


class SWRCache:
    def __init__(self, ttl: float, max_stale: float | None = None, maxsize: int = 1024, name: str = "önbellek"):
        self.ttl = ttl
        self.max_stale = max_stale if max_stale is not None else max(ttl * 24, 3600)
        self.maxsize = maxsize
        self.name = name
        self._data: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._inflight: dict[Hashable, Future] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ temel işlemler
    def peek(self, key: Hashable, allow_stale: bool = True) -> Any | None:
        with self._lock:
            entry = self._data.get(key)
        if entry is None:
            return None
        age = time.monotonic() - entry[0]
        if age < self.ttl or (allow_stale and age < self.max_stale):
            return entry[1]
        return None

    def is_fresh(self, key: Hashable) -> bool:
        with self._lock:
            entry = self._data.get(key)
        return entry is not None and time.monotonic() - entry[0] < self.ttl

    def set(self, key: Hashable, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._inflight.clear()

    def __len__(self) -> int:
        return len(self._data)

    # ------------------------------------------------------------------ SWR
    def get(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        with self._lock:
            entry = self._data.get(key)
        if entry is not None:
            age = time.monotonic() - entry[0]
            if age < self.ttl:
                return entry[1]
            if age < self.max_stale:
                self.refresh_in_background(key, compute)
                return entry[1]
        return self._compute_once(key, compute)

    def refresh_in_background(self, key: Hashable, compute: Callable[[], Any]) -> None:
        with self._lock:
            if key in self._inflight:
                return
            future: Future = Future()
            self._inflight[key] = future
        submit_background(self._run, key, compute, future)

    def _compute_once(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        with self._lock:
            future = self._inflight.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[key] = future
        if not owner:
            return future.result()
        return self._run(key, compute, future)

    def _run(self, key: Hashable, compute: Callable[[], Any], future: Future) -> Any:
        try:
            value = compute()
        except BaseException as exc:
            with self._lock:
                self._inflight.pop(key, None)
            future.set_exception(exc)
            raise
        self.set(key, value)
        with self._lock:
            self._inflight.pop(key, None)
        future.set_result(value)
        return value


class FailureBackoff:
    """Başarısız dış çağrıları anahtar bazında kısa süre hatırlar (negatif önbellek + geri çekilme).

    - "not_found": ilk kayıt `not_found_first_ttl`, süre bitince yine "yok" ise `not_found_ttl`.
    - "rate_limit": art arda her 429'da süre ikiye katlanır (`base`, 2×`base`, … en çok `max_delay`).
    - diğerleri (zaman aşımı / ağ): `base` süre.
    Başarılı çağrı (`reset`) kaydı ve sayaçları siler. Kayıtlar yalnızca bellektedir; `record()` süresi dolan
    kayıtları ve eskimiş sayaçları budar, toplamı `max_entries` ile sınırlar (önce en erken biten kayıt atılır).
    """

    def __init__(self, base: float, max_delay: float, not_found_ttl: float, not_found_first_ttl: float | None = None,
                 max_entries: int = 2000, clock: Callable[[], float] = time.monotonic):
        self.base = max(0.0, base)
        self.max_delay = max(self.base, max_delay)
        self.not_found_ttl = max(0.0, not_found_ttl)
        self.not_found_first_ttl = self.not_found_ttl if not_found_first_ttl is None else max(0.0, not_found_first_ttl)
        self.max_entries = max(1, max_entries)
        # Sayaç, kayıt bittikten sonra da bu kadar süre hatırlanır (ardışık 429 / ikinci "yok" tespiti için)
        self.streak_memory = 2 * max(self.max_delay, self.not_found_ttl, self.not_found_first_ttl)
        self._clock = clock
        self._entries: dict[Hashable, tuple[str, float]] = {}  # anahtar → (tür, bitiş zamanı)
        self._streaks: dict[tuple[Hashable, str], tuple[int, float]] = {}  # (anahtar, tür) → (sayı, son kayıt)
        self._lock = threading.Lock()

    def record(self, key: Hashable, kind: str) -> float:
        """Hatayı kaydeder ve bu anahtar için bekleme süresini (sn) döner."""
        with self._lock:
            now = self._clock()
            self._prune(now)
            count = 1
            if kind in ("rate_limit", "not_found"):
                previous = self._streaks.pop((key, kind), None)
                count = previous[0] + 1 if previous else 1
                self._streaks[(key, kind)] = (count, now)
            if kind == "not_found":
                delay = self.not_found_first_ttl if count == 1 else self.not_found_ttl
            elif kind == "rate_limit":
                delay = min(self.base * (2 ** (count - 1)), self.max_delay)
            else:
                delay = self.base
            self._entries.pop(key, None)
            self._entries[key] = (kind, now + delay)
            self._cap()
            return delay

    def _prune(self, now: float) -> None:
        for key in [k for k, (_, until) in self._entries.items() if until <= now]:
            del self._entries[key]
        for skey in [k for k, (_, last) in self._streaks.items() if last + self.streak_memory <= now]:
            del self._streaks[skey]

    def _cap(self) -> None:
        if len(self._entries) > self.max_entries:
            for key in sorted(self._entries, key=lambda k: self._entries[k][1])[:len(self._entries) - self.max_entries]:
                del self._entries[key]
        if len(self._streaks) > self.max_entries:  # sözlük ekleme sırası = son kayıt sırası
            for skey in list(self._streaks)[:len(self._streaks) - self.max_entries]:
                del self._streaks[skey]

    def active(self, key: Hashable) -> tuple[str, float] | None:
        """Bekleme sürüyorsa (tür, kalan sn), yoksa None."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            remaining = entry[1] - self._clock()
            if remaining <= 0:
                del self._entries[key]
                return None
            return entry[0], remaining

    def reset(self, key: Hashable) -> None:
        with self._lock:
            self._entries.pop(key, None)
            for skey in [k for k in self._streaks if k[0] == key]:
                del self._streaks[skey]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._streaks.clear()

    def __len__(self) -> int:
        return len(self._entries)
