"""Signal + result captions — plain Unicode emojis only.

No premium-emoji dependency: this bot must render the same on
every client, including channel posts via the Bot API.

Signal layout (Fix 89 style from BLUE FISH PRIME auto_live.py:
one blank line between EVERY line, @LittleMatrix at the bottom):

    💎 — AUTO LIVE SIGNAL • QUOTEX — 💎

    Pair: USDEGP-OTC 📊

    Direction: CALL 📈

    Time: 10:17 (UTC+6 Dhaka) 🕐

    Timeframe: M1 ⚡

    Martingale: MTG1 🔄

    Confidence : 75% 🏆

    @LittleMatrix 👑

`confidence` is a 0-100 number, or None when there is not
enough history — then the line reads "Confidence : —" (never a
fake number).
"""
from __future__ import annotations

from .database import normalize_asset_name


def display_asset(asset):
    """DB form 'USDEGP_otc' -> display form 'USDEGP-OTC'."""
    a = normalize_asset_name(asset)
    if a.endswith("_otc"):
        return a[:-4] + "-OTC"
    return a


def format_signal_caption(asset, hhmm, direction, confidence=None,
                          mtg1=True):
    """Auto Live SIGNAL caption. `hhmm` is the Dhaka time "HH:MM".
    `confidence` is 0-100 (float/int) or None."""
    martingale = "MTG1" if mtg1 else "—"
    direction_emoji = "📈" if direction == "CALL" else "📉"
    if confidence is None:
        conf_line = "Confidence : — 🏆"
    else:
        conf_line = f"Confidence : {confidence:g}% 🏆"
    lines = [
        "💎 — AUTO LIVE SIGNAL • QUOTEX — 💎",
        f"Pair: {display_asset(asset)} 📊",
        f"Direction: {direction} {direction_emoji}",
        f"Time: {hhmm} (UTC+6 Dhaka) 🕐",
        "Timeframe: M1 ⚡",
        f"Martingale: {martingale} 🔄",
        conf_line,
        "@LittleMatrix 👑",
    ]
    return "\n\n".join(lines)


def format_result_caption(asset, hhmm, direction, result,
                          mtg1_result=None, expiry_minutes=3):
    """Result message after the expiry minutes.

    result: "WIN" / "LOSS" / "DOJI". When result is LOSS,
    mtg1_result ("WIN" / "LOSS" / None) reports the MTG1
    recovery candle (the next minute, same direction)."""
    if result == "WIN":
        result_line = "Result: ✅ WIN"
    elif result == "LOSS":
        result_line = "Result: ❌ LOSS"
    else:
        result_line = "Result: ➖ DOJI"
    lines = [
        "💎 — SIGNAL RESULT • QUOTEX — 💎",
        f"Pair: {display_asset(asset)} 📊",
        f"Direction: {direction} {'📈' if direction == 'CALL' else '📉'}",
        f"Time: {hhmm} (UTC+6 Dhaka) 🕐",
        f"Timeframe: M{expiry_minutes} ⚡",
        result_line,
    ]
    if result == "LOSS" and mtg1_result is not None:
        if mtg1_result == "WIN":
            lines.append("Martingale MTG1: ✅ WIN 🔄")
        else:
            lines.append("Martingale MTG1: ❌ LOSS 🔄")
    lines.append("@LittleMatrix 👑")
    return "\n\n".join(lines)
