"""Para hareketlerinin PostgreSQL satır kilidiyle (SELECT ... FOR UPDATE) eşzamanlı doğruluğu.

`TEST_POSTGRES_URL` (ör. postgresql+psycopg://postgres:postgres@localhost:5432/postgres) tanımlıysa çalışır; CI'da
PostgreSQL servisiyle tanımlıdır. Her test kendine ait geçici bir veritabanı açıp siler; var olan verilere dokunmaz.
Servisler ayrı `PortfolioService` örnekleriyle (ayrı süreçler gibi) çalışır: koruma süreç içi kilitten gelemez."""
import os
import threading
import time
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from backend.services.portfolio_db import PortfolioError, PortfolioService, User
from backend.tests.test_api import PW
from backend.tests.test_zero_trust import PRICES, run_parallel

ADMIN_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="TEST_POSTGRES_URL tanımlı değil (PostgreSQL gerekir)")
RATE = 34


@pytest.fixture
def services():
    """Aynı veritabanına bağlı iki bağımsız servis örneği."""
    name = f"kilit_testi_{uuid.uuid4().hex[:12]}"
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    pair = []
    try:
        for _ in range(2):
            pair.append(PortfolioService(url, lambda s: PRICES[s], lambda: float(RATE)))
        yield pair
    finally:
        for svc in pair:
            svc.engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def balances(svc, uid: int) -> dict[str, float]:
    return svc.get_portfolio(uid)["user"]["balances"]


def test_postgresql_uses_row_locks_not_process_lock(services):
    assert all(s.engine.dialect.name == "postgresql" and s._write_lock is None for s in services)


def test_money_movement_waits_for_row_lock_and_rereads_balance(services):
    """Belirlenimci: satır kilitliyken alım bekler; kilit bırakılınca eski değil güncel bakiyeyi görür."""
    svc, other = services
    uid = svc.create_user("kilit_bekler", password=PW)["id"]
    outcome: list = []

    def buy():
        try:
            outcome.append(other.buy(uid, "THYAO.IS", amount=10_000))
        except PortfolioError as exc:
            outcome.append(exc)

    worker = threading.Thread(target=buy)
    with svc.SessionLocal.begin() as holder:
        user = holder.execute(select(User).where(User.id == uid).with_for_update()).scalar_one()
        user.try_balance = Decimal(0)
        holder.flush()
        worker.start()
        deadline = time.monotonic() + 10
        waiting = 0
        while not waiting and time.monotonic() < deadline:
            with svc.engine.connect() as conn:
                waiting = conn.execute(text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                    " AND wait_event_type = 'Lock' AND query ILIKE '%FOR UPDATE%'")).scalar_one()
            time.sleep(0.02)
        assert waiting == 1 and outcome == []
    worker.join(timeout=10)
    assert len(outcome) == 1 and isinstance(outcome[0], PortfolioError)
    assert "Yetersiz TRY bakiyesi" in outcome[0].message
    assert svc.get_portfolio(uid)["holdings"] == []


def test_parallel_buys_across_instances_cannot_overdraw(services):
    uid = services[0].create_user("pg_alis", password=PW)["id"]
    ok, errors = run_parallel(lambda i: services[i % 2].buy(uid, "THYAO.IS", amount=10_000))
    portfolio = services[0].get_portfolio(uid)
    assert len(ok) == 10 and len(errors) == 10 and all("Yetersiz TRY bakiyesi" in e.message for e in errors)
    assert portfolio["user"]["balances"]["TRY"] == 0 and portfolio["holdings"][0]["quantity"] == 1000
    assert len(services[0].transactions(uid, 100)) == 10


def test_parallel_fx_swaps_across_instances_cannot_double_spend(services):
    uid = services[0].create_user("pg_takas", password=PW)["id"]
    ok, errors = run_parallel(lambda i: services[i % 2].fx_swap(uid, "USD", 1_000))
    assert len(ok) == 10 and len(errors) == 10
    assert balances(services[0], uid) == {"TRY": 100_000 + 10_000 * RATE, "USD": 0}


def test_parallel_sells_cannot_exceed_position(services):
    uid = services[0].create_user("pg_satis", password=PW)["id"]
    services[0].buy(uid, "THYAO.IS", quantity=100)
    ok, errors = run_parallel(lambda i: services[i % 2].sell(uid, "THYAO.IS", quantity=25))
    assert len(ok) == 4 and all("Yetersiz lot" in e.message or "bulunmuyor" in e.message for e in errors)
    assert balances(services[0], uid)["TRY"] == 100_000 and services[0].get_portfolio(uid)["holdings"] == []


def test_mixed_operations_keep_ledger_consistent(services):
    uid = services[0].create_user("pg_karma", password=PW)["id"]
    ops = [lambda s: s.buy(uid, "THYAO.IS", amount=15_000), lambda s: s.fx_swap(uid, "TRY", 15_000)]
    ok, _ = run_parallel(lambda i: ops[i % 2](services[(i // 2) % 2]))
    spent = sum(Decimal(str(t["amount"])) for t in services[0].transactions(uid, 100) if t["currency"] == "TRY")
    final_try = Decimal(str(balances(services[0], uid)["TRY"]))
    assert len(ok) == 6 and final_try >= 0 and final_try + spent == Decimal("100000")


def test_mutual_copies_do_not_deadlock(services):
    """İki kullanıcı aynı anda birbirini kopyalar: kilitler sabit sırada (küçük id önce) alındığı için kilitlenme olmaz."""
    a = services[0].create_user("pg_kopya_a", password=PW)["id"]
    b = services[0].create_user("pg_kopya_b", password=PW)["id"]
    services[0].buy(a, "THYAO.IS", quantity=100)
    services[0].buy(b, "NVDA", quantity=10)
    # Kilitlenmede sürücü hatası (DeadlockDetected) PortfolioError olmadığı için testi doğrudan düşürür
    ok, _ = run_parallel(lambda i: services[i % 2].copy_portfolio(*((a, b) if i % 2 else (b, a))), n=10)
    assert ok
    for uid in (a, b):
        portfolio = services[0].get_portfolio(uid)
        assert min(portfolio["user"]["balances"].values()) >= 0
        assert portfolio["totals"]["equity_try"] == pytest.approx(100_000 + 10_000 * RATE, abs=1)
