"""Database — one schema, two backends (copied read logic).

Postgres when DATABASE_URL is set (the existing BLUE FISH PRIME
DB, littlematrix-db). SQLite file otherwise (local testing).

READ-ONLY on the candles table: this backend never inserts,
updates or deletes candles. The BLUE FISH PRIME collector /
live stream owns that table.

New tables (created on startup, only if missing):
- bot_users: Telegram users of THIS bot — SEPARATE from BLUE FISH PRIME
  Telegram users and from the mobile-app users. Own expiry choice
  and Auto Live on/off per user.
- bot_signals: signals this bot generated.
- bot_signal_results: WIN/LOSS/pending outcome per signal.

Candle-read methods (get_recent_candles, get_candles_range,
get_candle, get_assets) are copied from the bot's
littlematrix-bot-local/bot/candles_db.py so this backend deploys
standalone — it does NOT import from the bot folder.

All timestamps are stored in UTC as 'YYYY-MM-DD HH:MM:SS'.
API responses convert to Asia/Dhaka.
"""
from __future__ import annotations

import calendar
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

logger = logging.getLogger("littlematrix_custom_bot.database")

try:
    from zoneinfo import ZoneInfo
    DHAKA = ZoneInfo("Asia/Dhaka")
except Exception:
    DHAKA = timezone(timedelta(hours=6))

UTC = timezone.utc

_CONNECTION_ERRORS = (sqlite3.ProgrammingError,)
try:
    import psycopg2 as _psycopg2
    _CONNECTION_ERRORS = (_psycopg2.InterfaceError, _psycopg2.OperationalError,
                          sqlite3.ProgrammingError)
except ImportError:
    pass


def normalize_asset_name(asset):
    """DB form of an asset name: 'BTCUSD_otc' / 'EURUSD'."""
    a = (asset or "").strip().upper().replace("-", "_")
    if a.endswith("_OTC"):
        a = a[:-4] + "_otc"
    return a


def utc_iso(dt):
    """Aware datetime -> 'YYYY-MM-DD HH:MM:SS' UTC string."""
    return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def dhaka_now_str():
    return datetime.now(DHAKA).strftime("%Y-%m-%d %H:%M:%S")


def utc_to_dhaka_str(iso_str):
    """UTC ISO string -> Dhaka 'YYYY-MM-DD HH:MM:SS' string."""
    dt = datetime.strptime(iso_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return dt.astimezone(DHAKA).strftime("%Y-%m-%d %H:%M:%S")


def dhaka_str_to_utc(dt_str):
    """Dhaka 'YYYY-MM-DD HH:MM:SS' -> aware UTC datetime."""
    return datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=DHAKA).astimezone(UTC)


def dhaka_date_range_utc(date_str):
    """Half-open UTC range [start, end) for one FULL Dhaka date."""
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    start_dhaka = datetime(d.year, d.month, d.day, 0, 0, tzinfo=DHAKA)
    end_dhaka = start_dhaka + timedelta(days=1)
    return start_dhaka.astimezone(UTC), end_dhaka.astimezone(UTC)


_NEXT_DHAKA_DATE = {}


def _next_date_str(y, mo, d):
    key = (y, mo, d)
    s = _NEXT_DHAKA_DATE.get(key)
    if s is None:
        from datetime import date as _date
        nd = _date(y, mo, d) + timedelta(days=1)
        s = f"{nd.year:04d}-{nd.month:02d}-{nd.day:02d}"
        _NEXT_DHAKA_DATE[key] = s
    return s


