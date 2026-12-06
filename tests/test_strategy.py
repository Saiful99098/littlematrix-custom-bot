"""Strategy v1 tests (copied engine, same rules as the app backend)."""
from custombot.strategy import analyze, analyze_with_reason, outcome_at

from conftest import (flat_candles, mirror, mitigated_poi_candles,
                      no_bos_candles, put_setup_candles)


def test_put_signal_carries_overlay_drawing_info():
    """The PUT signal carries everything the chart needs to draw:
    POI zone, swing points, displacement candles, trend line."""
    sig, note = analyze_with_reason(put_setup_candles(), 3)
    assert sig is not None, note
    ov = sig["overlays"]
    assert ov["setup"] == "poi_break_displacement"
    assert ov["signal_idx"] == 11
    assert ov["poi_high"] == 101.1
    assert ov["poi_low"] == 99.9
    assert ov["poi_high"] > ov["poi_low"]
    assert ov["poi_candle_idx"] == 8
    assert ov["poi_from_idx"] == 8
    assert ov["poi_to_idx"] == 11
    assert ov["swing_low"] == {"idx": 5, "price": 99.0}
    assert ov["swing_high"] == {"idx": 8, "price": 101.1}
    assert ov["displacement_idxs"] == [9, 10, 11]
    assert ov["trend_line"] == {"from": [8, 101.1], "to": [11, 99.05]}


def test_call_signal_carries_overlay_drawing_info():
    sig, note = analyze_with_reason(mirror(put_setup_candles()), 3)
    assert sig is not None, note
    ov = sig["overlays"]
    assert ov["setup"] == "poi_break_displacement"
    assert ov["signal_idx"] == 11
    assert ov["poi_high"] == 100.1
    assert ov["poi_low"] == 98.9
    assert ov["poi_high"] > ov["poi_low"]
    assert ov["poi_candle_idx"] == 8
    assert ov["swing_high"] == {"idx": 5, "price": 101.0}
    assert ov["swing_low"] == {"idx": 8, "price": 98.9}
    assert ov["displacement_idxs"] == [9, 10, 11]
    assert ov["trend_line"] == {"from": [8, 98.9], "to": [11, 100.95]}


def test_put_displacement_poi_break():
    sig, note = analyze_with_reason(put_setup_candles(), 3)
    assert sig is not None, note
    assert sig["direction"] == "PUT"
    assert sig["setup"] == "poi_break_displacement"
    assert sig["expiry_minutes"] == 3
    assert sig["entry_price"] == 98.0
    assert sig["entry_time"] == "2026-12-06 10:11:00"


def test_call_is_mirror_of_put():
    sig, note = analyze_with_reason(mirror(put_setup_candles()), 3)
    assert sig is not None, note
    assert sig["direction"] == "CALL"
    assert sig["setup"] == "poi_break_displacement"
    assert sig["entry_price"] == 102.0


def test_no_signal_when_no_bos_and_no_poi_break():
    sig, note = analyze_with_reason(no_bos_candles(), 3)
    assert sig is None
    assert "no setup" in note


def test_no_signal_when_poi_mitigated():
    sig, note = analyze_with_reason(mitigated_poi_candles(), 3)
    assert sig is None
    assert "no setup" in note


def test_no_signal_flat_market():
    sig, note = analyze_with_reason(flat_candles(), 3)
    assert sig is None


def test_not_enough_candles():
    sig, note = analyze_with_reason(flat_candles()[:5], 3)
    assert sig is None
    assert "not enough candles" in note


def test_outcome_at_win_loss_doji():
    base = put_setup_candles()
    # Entry 10:11 PUT @98.0; exit candle at +3 min (10:14).
    exit_win = {"time": 0, "datetime": "2026-12-06 10:14:00",
                "H": 98.0, "L": 97.0, "O": 98.0, "C": 97.5}
    exit_loss = dict(exit_win, C=98.5, H=98.6, L=98.0, O=98.0)
    exit_doji = dict(exit_win, C=98.0)
    assert outcome_at(base + [exit_win], "2026-12-06 10:11:00", 3,
                      "PUT", 98.0) == "WIN"
    assert outcome_at(base + [exit_loss], "2026-12-06 10:11:00", 3,
                      "PUT", 98.0) == "LOSS"
    assert outcome_at(base + [exit_doji], "2026-12-06 10:11:00", 3,
                      "PUT", 98.0) == "DOJI"
    assert outcome_at(base, "2026-12-06 10:11:00", 3,
                      "PUT", 98.0) == "pending"
