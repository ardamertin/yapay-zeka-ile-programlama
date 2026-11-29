"""
execution/paper_trader.py
SQLite (`data/portfolio.db`) destekli, çok kullanıcılı ve çift cüzdanlı (TL + USD) sanal portföy
ve otonom al-sat motoru.

- `users` tablosu: her yeni kullanıcı 100.000 TL + 10.000 USD ile açılır.
- Para birimi duyarlı işlem: `.IS`, `GRAM-ALTIN` ve TRY kotasyonlu varlıklar `tl_balance`,
  ABD / küresel / kripto varlıklar `usd_balance` üzerinden yürür (bkz. core.global_assets).
  EUR/GBP/JPY kotasyonlu endeksler işlem anında USD'ye çevrilir.
- `convert_currency`: anlık USDTRY=X kuruyla, %0,2 makas dahil TL ↔ USD çevrimi (`fx_transactions`).
- `get_leaderboard`: tüm kullanıcıların net varlığı (TL + USD × kur + açık pozisyonlar) sıralaması.

Karar döngüsü (`run_cycle`):
  1) Açık pozisyonda Stop-Loss (%3) / Take-Profit (%7) kontrolü
  2) Isolation Forest son günü anomali olarak işaretlediyse yeni alım BLOKLANIR
  3) Hibrit AI beklenen getirisi + Monte Carlo VaR → pozisyon büyüklüğü (ilgili cüzdanın özsermayesi)
  4) Açık pozisyonda hibrit beklenti negatife dönerse AI satış sinyaliyle çıkış
Tüm işlemler (`trades`), kararlar (`decisions`) ve döviz çevrimleri (`fx_transactions`) kaydedilir.
"""
from __future__ import annotations

import logging
import math
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterator

import numpy as np
import pandas as pd

from core.global_assets import get_last_price, get_live_usdtry, quote_to_wallet_factor, wallet_currency
from core.position_sizing import (
    DEFAULT_MAX_FRACTION,
    DEFAULT_RISK_BUDGET,
    compute_position_fraction,
)

if TYPE_CHECKING:  # döngüsel import olmadan tip ipucu
    from execution.broker_adapter import BaseBrokerAdapter

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "portfolio.db"
DEFAULT_USER = "default"
INITIAL_TL = 100_000.0
INITIAL_USD = 10_000.0
INITIAL_CASH = INITIAL_TL            # geriye dönük uyumluluk
FX_SPREAD = 0.002                    # %0,2 döviz makası/komisyonu
CURRENCIES = ("TRY", "USD")
_BALANCE_COL = {"TRY": "tl_balance", "USD": "usd_balance"}
_USERNAME_RE = re.compile(r"^[\w.\-]{1,32}$", re.UNICODE)
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    tl_balance REAL NOT NULL,
    usd_balance REAL NOT NULL,
    initial_tl REAL NOT NULL,
    initial_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    username TEXT NOT NULL REFERENCES users (username),
    ticker TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency IN ('TRY', 'USD')),
    quantity REAL NOT NULL,
    avg_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit REAL NOT NULL,
    opened_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (username, ticker)
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    username TEXT NOT NULL,
    ticker TEXT NOT NULL,
    currency TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    commission REAL NOT NULL,
    gross_amount REAL NOT NULL,
    realized_pnl REAL,
    reason TEXT,
    cash_after REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    username TEXT NOT NULL,
    ticker TEXT NOT NULL,
    action TEXT NOT NULL,
    price REAL,
    predicted_log_return REAL,
    var REAL,
    anomaly_score REAL,
    is_anomaly INTEGER,
    fraction REAL,
    reason TEXT
);
CREATE TABLE IF NOT EXISTS fx_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    username TEXT NOT NULL,
    from_currency TEXT NOT NULL,
    to_currency TEXT NOT NULL,
    amount_from REAL NOT NULL,
    amount_to REAL NOT NULL,
    mid_rate REAL NOT NULL,
    applied_rate REAL NOT NULL,
    fee_try REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_user ON trades (username, ticker, timestamp);