def _candle_from_row(ts, o, h, low, c):
    """One DB row -> {"time": unix, "datetime": Dhaka str,
    "H", "L", "O", "C"} — same shape as the bot's candles_db."""
    if isinstance(ts, datetime):
        y, mo, d = ts.year, ts.month, ts.day
        hh, mi, s = ts.hour, ts.minute, ts.second
        if ts.tzinfo is None:
            epoch = int(ts.replace(tzinfo=UTC).timestamp())
        else:
            epoch = int(ts.astimezone(UTC).timestamp())
    else:
        iso = str(ts)
        y = int(iso[0:4]); mo = int(iso[5:7]); d = int(iso[8:10])
        hh = int(iso[11:13]); mi = int(iso[14:16]); s = int(iso[17:19])
        epoch = calendar.timegm((y, mo, d, hh, mi, s, 0, 0, 0))
    dh = hh + 6
    if dh >= 24:
        dh -= 24
        dhaka = f"{_next_date_str(y, mo, d)} {dh:02d}:{mi:02d}:{s:02d}"
    else:
        dhaka = f"{y:04d}-{mo:02d}-{d:02d} {dh:02d}:{mi:02d}:{s:02d}"
    return {"time": epoch, "datetime": dhaka, "H": h, "L": low,
            "O": o, "C": c}


# -- app tables (backend-conditional DDL) ------------------------------
def _bot_schema_sqlite():
    return """
CREATE TABLE IF NOT EXISTS bot_users (
    user_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    username TEXT DEFAULT '',
    expiry_minutes INTEGER NOT NULL DEFAULT 3,
    auto_live INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_signal_deliveries (
    signal_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    PRIMARY KEY (signal_id, chat_id)
);
CREATE TABLE IF NOT EXISTS bot_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset TEXT NOT NULL,
    direction TEXT NOT NULL,
    setup TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    confidence REAL,
    expiry_minutes INTEGER NOT NULL DEFAULT 3,
    entry_price REAL NOT NULL,
    entry_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(asset, entry_time)
);
CREATE TABLE IF NOT EXISTS bot_signal_results (
    signal_id INTEGER PRIMARY KEY,
    result TEXT NOT NULL DEFAULT 'pending',
    exit_price REAL,
    mtg1_result TEXT,
    checked_at TEXT
);
"""


def _bot_schema_postgres():
    return """
CREATE TABLE IF NOT EXISTS bot_users (
    user_id BIGINT PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    username TEXT DEFAULT '',
    expiry_minutes INTEGER NOT NULL DEFAULT 3,
    auto_live INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_signal_deliveries (
    signal_id INTEGER NOT NULL,
    chat_id BIGINT NOT NULL,
    PRIMARY KEY (signal_id, chat_id)
);
CREATE TABLE IF NOT EXISTS bot_signals (
    id SERIAL PRIMARY KEY,
    asset TEXT NOT NULL,
    direction TEXT NOT NULL,
    setup TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    confidence REAL,
    expiry_minutes INTEGER NOT NULL DEFAULT 3,
    entry_price REAL NOT NULL,
    entry_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(asset, entry_time)
);
CREATE TABLE IF NOT EXISTS bot_signal_results (
    signal_id INTEGER PRIMARY KEY,
    result TEXT NOT NULL DEFAULT 'pending',
    exit_price REAL,
    mtg1_result TEXT,
    checked_at TEXT
);
"""


