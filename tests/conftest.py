"""Shared fixtures + synthetic candle builders for the tests."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custombot.database import Database  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    """Fresh temp SQLite DB (candles table + bot tables)."""
    return Database(sqlite_path=tmp_path / "bot.db").init()


def make_candles(specs, start="2026-12-06 10:00:00"):
    """specs: [(O, H, L, C), ...] -> DB-shaped candles, 1 min apart.

    DB shape: {"time": unix, "datetime": Dhaka str, "H", "L", "O", "C"}.
    """
    base = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
    out = []
    for i, (o, h, low, c) in enumerate(specs):
        dt = base + timedelta(minutes=i)
        out.append({"time": int(dt.timestamp()),
                    "datetime": dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "H": h, "L": low, "O": o, "C": c})
    return out


def mirror(candles):
    """Mirror a candle list around 100 (PUT setup -> CALL setup)."""
    out = []
    for c in candles:
        out.append({"time": c["time"], "datetime": c["datetime"],
                    "H": 200 - c["L"], "L": 200 - c["H"],
                    "O": 200 - c["O"], "C": 200 - c["C"]})
    return out


def put_setup_candles():
    """POI break + 3-candle displacement down + BOS -> PUT signal.

    small bulls (one is the swing low, 99.0), then the POI
    bull candle (zone 99.9-101.1), then the 3 bear displacement
    (body 1.0 vs prev-5 avg 0.28, last close 98.0 breaks the POI
    low and the swing low). Entry candle is 10:11."""
    small = [(100.0, 100.15, 99.95, 100.1)] * 5
    # 3 extra small candles up front so the list reaches MIN_CANDLES=12.
    specs = small[:3]
    specs += small[:2] + [(100.0, 100.15, 99.0, 100.1)] + small[3:]
    specs += [
        (100.0, 101.1, 99.9, 101.0),    # POI bull
        (101.0, 101.05, 99.8, 100.0),   # idx6 bear
        (100.0, 100.05, 98.8, 99.0),    # idx7 bear
        (99.0, 99.05, 97.8, 98.0),      # idx8 bear
    ]
    return make_candles(specs)


def no_bos_candles():
    """Displacement down, but last close breaks neither the POI
    zone nor the swing low -> NO signal."""
    small = [(100.0, 100.15, 99.95, 100.1)] * 5
    specs = small[:3]
    specs += small[:2] + [(100.0, 100.15, 99.0, 100.1)] + small[3:]
    specs += [
        (100.0, 100.6, 99.9, 100.5),    # POI bull
        (100.5, 100.55, 100.2, 100.3),  # idx6 bear
        (100.3, 100.35, 100.0, 100.1),  # idx7 bear
        (100.1, 100.15, 99.85, 99.95),  # idx8 bear, close > POI low 99.9
    ]
    return make_candles(specs)


def mitigated_poi_candles():
    """POI zone was already touched (a DOJI closes inside it) before
    the displacement -> NO signal. 12 candles: 3 padding smalls,
    swing-low candle, 2 smalls, POI bull, DOJI toucher, 3 bears."""
    small = (100.0, 100.15, 99.95, 100.1)
    specs = [small] * 3
    specs += [small, (100.0, 100.15, 99.0, 100.1), small, small]
    specs += [
        (100.0, 101.1, 99.9, 101.0),    # POI bull
        (100.5, 100.6, 100.4, 100.5),   # DOJI closing INSIDE POI zone
        (100.5, 100.55, 99.7, 99.8),    # bear
        (99.8, 99.85, 98.9, 99.0),      # bear
        (99.0, 99.05, 98.1, 98.2),      # bear
    ]
    return make_candles(specs)


def flat_candles():
    """15 tiny doji-ish candles -> NO signal."""
    return make_candles([(100.0, 100.05, 99.95, 100.01)] * 15)


def insert_db_candles(db, asset, candles):
    """Insert DB-shaped candles (Dhaka datetime) into the DB's
    candles table (stored as UTC ISO)."""
    for c in candles:
        dhaka = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S")
        utc = (dhaka - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M:%S")
        db._execute(
            "INSERT OR IGNORE INTO candles (asset, ts, open, high, low, close)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (asset, utc, c["O"], c["H"], c["L"], c["C"]))


def to_chart(candles):
    """DB candles -> chart candles (lowercase keys + hhmm)."""
    return [{"datetime": c["datetime"], "hhmm": c["datetime"][11:16],
             "open": c["O"], "high": c["H"], "low": c["L"],
             "close": c["C"]} for c in candles]