CREATE INDEX IF NOT EXISTS idx_decisions_user ON decisions (username, timestamp);
CREATE INDEX IF NOT EXISTS idx_fx_user ON fx_transactions (username, timestamp);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ts(ts: str | datetime | pd.Timestamp | None) -> str:
    if ts is None:
        return _now()
    return pd.Timestamp(ts).isoformat()


def lot_step(ticker: str) -> float:
    """Minimum işlem adımı: kripto 0,000001; gram altın 0,01 gram; diğerleri tam adet."""
    t = ticker.upper()
    if t.endswith(("-USD", "-EUR", "-USDT")):
        return 1e-6
    if t == "GRAM-ALTIN":
        return 0.01
    return 1.0


def _floor_lot(qty: float, step: float) -> float:
    lots = math.floor(qty / step + 1e-9)
    return int(lots) if step == 1.0 else round(lots * step, 8)


def normalize_currency(cur: str) -> str:
    c = cur.strip().upper()
    c = {"TL": "TRY", "₺": "TRY", "$": "USD"}.get(c, c)
    if c not in CURRENCIES:
        raise ValueError(f"Desteklenmeyen para birimi: {cur} (TRY veya USD)")
    return c


@dataclass
class TradeRecord:
    id: int
    timestamp: str
    ticker: str
    side: str
    quantity: float
    price: float               # cüzdan para biriminde gerçekleşme fiyatı
    commission: float
    gross_amount: float
    realized_pnl: float | None
    reason: str
    cash_after: float          # işlem sonrası ilgili cüzdan bakiyesi
    currency: str = "TRY"
    username: str = DEFAULT_USER


@dataclass
class FxRecord:
    id: int
    timestamp: str
    username: str
    from_currency: str
    to_currency: str
    amount_from: float
    amount_to: float
    mid_rate: float            # USDTRY orta kur
    applied_rate: float        # makas dahil uygulanan kur
    fee_try: float             # makasın TL karşılığı


@dataclass
class CycleDecision:
    ticker: str
    action: str                 # BUY | SELL | HOLD | BLOCKED_ANOMALY | STOP_LOSS | TAKE_PROFIT | SKIP
    price: float
    predicted_log_return: float
    var: float
    anomaly_score: float
    is_anomaly: bool
    fraction: float
    reason: str
    trade: TradeRecord | None = None
    currency: str = "TRY"
    username: str = DEFAULT_USER


