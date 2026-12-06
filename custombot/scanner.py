"""Auto Live scanner + result resolver — sync, DB-only, testable.

The scanner runs once a minute (just after each candle closes):
it reads the last 60 1-min candles per OTC asset from the DB,
runs the custom strategy, and returns an "outbox" — a list of
items the async bot layer sends as photo messages. Nothing here
touches Telegram or Quotex.

Rules:
- Only OTC assets with a fresh last candle (<= 5 min old).
- One scan per expiry value in use (3 / 5) — each user gets
  signals in the expiry THEY chose after /start.
- Dedupe: max 1 signal per asset per SIGNAL_DEDUPE_MINUTES.
- Cap: MAX_SIGNALS_PER_HOUR overall.
- Confidence: past win rate of the same setup; None when the
  history is too thin (the caption then shows "—").
- Result: after the chosen expiry minutes the exit candle
  decides WIN / LOSS / DOJI. On a LOSS the NEXT candle is
  checked for the MTG1 recovery (same direction) and reported.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from . import config
from .captions import display_asset, format_result_caption, format_signal_caption
from .chart import draw_candles_png
from .confidence import confidence_for
from .database import DHAKA, UTC
from .strategy import analyze, outcome_at

logger = logging.getLogger("littlematrix_custom_bot.scanner")

# Last scan info, read by /status.
LAST_SCAN = {"at": None, "assets": 0, "signals": 0}

# A candle older than this is stale — the asset is not ticking.
STALE_MINUTES = 5


def _dhaka_dt(s):
    """Dhaka 'YYYY-MM-DD HH:MM:SS' -> aware Dhaka datetime."""
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=DHAKA)


def _to_chart(candles):
    """DB candles -> chart candles (lowercase keys + hhmm)."""
    out = []
    for c in candles:
        out.append({"datetime": c["datetime"],
                    "hhmm": c["datetime"][11:16],
                    "open": c["O"], "high": c["H"],
                    "low": c["L"], "close": c["C"]})
    return out


def _remap_overlays(overlays, offset, n_chart):
    """Strategy overlays (indices in the full lookback window) ->
    chart overlays (indices in the drawn last-N window). The
    chart shows candles[-CHART_CANDLES:], so every index shifts
    by `offset`. Elements falling outside the drawn window are
    dropped; no overlays -> None (plain chart)."""
    if not overlays:
        return None

    def shift(idx):
        if idx is None:
            return None
        try:
            j = int(idx) - offset
        except (TypeError, ValueError):
            return None
        return j if 0 <= j < n_chart else None

    out = {"setup": overlays.get("setup"),
           "signal_idx": shift(overlays.get("signal_idx")),
           "poi_high": overlays.get("poi_high"),
           "poi_low": overlays.get("poi_low"),
           "poi_candle_idx": shift(overlays.get("poi_candle_idx")),
           "displacement_idxs": [j for j in (
               shift(i) for i in overlays.get("displacement_idxs") or [])
               if j is not None]}
    f = shift(overlays.get("poi_from_idx"))
    t = shift(overlays.get("poi_to_idx"))
    # The POI rectangle spans POI candle -> signal candle; if the
    # POI candle itself is outside the drawn window, start the
    # rectangle at the window's left edge instead of dropping it.
    if overlays.get("poi_high") is not None and t is not None:
        out["poi_from_idx"] = f if f is not None else 0
        out["poi_to_idx"] = t
    else:
        out["poi_from_idx"] = None
        out["poi_to_idx"] = None
        out["poi_high"] = None
        out["poi_low"] = None
    for key in ("swing_high", "swing_low"):
        sw = overlays.get(key)
        if isinstance(sw, dict):
            j = shift(sw.get("idx"))
            out[key] = ({"idx": j, "price": sw.get("price")}
                        if j is not None else None)
        else:
            out[key] = None
    tl = overlays.get("trend_line")
    if isinstance(tl, dict):
        a, b = tl.get("from"), tl.get("to")
        if (isinstance(a, (list, tuple)) and len(a) == 2
                and isinstance(b, (list, tuple)) and len(b) == 2):
            ia, ib = shift(a[0]), shift(b[0])
            out["trend_line"] = ({"from": [ia, a[1]], "to": [ib, b[1]]}
                                 if ia is not None and ib is not None
                                 else None)
        else:
            out["trend_line"] = None
    else:
        out["trend_line"] = None
    return out


def scan_once(db, now=None):
    """One scan pass. Returns a list of outbox items:

    {"signal": {...}, "chat_ids": [...], "png": bytes,
     "caption": str}
    """
    now = now or datetime.now(DHAKA)
    users = db.active_users()
    expiries = sorted({u["expiry_minutes"] for u in users}) \
        or [config.DEFAULT_EXPIRY_MINUTES]
    by_expiry = {e: [u["chat_id"] for u in users
                     if u["expiry_minutes"] == e] for e in expiries}
    assets = [a for a in db.get_assets() if a.endswith("_otc")]
    outbox = []
    scanned = 0
    for asset in assets:
        candles = db.get_recent_candles(asset, config.LOOKBACK_CANDLES)
        if len(candles) < 12:
            continue
        last_dt = _dhaka_dt(candles[-1]["datetime"])
        if (now - last_dt) > timedelta(minutes=STALE_MINUTES):
            continue
        scanned += 1
        for expiry in expiries:
            sig, note = _analyze(candles, expiry)
            if sig is None:
                continue
            if db.count_signals_since(60, now) >= config.MAX_SIGNALS_PER_HOUR:
                logger.info("scanner: hourly cap %d reached, stopping",
                            config.MAX_SIGNALS_PER_HOUR)
                LAST_SCAN.update({"at": now.strftime("%Y-%m-%d %H:%M:%S"),
                                  "assets": scanned, "signals": len(outbox)})
                return outbox
            if db.recent_signal(asset, config.SIGNAL_DEDUPE_MINUTES, now):
                logger.info("scanner: %s deduped (signal in last %d min)",
                            asset, config.SIGNAL_DEDUPE_MINUTES)
                continue
            try:
                conf = confidence_for(db, asset, sig["setup"],
                                      sig["direction"], expiry)
            except Exception as exc:  # never block a signal on confidence
                logger.warning("scanner: confidence failed for %s: %s",
                               asset, exc)
                conf = None
            chat_ids = by_expiry.get(expiry, [])
            if not chat_ids:
                continue  # nobody chose this expiry: nothing to send
            signal_id = db.insert_signal(
                asset, sig["direction"], sig["setup"], sig["reason"],
                conf, expiry, sig["entry_price"], sig["entry_time"])
            if signal_id is None:  # duplicate (asset, entry_time)
                continue
            signal = db.get_signal(signal_id)
            for chat_id in chat_ids:
                db.record_delivery(signal_id, chat_id)
            hhmm = sig["entry_time"][11:16]
            chart = _to_chart(candles[-config.CHART_CANDLES:])
            offset = len(candles) - len(chart)
            chart_overlays = _remap_overlays(sig.get("overlays"), offset,
                                             len(chart))
            png = draw_candles_png(
                chart, highlight_idx=len(chart) - 1,
                title=f"{display_asset(asset)} {hhmm} M1 "
                      f"{sig['direction']}",
                overlays=chart_overlays)
            caption = format_signal_caption(asset, hhmm, sig["direction"],
                                            conf, mtg1=True)
            outbox.append({"signal": signal, "chat_ids": chat_ids,
                           "png": png, "caption": caption,
                           "overlays": chart_overlays})
            logger.info("scanner: signal %s %s %s %s conf=%s",
                        asset, sig["direction"], hhmm, sig["setup"], conf)
    LAST_SCAN.update({"at": now.strftime("%Y-%m-%d %H:%M:%S"),
                      "assets": scanned, "signals": len(outbox)})
    return outbox


def _analyze(candles, expiry):
    """Strategy analyse, never raising into the scan loop."""
    try:
        return analyze(candles, expiry), "ok"
    except Exception as exc:
        logger.warning("scanner: strategy failed: %s", exc)
        return None, str(exc)


def resolve_pending(db, now=None):
    """Resolve pending signals whose expiry has passed.

    Returns a list of {"signal": {...}, "chat_ids": [...],
    "text": str} result messages to send."""
    now = now or datetime.now(DHAKA)
    outbox = []
    for sig in db.pending_signals():
        entry_dt = _dhaka_dt(sig["entry_time"])
        exit_dt = entry_dt + timedelta(minutes=sig["expiry_minutes"])
        if now < exit_dt:
            continue
        start_utc = (entry_dt - timedelta(minutes=1)).astimezone(UTC)
        end_utc = (exit_dt + timedelta(minutes=3)).astimezone(UTC)
        candles = db.get_candles_range(sig["asset"], start_utc, end_utc)
        result = outcome_at(candles, sig["entry_time"],
                            sig["expiry_minutes"], sig["direction"],
                            sig["entry_price"])
        if result == "pending":
            if now > exit_dt + timedelta(minutes=10):
                db.set_result(sig["id"], "NO DATA")
                logger.info("resolver: %s %s NO DATA (no exit candle)",
                            sig["asset"], sig["entry_time"])
            continue
        exit_price = None
        exit_str = exit_dt.strftime("%Y-%m-%d %H:%M:%S")
        for c in candles:
            if c["datetime"] == exit_str:
                exit_price = c["C"]
                break
        mtg1_result = None
        if result == "LOSS":
            mtg = outcome_at(candles, sig["entry_time"],
                             sig["expiry_minutes"] + 1, sig["direction"],
                             sig["entry_price"])
            if mtg in ("WIN", "LOSS"):
                mtg1_result = mtg
        db.set_result(sig["id"], result, exit_price, mtg1_result)
        chat_ids = db.get_deliveries(sig["id"])
        text = format_result_caption(
            sig["asset"], sig["entry_time"][11:16], sig["direction"],
            result, mtg1_result, sig["expiry_minutes"])
        outbox.append({"signal": sig, "chat_ids": chat_ids, "text": text})
        logger.info("resolver: %s %s %s -> %s (MTG1 %s)",
                    sig["asset"], sig["entry_time"], sig["direction"],
                    result, mtg1_result)
    return outbox
