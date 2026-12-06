"""Scanner + resolver tests — signal, dedupe, WIN/LOSS + MTG1."""
from datetime import datetime

from custombot.database import DHAKA
from custombot import scanner

from conftest import insert_db_candles, put_setup_candles


def _now(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=DHAKA)


def test_scan_sends_put_signal_with_chart(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    db.set_expiry(111, 3)
    items = scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))
    assert len(items) == 1
    item = items[0]
    assert item["signal"]["direction"] == "PUT"
    assert item["signal"]["asset"] == "EURUSD_otc"
    assert item["signal"]["expiry_minutes"] == 3
    assert item["chat_ids"] == [111]
    assert item["png"][:8] == b"\x89PNG\r\n\x1a\n"
    lines = item["caption"].split("\n\n")
    assert lines[1] == "Pair: EURUSD-OTC 📊"
    assert lines[2] == "Direction: PUT 📉"
    assert lines[3] == "Time: 10:11 (UTC+6 Dhaka) 🕐"
    assert lines[6] == "Confidence : — 🏆"  # no history yet
    assert db.count_signals_today() == 1


def test_scan_chart_carries_strategy_overlays(db):
    """The sent chart is drawn with the strategy's overlays
    (POI zone, swing points, displacement candles, trend line),
    remapped to the drawn chart window."""
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    items = scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))
    assert len(items) == 1
    ov = items[0]["overlays"]
    assert ov is not None
    assert ov["poi_high"] == 101.1
    assert ov["poi_low"] == 99.9
    assert ov["poi_high"] > ov["poi_low"]
    assert ov["poi_candle_idx"] == 8
    assert ov["swing_low"] == {"idx": 5, "price": 99.0}
    assert ov["swing_high"] == {"idx": 8, "price": 101.1}
    assert ov["displacement_idxs"] == [9, 10, 11]
    assert ov["trend_line"] == {"from": [8, 101.1], "to": [11, 99.05]}
    assert ov["signal_idx"] == 11


def test_scan_dedupe_one_signal_per_asset_per_5min(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    assert len(scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))) == 1
    # Same minute again, and 2 minutes later: deduped.
    assert scanner.scan_once(db, now=_now("2026-12-06 10:11:45")) == []
    assert scanner.scan_once(db, now=_now("2026-12-06 10:13:30")) == []


def test_scan_skips_stale_asset(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    # Last candle 10:11, now 10:23 -> stale, no scan.
    assert scanner.scan_once(db, now=_now("2026-12-06 10:23:00")) == []


def test_scan_no_users_no_signal(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    # No users registered: nothing to send, nothing stored.
    assert scanner.scan_once(db, now=_now("2026-12-06 10:14:30")) == []
    assert db.count_signals_today() == 0


def test_scan_respects_expiry_choice(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    db.set_expiry(111, 5)
    items = scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))
    assert len(items) == 1
    assert items[0]["signal"]["expiry_minutes"] == 5
    assert items[0]["chat_ids"] == [111]


def _scan_and_exit(db, exit_candle, mtg_candle=None, now_resolve=None):
    """Scan a PUT signal, then add exit (+MTG1) candles and resolve."""
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    items = scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))
    assert len(items) == 1
    sig = items[0]["signal"]
    insert_db_candles(db, "EURUSD_otc", [exit_candle])
    if mtg_candle is not None:
        insert_db_candles(db, "EURUSD_otc", [mtg_candle])
    msgs = scanner.resolve_pending(db, now=_now(now_resolve))
    assert len(msgs) == 1
    assert msgs[0]["chat_ids"] == [111]
    return sig, msgs[0]["text"]


def test_resolve_win(db):
    exit_win = {"time": 0, "datetime": "2026-12-06 10:14:00",
                "H": 98.0, "L": 97.0, "O": 98.0, "C": 97.5}
    sig, text = _scan_and_exit(db, exit_win, now_resolve="2026-12-06 10:14:30")
    assert "Result: ✅ WIN" in text
    assert db.get_result(sig["id"])["result"] == "WIN"


def test_resolve_loss_with_mtg1_win(db):
    # PUT @98.0: exit 10:14 closes UP (LOSS), next minute 10:15
    # closes back DOWN below entry -> MTG1 WIN.
    exit_loss = {"time": 0, "datetime": "2026-12-06 10:14:00",
                 "H": 98.6, "L": 98.0, "O": 98.0, "C": 98.5}
    mtg_win = {"time": 0, "datetime": "2026-12-06 10:15:00",
               "H": 98.5, "L": 97.4, "O": 98.5, "C": 97.6}
    sig, text = _scan_and_exit(db, exit_loss, mtg_win,
                               now_resolve="2026-12-06 10:15:30")
    assert "Result: ❌ LOSS" in text
    assert "Martingale MTG1: ✅ WIN 🔄" in text
    res = db.get_result(sig["id"])
    assert res["result"] == "LOSS"
    assert res["mtg1_result"] == "WIN"


def test_resolve_loss_with_mtg1_loss(db):
    exit_loss = {"time": 0, "datetime": "2026-12-06 10:14:00",
                 "H": 98.6, "L": 98.0, "O": 98.0, "C": 98.5}
    mtg_loss = {"time": 0, "datetime": "2026-12-06 10:15:00",
                "H": 98.9, "L": 98.4, "O": 98.5, "C": 98.8}
    sig, text = _scan_and_exit(db, exit_loss, mtg_loss,
                               now_resolve="2026-12-06 10:15:30")
    assert "Result: ❌ LOSS" in text
    assert "Martingale MTG1: ❌ LOSS 🔄" in text
    assert db.get_result(sig["id"])["mtg1_result"] == "LOSS"


def test_resolve_pending_before_expiry(db):
    insert_db_candles(db, "EURUSD_otc", put_setup_candles())
    db.upsert_user(111, 111)
    scanner.scan_once(db, now=_now("2026-12-06 10:14:30"))
    # 10:12 — expiry (10:14) has not passed yet: no result.
    assert scanner.resolve_pending(db, now=_now("2026-12-06 10:12:00")) == []