class PaperTrader:
    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB_PATH,
        initial_cash: float = INITIAL_TL,
        initial_usd: float = INITIAL_USD,
        username: str = DEFAULT_USER,
        commission: float = 0.001,
        slippage: float = 0.0005,
        stop_loss_pct: float = 0.03,
        take_profit_pct: float = 0.07,
        min_edge: float = 0.0,
        exit_edge: float = 0.0,
        risk_budget: float = DEFAULT_RISK_BUDGET,
        max_fraction: float = DEFAULT_MAX_FRACTION,
        fx_spread: float = FX_SPREAD,
        rate_provider: Callable[[], float] | None = None,
        price_factor: Callable[[str], float] | None = None,
        notify_adapters: list["BaseBrokerAdapter"] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.initial_cash = initial_cash
        self.initial_usd = initial_usd
        self.username = username
        self.commission = commission
        self.slippage = slippage
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.min_edge = min_edge
        self.exit_edge = exit_edge
        self.risk_budget = risk_budget
        self.max_fraction = max_fraction
        self.fx_spread = fx_spread
        # Canlı USD/TRY kaynağı (testlerde sabit değer verilebilir)
        self.rate_provider = rate_provider or get_live_usdtry
        # Kotasyon → cüzdan para birimi çarpanı (ör. DAX EUR → USD)
        self.price_factor = price_factor or quote_to_wallet_factor
        # İşlem sonrası sinyalin iletileceği adaptörler (ör. MidasWebhookAdapter)
        self.notify_adapters = list(notify_adapters or [])
        self._init_db()
        self.ensure_user(username)

    # ------------------------------------------------------------------ #
    # Veritabanı
    # ------------------------------------------------------------------ #
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    @staticmethod
    def _migrate_legacy(con: sqlite3.Connection) -> None:
        """Tek kullanıcılı v1 şemasını `legacy_v1_*` olarak saklar (veri silinmez)."""
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        pos_cols = {r[1] for r in con.execute("PRAGMA table_info(positions)")} if "positions" in tables else set()
        if "account" in tables or (pos_cols and "username" not in pos_cols):
            for t in ("account", "positions", "trades", "decisions"):
                if t in tables and f"legacy_v1_{t}" not in tables:
                    con.execute(f"ALTER TABLE {t} RENAME TO legacy_v1_{t}")
            logger.warning("Eski tek kullanıcılı portföy şeması legacy_v1_* tablolarına taşındı.")

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            self._migrate_legacy(con)
            con.executescript(SCHEMA)
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _u(self, username: str | None) -> str:
        return username or self.username

    # ------------------------------------------------------------------ #
    # Kullanıcı yönetimi
    # ------------------------------------------------------------------ #
    def create_user(self, username: str, tl_balance: float | None = None, usd_balance: float | None = None) -> dict:
        """Yeni kullanıcı (varsayılan 100.000 TL + 10.000 USD)."""
        name = username.strip()
        if not _USERNAME_RE.match(name):
            raise ValueError("Kullanıcı adı 1-32 karakter; harf, rakam, '_', '.', '-' içerebilir.")
        tl = self.initial_cash if tl_balance is None else float(tl_balance)
        usd = self.initial_usd if usd_balance is None else float(usd_balance)
        now = _now()
        try:
            with self._connect() as con:
                con.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?)", (name, tl, usd, tl, usd, now, now))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"'{name}' kullanıcısı zaten var.") from exc
        return self.get_user(name)

    def ensure_user(self, username: str | None = None) -> dict:
        user = self.get_user(username)
        return user if user is not None else self.create_user(self._u(username))

    def get_user(self, username: str | None = None) -> dict | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM users WHERE username = ?", (self._u(username),)).fetchone()
        return dict(row) if row else None

    def list_users(self) -> pd.DataFrame:
        with self._connect() as con:
            return pd.read_sql_query("SELECT * FROM users ORDER BY created_at", con)

    def _require_user(self, username: str) -> dict:
        user = self.get_user(username)
        if user is None:
            raise KeyError(f"Kullanıcı bulunamadı: {username}")
        return user

    def reset(self, initial_cash: float | None = None, username: str | None = None,
              initial_usd: float | None = None) -> None:
        """Kullanıcının portföyünü sıfırlar (pozisyon, işlem, karar ve döviz geçmişi silinir)."""
        user = self._u(username)
        self.ensure_user(user)
        tl = initial_cash if initial_cash is not None else self.initial_cash
        usd = initial_usd if initial_usd is not None else self.initial_usd
        with self._connect() as con:
            for table in ("positions", "trades", "decisions", "fx_transactions"):
                con.execute(f"DELETE FROM {table} WHERE username = ?", (user,))
            now = _now()
            con.execute(
                "UPDATE users SET tl_balance = ?, usd_balance = ?, initial_tl = ?, initial_usd = ?, "
                "created_at = ?, updated_at = ? WHERE username = ?",
                (tl, usd, tl, usd, now, now, user),
            )

    # ------------------------------------------------------------------ #
    # Okuma
    # ------------------------------------------------------------------ #
    def balance(self, currency: str = "TRY", username: str | None = None) -> float:
        col = _BALANCE_COL[normalize_currency(currency)]
        return float(self._require_user(self._u(username))[col])

    @property
    def cash(self) -> float:
        """Varsayılan kullanıcının TL bakiyesi (geriye dönük uyumluluk)."""
        return self.balance("TRY")

    @property
    def usd_cash(self) -> float:
        return self.balance("USD")

    @property
    def starting_cash(self) -> float:
        return float(self._require_user(self.username)["initial_tl"])

    def get_position(self, ticker: str, username: str | None = None) -> dict | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM positions WHERE username = ? AND ticker = ?",
                              (self._u(username), ticker)).fetchone()
        return dict(row) if row else None

    def get_positions(self, username: str | None = None, all_users: bool = False) -> pd.DataFrame:
        q, args = "SELECT * FROM positions", ()
        if not all_users:
            q, args = q + " WHERE username = ?", (self._u(username),)
        with self._connect() as con:
            return pd.read_sql_query(q + " ORDER BY opened_at", con, params=args)

    def _history(self, table: str, ticker: str | None, username: str | None) -> pd.DataFrame:
        q, args = f"SELECT * FROM {table} WHERE username = ?", [self._u(username)]
        if ticker:
            q += " AND ticker = ?"
            args.append(ticker)
        with self._connect() as con:
            return pd.read_sql_query(q + " ORDER BY id", con, params=args)

    def trade_history(self, ticker: str | None = None, username: str | None = None) -> pd.DataFrame:
        return self._history("trades", ticker, username)

    def decision_log(self, ticker: str | None = None, username: str | None = None) -> pd.DataFrame:
        return self._history("decisions", ticker, username)

    def fx_history(self, username: str | None = None) -> pd.DataFrame:
        with self._connect() as con:
            return pd.read_sql_query("SELECT * FROM fx_transactions WHERE username = ? ORDER BY id", con,
                                     params=(self._u(username),))

    # ------------------------------------------------------------------ #
    # Değerleme
    # ------------------------------------------------------------------ #
    def _px(self, ticker: str, price: float) -> float:
        """Kotasyon fiyatını cüzdan para birimine çevirir."""
        return float(price) * self.price_factor(ticker)

    def _market_values(self, pos: pd.DataFrame, prices: dict[str, float]) -> pd.Series:
        """Pozisyonların cüzdan para birimindeki piyasa değeri (fiyat yoksa maliyet)."""
        if pos.empty:
            return pd.Series(dtype=float)
        last = [self._px(r.ticker, prices[r.ticker]) if r.ticker in prices else r.avg_price for r in pos.itertuples()]
        return pos["quantity"] * pd.Series(last, index=pos.index)

    def _wallet_equity(self, username: str, currency: str, prices: dict[str, float]) -> float:
        """Tek bir cüzdanın özsermayesi: nakit + o cüzdandaki pozisyonlar."""
        pos = self.get_positions(username)
        pos = pos[pos["currency"] == currency]
        return self.balance(currency, username) + float(self._market_values(pos, prices).sum())

    def portfolio_value(self, prices: dict[str, float] | None = None, username: str | None = None,
                        usdtry: float | None = None) -> dict:
        """
        Kullanıcının net varlığı (TL bazında): TL + USD × kur + açık pozisyonlar.
        prices: {ticker: kotasyon fiyatı}; verilmeyen pozisyon maliyet fiyatından değerlenir.
        """
        user = self._require_user(self._u(username))
        prices = prices or {}
        rate = float(usdtry if usdtry is not None else self.rate_provider())
        pos = self.get_positions(user["username"])
        mv = self._market_values(pos, prices)
        mv_tl = float(mv[pos["currency"] == "TRY"].sum()) if not pos.empty else 0.0
        mv_usd = float(mv[pos["currency"] == "USD"].sum()) if not pos.empty else 0.0
        tl, usd = float(user["tl_balance"]), float(user["usd_balance"])
        total = tl + mv_tl + (usd + mv_usd) * rate
        start = float(user["initial_tl"]) + float(user["initial_usd"]) * rate   # kur etkisinden arındırılmış
        return {
            "username": user["username"],
            "usdtry": rate,
            "tl_balance": tl,
            "usd_balance": usd,
            "cash": tl + usd * rate,
            "market_value_tl": mv_tl,
            "market_value_usd": mv_usd,
            "market_value": mv_tl + mv_usd * rate,
            "total_equity": total,
            "total_equity_usd": total / rate,
            "initial_equity": start,
            "total_return_pct": (total / start - 1) * 100 if start else 0.0,
            "open_positions": int(len(pos)),
        }

    def get_leaderboard(
        self,
        prices: dict[str, float] | None = None,
        usdtry: float | None = None,
        price_provider: Callable[[str], float] | None = None,
    ) -> pd.DataFrame:
        """
        Tüm kullanıcıların canlı net varlık sıralaması. Açık pozisyonların fiyatı `prices`'tan,
        yoksa `price_provider`'dan (varsayılan: güncel kapanış), o da olmazsa maliyetten alınır.
        """
        rate = float(usdtry if usdtry is not None else self.rate_provider())
        prices = dict(prices or {})
        provider = price_provider or (lambda t: get_last_price(t)[0])
        for t in self.get_positions(all_users=True)["ticker"].unique():
            if t not in prices:
                try:
                    prices[t] = float(provider(t))
                except Exception as exc:
                    logger.warning("Liderlik tablosu için %s fiyatı alınamadı: %s", t, exc)
        with self._connect() as con:
            counts = dict(con.execute("SELECT username, COUNT(*) FROM trades GROUP BY username").fetchall())
        rows = []
        for u in self.list_users()["username"]:
            v = self.portfolio_value(prices, u, rate)
            rows.append({
                "username": u, "tl_balance": v["tl_balance"], "usd_balance": v["usd_balance"],
                "positions_value_tl": v["market_value"], "net_worth_tl": v["total_equity"],
                "net_worth_usd": v["total_equity_usd"], "return_pct": v["total_return_pct"],
                "open_positions": v["open_positions"], "trade_count": int(counts.get(u, 0)),
            })
        board = pd.DataFrame(rows, columns=["username", "tl_balance", "usd_balance", "positions_value_tl",
                                            "net_worth_tl", "net_worth_usd", "return_pct", "open_positions",
                                            "trade_count"])
        board = board.sort_values("net_worth_tl", ascending=False, ignore_index=True)
        board.insert(0, "rank", range(1, len(board) + 1))
        board.attrs["usdtry"] = rate
        return board

    # ------------------------------------------------------------------ #
    # Döviz çevirici
    # ------------------------------------------------------------------ #
    def convert_currency(self, username: str, from_curr: str, to_curr: str, amount: float,
                         rate: float | None = None) -> FxRecord:
        """
        TL ↔ USD anlık çevrim. Orta kur USDTRY=X (veya `rate`); makas %0,2:
          TRY → USD: USD = TL / (kur × (1 + makas))
          USD → TRY: TL  = USD × kur × (1 − makas)
        Yetersiz bakiye / geçersiz girişte ValueError.
        """
        src, dst = normalize_currency(from_curr), normalize_currency(to_curr)
        if src == dst:
            raise ValueError("Kaynak ve hedef para birimi aynı olamaz.")
        amount = float(amount)
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("Çevrim tutarı pozitif olmalı.")
        mid = float(rate if rate is not None else self.rate_provider())
        if not math.isfinite(mid) or mid <= 0:
            raise ValueError("Geçersiz USD/TRY kuru.")

        if src == "TRY":
            applied = mid * (1 + self.fx_spread)
            out = amount / applied
            fee_try = amount - out * mid
        else:
            applied = mid * (1 - self.fx_spread)
            out = amount * applied
            fee_try = amount * mid - out

        ts = _now()
        with self._connect() as con:
            row = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise KeyError(f"Kullanıcı bulunamadı: {username}")
            available = float(row[_BALANCE_COL[src]])
            if amount > available + 1e-9:
                raise ValueError(f"Yetersiz {src} bakiyesi: {available:,.2f} < {amount:,.2f}")
            con.execute(
                f"UPDATE users SET {_BALANCE_COL[src]} = {_BALANCE_COL[src]} - ?, "
                f"{_BALANCE_COL[dst]} = {_BALANCE_COL[dst]} + ?, updated_at = ? WHERE username = ?",
                (amount, out, ts, username),
            )
            cur = con.execute(
                "INSERT INTO fx_transactions (timestamp, username, from_currency, to_currency, amount_from, "
                "amount_to, mid_rate, applied_rate, fee_try) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, username, src, dst, amount, out, mid, applied, fee_try),
            )
        return FxRecord(cur.lastrowid, ts, username, src, dst, amount, out, mid, applied, fee_try)

    # ------------------------------------------------------------------ #
    # Emir yürütme
    # ------------------------------------------------------------------ #
    def _record_trade(self, con, ts, user, ticker, cur, side, qty, price, commission, gross, pnl, reason,
                      cash_after) -> TradeRecord:
        c = con.execute(
            "INSERT INTO trades (timestamp, username, ticker, currency, side, quantity, price, commission, "
            "gross_amount, realized_pnl, reason, cash_after) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ts, user, ticker, cur, side, qty, price, commission, gross, pnl, reason, cash_after),
        )
        return TradeRecord(c.lastrowid, ts, ticker, side, qty, price, commission, gross, pnl, reason, cash_after,
                           cur, user)

    def buy(
        self,
        ticker: str,
        price: float,
        quantity: int | None = None,
        amount: float | None = None,
        reason: str = "Manuel alım",
        timestamp=None,
        username: str | None = None,
    ) -> TradeRecord | None:
        """
        Adet veya tutarla piyasa alımı (kayma dahil). `price` kotasyon para biriminde,
        `amount` cüzdan para biriminde. Yetersiz bakiyede None döner.
        """
        if price <= 0:
            raise ValueError("Fiyat pozitif olmalı.")
        return self._buy_wallet(ticker, self._px(ticker, price), quantity, amount, reason, timestamp, self._u(username))

    def _buy_wallet(self, ticker, wallet_price, quantity, amount, reason, timestamp, user) -> TradeRecord | None:
        cur = wallet_currency(ticker)
        col = _BALANCE_COL[cur]
        fill = wallet_price * (1 + self.slippage)
        cash = self.balance(cur, user)
        if quantity is None:
            budget = min(amount if amount is not None else cash, cash)
            quantity = _floor_lot(budget / (fill * (1 + self.commission)), lot_step(ticker))
        if quantity <= 0:
            return None
        gross = quantity * fill
        fee = gross * self.commission
        if gross + fee > cash + 1e-9:
            logger.info("%s alımı reddedildi: yetersiz %s bakiyesi (%s).", ticker, cur, user)
            return None

        ts = _ts(timestamp)
        with self._connect() as con:
            row = con.execute("SELECT * FROM positions WHERE username = ? AND ticker = ?", (user, ticker)).fetchone()
            if row:
                new_qty = row["quantity"] + quantity
                avg = (row["quantity"] * row["avg_price"] + gross + fee) / new_qty
                con.execute(
                    "UPDATE positions SET quantity = ?, avg_price = ?, stop_loss = ?, take_profit = ?, "
                    "updated_at = ? WHERE username = ? AND ticker = ?",
                    (new_qty, avg, avg * (1 - self.stop_loss_pct), avg * (1 + self.take_profit_pct), ts, user, ticker),
                )
            else:
                avg = (gross + fee) / quantity      # maliyet = komisyon dahil ortalama fiyat
                con.execute(
                    "INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (user, ticker, cur, quantity, avg, fill * (1 - self.stop_loss_pct),
                     fill * (1 + self.take_profit_pct), ts, ts),
                )
            con.execute(f"UPDATE users SET {col} = {col} - ?, updated_at = ? WHERE username = ?",
                        (gross + fee, ts, user))
            new_cash = float(con.execute(f"SELECT {col} FROM users WHERE username = ?", (user,)).fetchone()[0])
            trade = self._record_trade(con, ts, user, ticker, cur, "BUY", quantity, fill, fee, gross, None,
                                       reason, new_cash)
        self._notify(trade)
        return trade

    def sell(
        self,
        ticker: str,
        price: float,
        quantity: int | None = None,
        reason: str = "Manuel satış",
        timestamp=None,
        apply_slippage: bool = True,
        username: str | None = None,
    ) -> TradeRecord | None:
        """Pozisyonun tamamını (quantity=None) veya bir kısmını satar. `price` kotasyon para biriminde."""
        return self._sell_wallet(ticker, self._px(ticker, price), quantity, reason, timestamp, apply_slippage,
                                 self._u(username))

    def _sell_wallet(self, ticker, wallet_price, quantity, reason, timestamp, apply_slippage, user):
        pos = self.get_position(ticker, user)
        if pos is None:
            return None
        quantity = pos["quantity"] if quantity is None else min(float(quantity), pos["quantity"])
        if quantity <= 0:
            return None
        cur, col = pos["currency"], _BALANCE_COL[pos["currency"]]
        fill = wallet_price * (1 - self.slippage) if apply_slippage else wallet_price
        gross = quantity * fill
        fee = gross * self.commission
        pnl = gross - fee - quantity * pos["avg_price"]

        ts = _ts(timestamp)
        with self._connect() as con:
            remaining = pos["quantity"] - quantity
            if remaining <= 1e-9:
                con.execute("DELETE FROM positions WHERE username = ? AND ticker = ?", (user, ticker))
            else:
                con.execute("UPDATE positions SET quantity = ?, updated_at = ? WHERE username = ? AND ticker = ?",
                            (remaining, ts, user, ticker))
            con.execute(f"UPDATE users SET {col} = {col} + ?, updated_at = ? WHERE username = ?",
                        (gross - fee, ts, user))
            new_cash = float(con.execute(f"SELECT {col} FROM users WHERE username = ?", (user,)).fetchone()[0])
            trade = self._record_trade(con, ts, user, ticker, cur, "SELL", quantity, fill, fee, gross, pnl,
                                       reason, new_cash)
        self._notify(trade)
        return trade

    def check_risk_exits(
        self, ticker: str, price: float, high: float | None = None, low: float | None = None, timestamp=None,
        username: str | None = None,
    ) -> TradeRecord | None:
        """
        Stop-Loss / Take-Profit kontrolü (fiyatlar kotasyon para biriminde). Gün içi high/low verilirse
        seviye fiyatından, verilmezse anlık fiyattan çıkış yapılır. İkisi birden tetiklenirse Stop-Loss önceliklidir.
        """
        user = self._u(username)
        pos = self.get_position(ticker, user)
        if pos is None:
            return None
        factor = self.price_factor(ticker)
        px = price * factor
        lo = low * factor if low is not None else px
        hi = high * factor if high is not None else px
        if lo <= pos["stop_loss"]:
            fill = pos["stop_loss"] if low is not None else px
            return self._sell_wallet(ticker, fill, None, f"Stop-Loss (%{self.stop_loss_pct * 100:.0f})",
                                     timestamp, low is None, user)
        if hi >= pos["take_profit"]:
            fill = pos["take_profit"] if high is not None else px
            return self._sell_wallet(ticker, fill, None, f"Take-Profit (%{self.take_profit_pct * 100:.0f})",
                                     timestamp, high is None, user)
        return None

    def _notify(self, trade: TradeRecord) -> None:
        for adapter in self.notify_adapters:
            try:
                adapter.publish_signal(
                    ticker=trade.ticker, side=trade.side, quantity=trade.quantity,
                    price=trade.price, reason=trade.reason,
                )
            except Exception as exc:  # bildirim hatası işlemi bozmamalı
                logger.warning("Adaptör bildirimi başarısız (%s): %s", type(adapter).__name__, exc)

    def _log_decision(self, d: CycleDecision, ts: str) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO decisions (timestamp, username, ticker, action, price, predicted_log_return, var, "
                "anomaly_score, is_anomaly, fraction, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, d.username, d.ticker, d.action, d.price, d.predicted_log_return, d.var,
                 d.anomaly_score, int(d.is_anomaly), d.fraction, d.reason),
            )

    # ------------------------------------------------------------------ #
    # Otonom karar döngüsü
    # ------------------------------------------------------------------ #
    def run_cycle(
        self,
        ticker: str,
        df: pd.DataFrame,
        forecast,
        monte_carlo,
        anomaly: pd.DataFrame,
        timestamp=None,
        username: str | None = None,
    ) -> CycleDecision:
        """
        Hazır model çıktılarıyla tek bir otonom karar adımı (fiyatlar kotasyon para biriminde).
        forecast: ForecastResult · monte_carlo: MonteCarloResult · anomaly: AnomalyDetector.score çıktısı
        """
        user = self._u(username)
        self.ensure_user(user)
        cur = wallet_currency(ticker)
        ts = _ts(timestamp if timestamp is not None else df.index[-1])
        last = df.iloc[-1]
        price = float(last["Close"])
        pred = float(np.log(forecast.forecast["Hybrid"].iloc[0] / forecast.last_close))
        var = float(monte_carlo.var)
        sigma = float(monte_carlo.params.get("sigma_daily", np.nan))
        a_score = anomaly["Anomaly_Score"].dropna()
        a_score = float(a_score.iloc[-1]) if len(a_score) else float("nan")
        is_anom = bool(anomaly["Is_Anomaly"].iloc[-1])

        def decide(action, reason, fraction=0.0, trade=None) -> CycleDecision:
            d = CycleDecision(ticker, action, price, pred, var, a_score, is_anom, fraction, reason, trade, cur, user)
            self._log_decision(d, ts)
            return d

        # 1) Risk çıkışları
        exit_trade = self.check_risk_exits(
            ticker, price, high=float(last["High"]), low=float(last["Low"]), timestamp=ts, username=user
        )
        if exit_trade is not None:
            action = "STOP_LOSS" if exit_trade.reason.startswith("Stop") else "TAKE_PROFIT"
            return decide(action, exit_trade.reason, trade=exit_trade)

        pos = self.get_position(ticker, user)
        # 2) Açık pozisyon: AI çıkış sinyali
        if pos is not None:
            if pred < -self.exit_edge:
                t = self.sell(ticker, price, reason=f"AI satış sinyali (r̂={pred:+.4f})", timestamp=ts, username=user)
                return decide("SELL", t.reason if t else "Satış gerçekleşmedi", trade=t)
            return decide("HOLD", f"Pozisyon korunuyor (r̂={pred:+.4f})")

        # 3) Yeni alım: anomali bloğu → boyutlandırma (ilgili cüzdanın özsermayesi üzerinden)
        if pred <= self.min_edge:
            return decide("SKIP", f"Beklenen getiri eşik altında (r̂={pred:+.4f})")
        if is_anom:
            a_type = str(anomaly["Anomaly_Type"].iloc[-1]) if "Anomaly_Type" in anomaly else ""
            return decide("BLOCKED_ANOMALY", f"Isolation Forest anomalisi: {a_type or 'tespit edildi'}")

        sizing = compute_position_fraction(
            pred, sigma, var, self.risk_budget, self.max_fraction, min_edge=self.min_edge
        )
        equity = self._wallet_equity(user, cur, {ticker: price})
        amount = min(sizing.fraction * equity, self.balance(cur, user))
        t = self.buy(ticker, price, amount=amount, reason=f"AI alım · {sizing.reason}", timestamp=ts, username=user)
        if t is None:
            return decide("SKIP", f"Alım gerçekleşmedi (tutar {amount:,.2f} {cur}) · {sizing.reason}", sizing.fraction)
        return decide("BUY", t.reason, sizing.fraction, t)

    def autonomous_step(
        self,
        ticker: str,
        period: str = "2y",
        horizon: int = 10,
        use_lstm: bool | None = None,
        force_synthetic: bool = False,
        random_state: int = 42,
        username: str | None = None,
    ) -> CycleDecision:
        """Veriyi çekip tüm modelleri çalıştırarak uçtan uca bir otonom karar verir."""
        from core.anomaly_detector import AnomalyDetector
        from core.data_loader import fetch_stock_data
        from core.hybrid_predictor import HybridPredictor
        from core.monte_carlo import MonteCarloSimulator

        df, _ = fetch_stock_data(ticker, period, force_synthetic=force_synthetic)
        anomaly = AnomalyDetector(random_state=random_state).fit_predict(df)
        forecast = HybridPredictor(horizon=horizon, use_lstm=use_lstm, random_state=random_state).fit_predict(df)
        mc = MonteCarloSimulator(horizon=horizon, random_state=random_state).simulate_from_forecast(
            df["Close"], forecast
        )
        return self.run_cycle(ticker, df, forecast, mc, anomaly, username=username)


def decision_to_dict(d: CycleDecision) -> dict:
    out = asdict(d)
    out["trade"] = asdict(d.trade) if d.trade else None
    return out