class Database:
    """Thin wrapper over sqlite3 or psycopg2, one SQL dialect.

    SQL is written with '?' placeholders and translated to '%s'
    for Postgres.
    """

    def __init__(self, database_url=None, sqlite_path=None):
        self.database_url = database_url if database_url is not None \
            else config.DATABASE_URL
        self.sqlite_path = Path(sqlite_path) if sqlite_path is not None \
            else Path(config.BOT_DB_PATH)
        self.backend = "postgres" if self.database_url else "sqlite"
        self._conn = None
        self._lock = threading.Lock()

    # -- connection ---------------------------------------------------
    def connect(self):
        if self._conn is not None:
            return self._conn
        if self.backend == "postgres":
            import psycopg2
            self._conn = psycopg2.connect(self.database_url)
            self._conn.autocommit = True
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.sqlite_path),
                                         check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def init(self):
        """Create app tables (only if missing). In SQLite mode also
        create the candles table if missing (local tests need an
        empty candles table to read from). In Postgres mode the
        candles table already exists (BLUE FISH PRIME owns it) —
        never create or touch it there."""
        conn = self.connect()
        cur = conn.cursor()
        schema = _bot_schema_postgres() if self.backend == "postgres" \
            else _bot_schema_sqlite()
        if self.backend == "postgres":
            cur.execute(schema)
        else:
            cur.executescript(
                "CREATE TABLE IF NOT EXISTS candles ("
                " asset TEXT NOT NULL, ts TIMESTAMP NOT NULL,"
                " open REAL NOT NULL, high REAL NOT NULL,"
                " low REAL NOT NULL, close REAL NOT NULL,"
                " UNIQUE(asset, ts));"
                "CREATE INDEX IF NOT EXISTS idx_candles_asset_ts"
                " ON candles (asset, ts);")
            cur.executescript(schema)
            conn.commit()
        return self

    # -- helpers ------------------------------------------------------
    def _q(self, sql):
        if self.backend == "postgres":
            return sql.replace("?", "%s")
        return sql

    def _execute(self, sql, params=()):
        with self._lock:
            try:
                return self._execute_once(sql, params)
            except _CONNECTION_ERRORS:
                logger.warning("database: connection lost, reconnecting once")
                self._conn = None
                return self._execute_once(sql, params)

    def _execute_once(self, sql, params=()):
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(self._q(sql), params)
        if self.backend == "sqlite":
            conn.commit()
        return cur

    # -- candles (READ-ONLY) ------------------------------------------
    def get_recent_candles(self, asset, n):
        """Last `n` candles for one asset, ascending by time, or []."""
        asset = normalize_asset_name(asset)
        cur = self._execute(
            "SELECT ts, open, high, low, close FROM candles "
            "WHERE asset = ? ORDER BY ts DESC LIMIT ?",
            (asset, n))
        rows = cur.fetchall()
        rows.reverse()
        return [_candle_from_row(ts, o, h, low, c)
                for ts, o, h, low, c in rows]

    def get_candles_range(self, asset, start_utc, end_utc):
        """Candles for one asset in a UTC [start, end) range."""
        asset = normalize_asset_name(asset)
        cur = self._execute(
            "SELECT ts, open, high, low, close FROM candles "
            "WHERE asset = ? AND ts >= ? AND ts < ? ORDER BY ts",
            (asset, utc_iso(start_utc), utc_iso(end_utc)))
        return [_candle_from_row(ts, o, h, low, c)
                for ts, o, h, low, c in cur.fetchall()]

    def get_candle(self, asset, date_str, hhmm):
        """One candle for asset + Dhaka date + HH:MM, or None."""
        asset = normalize_asset_name(asset)
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
        hh, mm = int(hhmm[:2]), int(hhmm[3:5])
        start = datetime(d.year, d.month, d.day, hh, mm,
                         tzinfo=DHAKA).astimezone(UTC)
        end = start + timedelta(minutes=1)
        cur = self._execute(
            "SELECT ts, open, high, low, close FROM candles "
            "WHERE asset = ? AND ts >= ? AND ts < ?",
            (asset, utc_iso(start), utc_iso(end)))
        row = cur.fetchone()
        if row is None:
            return None
        return _candle_from_row(*row)

    def get_assets(self):
        """Assets with candles, sorted."""
        cur = self._execute("SELECT DISTINCT asset FROM candles ORDER BY asset")
        return [row[0] for row in cur.fetchall()]

    def last_candle_time(self, asset):
        """UTC ISO string of the newest stored candle, or None."""
        asset = normalize_asset_name(asset)
        cur = self._execute(
            "SELECT MAX(ts) FROM candles WHERE asset = ?", (asset,))
        row = cur.fetchone()
        if not row or row[0] is None:
            return None
        v = row[0]
        if isinstance(v, datetime):
            return utc_iso(v)
        return str(v)

    def count_candles(self, asset):
        cur = self._execute(
            "SELECT COUNT(*) FROM candles WHERE asset = ?",
            (normalize_asset_name(asset),))
        return cur.fetchone()[0]

    # -- bot users ------------------------------------------------------
    def upsert_user(self, user_id, chat_id, username=""):
        """Create the user if new, else refresh chat/username.
        Expiry choice and Auto Live are NEVER reset here."""
        now = dhaka_now_str()
        if self.backend == "postgres":
            self._execute(
                "INSERT INTO bot_users (user_id, chat_id, username,"
                " expiry_minutes, auto_live, created_at, updated_at)"
                " VALUES (?, ?, ?, 3, 1, ?, ?)"
                " ON CONFLICT (user_id) DO UPDATE SET chat_id = EXCLUDED.chat_id,"
                " username = EXCLUDED.username, updated_at = EXCLUDED.updated_at",
                (user_id, chat_id, username, now, now))
        else:
            self._execute(
                "INSERT INTO bot_users (user_id, chat_id, username,"
                " expiry_minutes, auto_live, created_at, updated_at)"
                " VALUES (?, ?, ?, 3, 1, ?, ?)"
                " ON CONFLICT (user_id) DO UPDATE SET chat_id = excluded.chat_id,"
                " username = excluded.username, updated_at = excluded.updated_at",
                (user_id, chat_id, username, now, now))

    def get_user(self, user_id):
        cur = self._execute(
            "SELECT user_id, chat_id, username, expiry_minutes, auto_live,"
            " created_at, updated_at FROM bot_users WHERE user_id = ?",
            (user_id,))
        row = cur.fetchone()
        if not row:
            return None
        return {"user_id": row[0], "chat_id": row[1], "username": row[2],
                "expiry_minutes": row[3], "auto_live": bool(row[4]),
                "created_at": row[5], "updated_at": row[6]}

    def set_expiry(self, user_id, expiry_minutes):
        if expiry_minutes not in (3, 5):
            raise ValueError("expiry must be 3 or 5 minutes")
        self._execute(
            "UPDATE bot_users SET expiry_minutes = ?, updated_at = ?"
            " WHERE user_id = ?",
            (expiry_minutes, dhaka_now_str(), user_id))

    def set_auto_live(self, user_id, on):
        self._execute(
            "UPDATE bot_users SET auto_live = ?, updated_at = ?"
            " WHERE user_id = ?",
            (1 if on else 0, dhaka_now_str(), user_id))

    def active_users(self, expiry_minutes=None):
        """Auto-Live-ON users, optionally only one expiry choice."""
        sql = ("SELECT user_id, chat_id, username, expiry_minutes,"
               " auto_live, created_at, updated_at FROM bot_users"
               " WHERE auto_live = 1")
        params = []
        if expiry_minutes is not None:
            sql += " AND expiry_minutes = ?"
            params.append(expiry_minutes)
        sql += " ORDER BY user_id"
        cur = self._execute(sql, tuple(params))
        return [{"user_id": r[0], "chat_id": r[1], "username": r[2],
                 "expiry_minutes": r[3], "auto_live": bool(r[4]),
                 "created_at": r[5], "updated_at": r[6]}
                for r in cur.fetchall()]

    def count_signals_today(self):
        today = datetime.now(DHAKA).strftime("%Y-%m-%d 00:00:00")
        cur = self._execute(
            "SELECT COUNT(*) FROM bot_signals WHERE entry_time >= ?",
            (today,))
        return cur.fetchone()[0]

    def recent_signal(self, asset, minutes=5, now=None):
        """Most recent signal for an asset within the last `minutes`
        (dedupe: max 1 signal per asset per 5 minutes), or None."""
        now = now or datetime.now(DHAKA)
        since = (now - timedelta(minutes=minutes)).strftime(
            "%Y-%m-%d %H:%M:%S")
        cur = self._execute(
            "SELECT id, asset, direction, setup, reason, confidence,"
            " expiry_minutes, entry_price, entry_time, created_at"
            " FROM bot_signals WHERE asset = ? AND entry_time >= ?"
            " ORDER BY entry_time DESC LIMIT 1",
            (normalize_asset_name(asset), since))
        row = cur.fetchone()
        return self._signal_dict(row) if row else None

    def count_signals_since(self, minutes=60, now=None):
        """Signals in the last `minutes` (hourly cap), or 0."""
        now = now or datetime.now(DHAKA)
        since = (now - timedelta(minutes=minutes)).strftime(
            "%Y-%m-%d %H:%M:%S")
        cur = self._execute(
            "SELECT COUNT(*) FROM bot_signals WHERE entry_time >= ?",
            (since,))
        return cur.fetchone()[0]

    # -- signal deliveries ------------------------------------------------
    def record_delivery(self, signal_id, chat_id):
        if self.backend == "postgres":
            self._execute(
                "INSERT INTO bot_signal_deliveries (signal_id, chat_id)"
                " VALUES (?, ?) ON CONFLICT DO NOTHING",
                (signal_id, chat_id))
        else:
            self._execute(
                "INSERT OR IGNORE INTO bot_signal_deliveries"
                " (signal_id, chat_id) VALUES (?, ?)",
                (signal_id, chat_id))

    def get_deliveries(self, signal_id):
        cur = self._execute(
            "SELECT chat_id FROM bot_signal_deliveries WHERE signal_id = ?",
            (signal_id,))
        return [row[0] for row in cur.fetchall()]

    # -- app signals ----------------------------------------------------
    def insert_signal(self, asset, direction, setup, reason, confidence,
                      expiry_minutes, entry_price, entry_time):
        """Insert a signal; returns its id, or None on duplicate
        (same asset + entry_time — the dedupe rule)."""
        try:
            if self.backend == "postgres":
                cur = self._execute(
                    "INSERT INTO bot_signals (asset, direction, setup,"
                    " reason, confidence, expiry_minutes, entry_price,"
                    " entry_time, created_at) VALUES"
                    " (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                    (normalize_asset_name(asset), direction, setup, reason,
                     confidence, expiry_minutes, entry_price, entry_time,
                     dhaka_now_str()))
                return cur.fetchone()[0]
            cur = self._execute(
                "INSERT INTO bot_signals (asset, direction, setup,"
                " reason, confidence, expiry_minutes, entry_price,"
                " entry_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (normalize_asset_name(asset), direction, setup, reason,
                 confidence, expiry_minutes, entry_price, entry_time,
                 dhaka_now_str()))
            return cur.lastrowid
        except Exception as e:
            # Duplicate (asset, entry_time) — dedupe, not an error.
            if "UNIQUE" in str(e) or "unique" in str(e).lower() \
                    or "duplicate" in str(e).lower():
                return None
            raise

    def get_signal(self, signal_id):
        cur = self._execute(
            "SELECT id, asset, direction, setup, reason, confidence,"
            " expiry_minutes, entry_price, entry_time, created_at"
            " FROM bot_signals WHERE id = ?", (signal_id,))
        row = cur.fetchone()
        if not row:
            return None
        return self._signal_dict(row)

    def list_signals(self, asset=None, direction=None, limit=50, offset=0,
                     since=None):
        sql = ("SELECT id, asset, direction, setup, reason, confidence,"
               " expiry_minutes, entry_price, entry_time, created_at"
               " FROM bot_signals WHERE 1=1")
        params = []
        if asset:
            sql += " AND asset = ?"
            params.append(normalize_asset_name(asset))
        if direction:
            sql += " AND direction = ?"
            params.append(direction.upper())
        if since:
            sql += " AND entry_time >= ?"
            params.append(since)
        sql += " ORDER BY entry_time DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        cur = self._execute(sql, tuple(params))
        return [self._signal_dict(r) for r in cur.fetchall()]

    def count_signals(self, asset=None, direction=None):
        sql = "SELECT COUNT(*) FROM bot_signals WHERE 1=1"
        params = []
        if asset:
            sql += " AND asset = ?"
            params.append(normalize_asset_name(asset))
        if direction:
            sql += " AND direction = ?"
            params.append(direction.upper())
        cur = self._execute(sql, tuple(params))
        return cur.fetchone()[0]

    @staticmethod
    def _signal_dict(row):
        return {"id": row[0], "asset": row[1], "direction": row[2],
                "setup": row[3], "reason": row[4], "confidence": row[5],
                "expiry_minutes": row[6], "entry_price": row[7],
                "entry_time": row[8], "created_at": row[9]}

    # -- signal results -------------------------------------------------
    def set_result(self, signal_id, result, exit_price=None,
                   mtg1_result=None):
        if self.backend == "postgres":
            self._execute(
                "INSERT INTO bot_signal_results"
                " (signal_id, result, exit_price, mtg1_result, checked_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (signal_id) DO UPDATE SET result = EXCLUDED.result,"
                " exit_price = EXCLUDED.exit_price,"
                " mtg1_result = EXCLUDED.mtg1_result,"
                " checked_at = EXCLUDED.checked_at",
                (signal_id, result, exit_price, mtg1_result,
                 dhaka_now_str()))
        else:
            self._execute(
                "INSERT OR REPLACE INTO bot_signal_results"
                " (signal_id, result, exit_price, mtg1_result, checked_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (signal_id, result, exit_price, mtg1_result,
                 dhaka_now_str()))

    def get_result(self, signal_id):
        cur = self._execute(
            "SELECT result, exit_price, mtg1_result, checked_at"
            " FROM bot_signal_results WHERE signal_id = ?", (signal_id,))
        row = cur.fetchone()
        if not row:
            return {"result": "pending", "exit_price": None,
                    "mtg1_result": None, "checked_at": None}
        return {"result": row[0], "exit_price": row[1],
                "mtg1_result": row[2], "checked_at": row[3]}

    def pending_signals(self):
        """Signals with no result row yet, or result='pending'."""
        cur = self._execute(
            "SELECT s.id, s.asset, s.direction, s.setup, s.reason,"
            " s.confidence, s.expiry_minutes, s.entry_price,"
            " s.entry_time, s.created_at FROM bot_signals s"
            " LEFT JOIN bot_signal_results r ON r.signal_id = s.id"
            " WHERE r.result IS NULL OR r.result = 'pending'"
            " ORDER BY s.entry_time")
        return [self._signal_dict(r) for r in cur.fetchall()]

    def history_win_rate(self, asset, setup, days=30):
        """WIN rate of resolved signals for asset+setup (bot_signals).

        Returns (wins, total) or (0, 0) when there is no history.
        Used by the confidence fallback (past bot signals)."""
        since = (datetime.now(DHAKA) - timedelta(days=days)).strftime(
            "%Y-%m-%d %H:%M:%S")
        cur = self._execute(
            "SELECT r.result FROM bot_signals s"
            " JOIN bot_signal_results r ON r.signal_id = s.id"
            " WHERE s.asset = ? AND s.setup = ? AND s.entry_time >= ?"
            " AND r.result IN ('WIN', 'LOSS')",
            (normalize_asset_name(asset), setup, since))
        rows = cur.fetchall()
        wins = sum(1 for (r,) in rows if r == "WIN")
        return wins, len(rows)


_DB = None


def get_db():
    global _DB
    if _DB is None:
        _DB = Database().init()
    return _DB


def reset_db():
    """Tests only: drop the singleton so a fresh DB is built."""
    global _DB
    if _DB is not None:
        _DB.close()
    _DB = None
