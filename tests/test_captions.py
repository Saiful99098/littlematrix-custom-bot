"""Caption format tests — exact lines, blank lines, Dhaka time."""
from pathlib import Path

from custombot.captions import (display_asset, format_result_caption,
                                format_signal_caption)


def test_signal_caption_exact_layout():
    cap = format_signal_caption("USDEGP_otc", "10:17", "CALL", 75)
    lines = cap.split("\n\n")
    assert lines == [
        "💎 — AUTO LIVE SIGNAL • QUOTEX — 💎",
        "Pair: USDEGP-OTC 📊",
        "Direction: CALL 📈",
        "Time: 10:17 (UTC+6 Dhaka) 🕐",
        "Timeframe: M1 ⚡",
        "Martingale: MTG1 🔄",
        "Confidence : 75% 🏆",
        "@LittleMatrix 👑",
    ]


def test_signal_caption_put_direction_emoji():
    cap = format_signal_caption("EURUSD_otc", "09:05", "PUT", 82.5)
    lines = cap.split("\n\n")
    assert lines[2] == "Direction: PUT 📉"
    assert lines[6] == "Confidence : 82.5% 🏆"


def test_signal_caption_no_history_shows_dash():
    cap = format_signal_caption("USDEGP_otc", "10:17", "CALL", None)
    lines = cap.split("\n\n")
    assert lines[6] == "Confidence : — 🏆"
    assert "100%" not in cap  # never a fake number


def test_result_caption_win():
    cap = format_result_caption("USDEGP_otc", "10:17", "CALL", "WIN",
                                expiry_minutes=3)
    lines = cap.split("\n\n")
    assert lines[0] == "💎 — SIGNAL RESULT • QUOTEX — 💎"
    assert lines[1] == "Pair: USDEGP-OTC 📊"
    assert lines[4] == "Timeframe: M3 ⚡"
    assert lines[5] == "Result: ✅ WIN"
    assert lines[-1] == "@LittleMatrix 👑"


def test_result_caption_loss_with_mtg1_win():
    cap = format_result_caption("USDEGP_otc", "10:17", "PUT", "LOSS",
                                "WIN", expiry_minutes=5)
    lines = cap.split("\n\n")
    assert lines[5] == "Result: ❌ LOSS"
    assert lines[6] == "Martingale MTG1: ✅ WIN 🔄"
    assert lines[4] == "Timeframe: M5 ⚡"


def test_result_caption_loss_with_mtg1_loss():
    cap = format_result_caption("USDEGP_otc", "10:17", "PUT", "LOSS",
                                "LOSS", expiry_minutes=3)
    assert "Martingale MTG1: ❌ LOSS 🔄" in cap.split("\n\n")


def test_result_caption_win_has_no_mtg1_line():
    cap = format_result_caption("USDEGP_otc", "10:17", "CALL", "WIN")
    assert "Martingale MTG1" not in cap


def test_display_asset():
    assert display_asset("USDEGP_otc") == "USDEGP-OTC"
    assert display_asset("EURUSD") == "EURUSD"
    assert display_asset("BTCUSD-OTC") == "BTCUSD-OTC"


def test_no_saiful_in_user_facing_text():
    """The name 'Saiful' must not appear anywhere in the bot."""
    root = Path(__file__).resolve().parent.parent / "custombot"
    for name in ("handlers.py", "captions.py", "scanner.py", "main.py",
                 "strategy.py", "chart.py"):
        assert "Saiful" not in (root / name).read_text(), name
