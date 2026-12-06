"""Confidence % — historical win rate of the SAME setup.

Never claims 100%. When there is not enough history, returns None
and the API says so (the app must show "not enough history"
instead of a made-up number).

Two sources, in order:
1. Past bot signals (bot_signals + bot_signal_results) for the
   same asset + setup over the last 30 days.
2. Backtest over the last 3 days of DB candles: re-run the
   strategy on rolling windows, check each past occurrence's
   outcome at +expiry minutes. This works from day one, before
   the app has sent any signal.

Results are cached per (asset, setup, direction) for 1 hour —
the backtest scans thousands of windows and must not run on
every API call.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from . import config
from .database import DHAKA, UTC
from .strategy import analyze, outcome_at

_CACHE = {}
_CACHE_TTL = 3600


def _backtest_win_rate(db, asset, setup, direction, expiry_minutes,
                       days=3):
    """Re-run the strategy on the last `days` of candles.

    Returns (wins, total)."""
    now_utc = datetime.now(UTC)
    start_utc = now_utc - timedelta(days=days)
    candles = db.get_candles_range(asset, start_utc, now_utc)
    if len(candles) < 60:
        return 0, 0
    wins = total = 0
    # Rolling windows ending at each candle (step 1). Window = the
    # last 60 candles, same lookback the live scanner uses.
    for end in range(60, len(candles) - expiry_minutes):
        window = candles[end - 60:end]
        sig = analyze(window, expiry_minutes)
        if sig is None or sig["setup"] != setup \
                or sig["direction"] != direction:
            continue
        total += 1
        res = outcome_at(candles, sig["entry_time"], expiry_minutes,
                         direction, sig["entry_price"])
        if res == "WIN":
            wins += 1
    return wins, total


def confidence_for(db, asset, setup, direction, expiry_minutes=None):
    """Confidence % (0-100) or None when history is too thin.

    MIN_HISTORY_FOR_CONFIDENCE (default 5) past occurrences are
    needed before any number is shown.
    """
    expiry_minutes = expiry_minutes or config.SIGNAL_EXPIRY_MINUTES
    key = (asset, setup, direction, expiry_minutes)
    now = time.monotonic()
    cached = _CACHE.get(key)
    if cached is not None and now - cached[0] < _CACHE_TTL:
        return cached[1]
    wins, total = db.history_win_rate(asset, setup, days=30)
    if total < config.MIN_HISTORY_FOR_CONFIDENCE:
        wins, total = _backtest_win_rate(db, asset, setup, direction,
                                         expiry_minutes)
    result = None
    if total >= config.MIN_HISTORY_FOR_CONFIDENCE:
        result = round(wins / total * 100, 1)
    _CACHE[key] = (now, result)
    return result


def clear_cache():
    _CACHE.clear()
