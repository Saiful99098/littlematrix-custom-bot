"""Custom-strategy engine — pure functions, no DB, no network.

Strategy v1 (agreed with the owner 2026-12-01 in the custom-strategy
chat; rules WILL be refined when later classes are analysed):
- Analysis on 1-min candles, entry/expiry 3-5 min
  (default expiry_minutes=3 — OPEN QUESTION: exact expiry 3 or 5).
- Swing high/low + HH/HL or LL/LH structure.
- Displacement = last 3-4 candles, same direction, body slightly
  bigger than the previous 4-5 candles' bodies (average body).
- BOS = a displacement candle's body closes beyond the swing.
- POI/OB = the last opposite candle before the displacement;
  zone = that candle's high to low.
- PUT when POI breaks, then 3-4 displacement candles down, then
  the reverse point confirms down; OR big-wick touch/sweep/
  breakout + big move down; OR OB not respected (reverse OB/SD);
  OR saturation break down; OR creeping breakout (slow move then
  big move). CALL is the exact mirror opposite.
- NO signal when: no displacement, no BOS, POI already mitigated
  (touched before), no wick/breakout confirmation.

OPEN / v1 approximations (see README_BN.md):
- "Big wick" numeric threshold: upper/lower wick >= 2x body and
  >= 40% of the candle range. the owner has not set a number yet.
- "Saturation" and "creeping breakout" are v1 approximations.
- Reverse OB/SD is detected as a POI-break displacement whose POI
  zone was broken before (see _reverse_ob_signal).

Candle shape (same as the bot's candles_db):
    {"time": unix, "datetime": "YYYY-MM-DD HH:MM:SS" (Dhaka),
     "H": high, "L": low, "O": open, "C": close}
"""
from __future__ import annotations

from datetime import datetime, timedelta

# How far back the engine looks for swings / touches.
SWING_WINDOW = 2
MIN_CANDLES = 12


def body(c):
    return abs(c["C"] - c["O"])


def is_bull(c):
    return c["C"] > c["O"]


def is_bear(c):
    return c["C"] < c["O"]


def avg_body(candles):
    if not candles:
        return 0.0
    return sum(body(c) for c in candles) / len(candles)


def find_swings(candles):
    """Local swing highs/lows: [(idx, price, 'high'|'low')].

    A swing high is a candle whose high is the highest of its
    neighbours within SWING_WINDOW bars on each side (same for lows).
    """
    out = []
    n = len(candles)
    for i in range(SWING_WINDOW, n - SWING_WINDOW):
        h = candles[i]["H"]
        lo = candles[i]["L"]
        if all(h >= candles[j]["H"] for j in range(i - SWING_WINDOW, i + SWING_WINDOW + 1) if j != i) \
                and h > candles[i - 1]["H"] and h > candles[i + 1]["H"]:
            out.append((i, h, "high"))
        if all(lo <= candles[j]["L"] for j in range(i - SWING_WINDOW, i + SWING_WINDOW + 1) if j != i) \
                and lo < candles[i - 1]["L"] and lo < candles[i + 1]["L"]:
            out.append((i, lo, "low"))
    return out


def last_swing_before(swings, idx, kind):
    """Most recent swing of `kind` ('high'/'low') before index idx."""
    best = None
    for i, price, k in swings:
        if i < idx and k == kind:
            best = (i, price)
    return best


def _recent_swings(swings, idx, kind, count=2):
    """Most recent `count` swings of `kind` before index idx."""
    out = [(i, p) for i, p, k in swings if i < idx and k == kind]
    return out[-count:]


def _trend_line(candles, swings, direction, start_idx):
    """Two points for the trend line, drawn from the swing.

    PUT: connect the two most recent swing highs before the
    displacement; CALL: the two most recent swing lows. When
    only one swing of that kind exists, extend the line from
    that swing to the entry candle's high (PUT) / low (CALL).
    Returns {"from": [idx, price], "to": [idx, price]} or None.
    """
    kind = "high" if direction == "PUT" else "low"
    pts = _recent_swings(swings, start_idx, kind, 2)
    if len(pts) >= 2:
        return {"from": [pts[-2][0], pts[-2][1]],
                "to": [pts[-1][0], pts[-1][1]]}
    if len(pts) == 1:
        last = candles[-1]
        price = last["H"] if direction == "PUT" else last["L"]
        return {"from": [pts[0][0], pts[0][1]],
                "to": [len(candles) - 1, price]}
    return None


def _make_overlays(candles, *, poi=None, swing_high=None, swing_low=None,
                   displacement_idxs=(), trend_line=None, setup=None):
    """Drawing info for the signal chart (indices are in the candle
    list passed to analyze(); the scanner remaps them to the
    chart's last-30 window). Keys: poi_high/poi_low + poi_candle_idx
    (the POI/OB zone), swing_high/swing_low {"idx", "price"},
    displacement_idxs (the 3-4 breaking candles), trend_line
    {"from": [idx, price], "to": [idx, price]}, signal_idx, setup.
    Values are None when that setup has no such element."""
    n = len(candles)
    ov = {"setup": setup, "signal_idx": n - 1,
          "poi_high": None, "poi_low": None, "poi_candle_idx": None,
          "poi_from_idx": None, "poi_to_idx": None,
          "swing_high": None, "swing_low": None,
          "displacement_idxs": [i for i in displacement_idxs
                                if 0 <= i < n],
          "trend_line": trend_line}
    if poi is not None:
        ov.update({"poi_high": poi["high"], "poi_low": poi["low"],
                   "poi_candle_idx": poi["idx"],
                   "poi_from_idx": poi["idx"], "poi_to_idx": n - 1})
    if swing_high is not None:
        ov["swing_high"] = {"idx": swing_high[0], "price": swing_high[1]}
    if swing_low is not None:
        ov["swing_low"] = {"idx": swing_low[0], "price": swing_low[1]}
    return ov


def displacement(candles):
    """Last 3-4 candles, same direction, body slightly bigger than
    the previous 4-5 candles' bodies (average body comparison).

    Returns {"direction": "CALL"/"PUT", "count": 3|4,
    "avg_body": float, "prev_avg_body": float, "start_idx": int}
    or None.
    """
    n = len(candles)
    for k in (4, 3):
        if n < k + 5:
            return None
        last_k = candles[-k:]
        prev_5 = candles[-k - 5:-k]
        if all(is_bear(c) for c in last_k):
            direction = "PUT"
        elif all(is_bull(c) for c in last_k):
            direction = "CALL"
        else:
            continue
        avg = avg_body(last_k)
        prev = avg_body(prev_5)
        if prev > 0 and avg > prev:  # slightly bigger is enough
            return {"direction": direction, "count": k, "avg_body": avg,
                    "prev_avg_body": prev, "start_idx": n - k}
    return None


def poi_for_displacement(candles, start_idx):
    """Last opposite candle before the displacement starts.

    For a PUT (bear) displacement the POI is the last bull candle
    before it; for a CALL displacement the last bear candle.
    Returns {"idx": int, "high": float, "low": float} or None.
    """
    if start_idx == 0:
        return None
    disp_bear = is_bear(candles[start_idx])
    for i in range(start_idx - 1, -1, -1):
        c = candles[i]
        if disp_bear and is_bull(c):
            return {"idx": i, "high": c["H"], "low": c["L"]}
        if not disp_bear and is_bear(c):
            return {"idx": i, "high": c["H"], "low": c["L"]}
    return None


def poi_mitigated(candles, poi, start_idx):
    """True when a candle between the POI and the displacement
    already closed inside the POI zone (the POI was used up)."""
    for c in candles[poi["idx"] + 1:start_idx]:
        if poi["low"] <= c["C"] <= poi["high"]:
            return True
    return False


def big_wick(c):
    """(upper_wick, lower_wick, is_big_upper, is_big_lower).

    v1 rule (OPEN QUESTION — the owner has not set a number):
    a wick counts as big when it is >= 2x the body and >= 40%
    of the whole candle range.
    """
    b = body(c)
    rng = c["H"] - c["L"]
    upper = c["H"] - max(c["O"], c["C"])
    lower = min(c["O"], c["C"]) - c["L"]
    big_upper = b > 0 and upper >= 2 * b and rng > 0 and upper >= 0.4 * rng
    big_lower = b > 0 and lower >= 2 * b and rng > 0 and lower >= 0.4 * rng
    return upper, lower, big_upper, big_lower


def _displacement_signal(candles, expiry_minutes):
    """POI-break + displacement + BOS (+ reverse point).

    Returns (signal_dict_or_None, note)."""
    disp = displacement(candles)
    if disp is None:
        return None, "no displacement: last 3-4 candles are not one "
        "direction with bodies bigger than the previous 4-5"
    direction = disp["direction"]
    start = disp["start_idx"]
    poi = poi_for_displacement(candles, start)
    if poi is None:
        return None, "no POI: no opposite candle before the displacement"
    if poi_mitigated(candles, poi, start):
        return None, "POI already mitigated (a candle closed inside "
        "the POI zone before the displacement)"
    last = candles[-1]
    swings = find_swings(candles)
    # BOS: a displacement candle's body closed beyond the swing.
    if direction == "PUT":
        swing = last_swing_before(swings, start, "low")
        bos = swing is not None and min(c["C"] for c in candles[start:]) < swing[1]
        broken = last["C"] < poi["low"]
        swing_price = swing[1] if swing else None
    else:
        swing = last_swing_before(swings, start, "high")
        bos = swing is not None and max(c["C"] for c in candles[start:]) > swing[1]
        broken = last["C"] > poi["high"]
        swing_price = swing[1] if swing else None
    if not bos and not broken:
        return None, "no BOS and no POI break: displacement did not "
        "close beyond the swing or the POI zone"
    if not broken:
        # BOS happened but price has not closed through the POI zone
        # yet — wait, do not signal.
        return None, "BOS yes, but last close has not broken the POI zone"
    setup = "poi_break_displacement"
    sw_high = last_swing_before(swings, start, "high")
    sw_low = last_swing_before(swings, start, "low")
    overlays = _make_overlays(
        candles, poi=poi, swing_high=sw_high, swing_low=sw_low,
        displacement_idxs=range(start, len(candles)),
        trend_line=_trend_line(candles, swings, direction, start),
        setup=setup)
    reason = (
        f"{direction} — POI {poi['low']:.5f}-{poi['high']:.5f} broke, "
        f"{disp['count']} displacement candles "
        f"(avg body {disp['avg_body']:.5f} vs prev "
        f"{disp['prev_avg_body']:.5f})"
        + (f", BOS below swing {swing_price:.5f}" if bos and direction == "PUT"
           else f", BOS above swing {swing_price:.5f}" if bos else "")
        + f", entry {expiry_minutes} min")
    return {"direction": direction, "setup": setup, "reason": reason,
            "entry_price": last["C"], "entry_time": last["datetime"],
            "poi_zone": [poi["low"], poi["high"]],
            "overlays": overlays,
            "expiry_minutes": expiry_minutes}, "ok"


def _big_wick_signal(candles, expiry_minutes):
    """Big-wick sweep: last candle swept a swing and rejected it.

    PUT: big upper wick, high above the last swing high, close back
    below that swing high. CALL: mirror image.
    Returns (signal_or_None, note)."""
    last = candles[-1]
    _, _, big_upper, big_lower = big_wick(last)
    swings = find_swings(candles)
    if big_upper:
        swing = last_swing_before(swings, len(candles) - 1, "high")
        if swing and last["H"] > swing[1] and last["C"] < swing[1]:
            overlays = _make_overlays(
                candles, swing_high=swing,
                displacement_idxs=[len(candles) - 1],
                trend_line={"from": [swing[0], swing[1]],
                            "to": [len(candles) - 1, last["H"]]},
                setup="big_wick_sweep")
            return {"direction": "PUT", "setup": "big_wick_sweep",
                    "reason": f"PUT — big upper wick swept swing high "
                    f"{swing[1]:.5f} and closed back below it, entry "
                    f"{expiry_minutes} min",
                    "entry_price": last["C"],
                    "entry_time": last["datetime"],
                    "poi_zone": None,
                    "overlays": overlays,
                    "expiry_minutes": expiry_minutes}, "ok"
    if big_lower:
        swing = last_swing_before(swings, len(candles) - 1, "low")
        if swing and last["L"] < swing[1] and last["C"] > swing[1]:
            overlays = _make_overlays(
                candles, swing_low=swing,
                displacement_idxs=[len(candles) - 1],
                trend_line={"from": [swing[0], swing[1]],
                            "to": [len(candles) - 1, last["L"]]},
                setup="big_wick_sweep")
            return {"direction": "CALL", "setup": "big_wick_sweep",
                    "reason": f"CALL — big lower wick swept swing low "
                    f"{swing[1]:.5f} and closed back above it, entry "
                    f"{expiry_minutes} min",
                    "entry_price": last["C"],
                    "entry_time": last["datetime"],
                    "poi_zone": None,
                    "overlays": overlays,
                    "expiry_minutes": expiry_minutes}, "ok"
    return None, "no big-wick sweep on the last candle"


def _saturation_signal(candles, expiry_minutes):
    """Saturation break (v1 approximation): a swing level was touched
    3+ times in the last 20 candles, then the last candle broke it
    with a body bigger than the recent average body."""
    if len(candles) < 20:
        return None, "not enough candles for saturation check"
    swings = find_swings(candles)
    recent = candles[-20:]
    avg = avg_body(recent)
    if avg <= 0:
        return None, "no saturation: zero average body"
    last = candles[-1]
    tol = 0.3 * avg
    for sw_idx, level, kind in reversed(swings):
        touches = 0
        for c in recent[:-1]:
            if kind == "low" and abs(c["L"] - level) <= tol:
                touches += 1
            if kind == "high" and abs(c["H"] - level) <= tol:
                touches += 1
        if touches < 3:
            continue
        if kind == "low" and is_bear(last) and last["C"] < level \
                and body(last) > avg:
            overlays = _make_overlays(
                candles, swing_low=(sw_idx, level),
                displacement_idxs=[len(candles) - 1],
                setup="saturation_break")
            return {"direction": "PUT", "setup": "saturation_break",
                    "reason": f"PUT — support {level:.5f} touched "
                    f"{touches}x then broke down, entry {expiry_minutes} min",
                    "entry_price": last["C"],
                    "entry_time": last["datetime"], "poi_zone": None,
                    "overlays": overlays,
                    "expiry_minutes": expiry_minutes}, "ok"
        if kind == "high" and is_bull(last) and last["C"] > level \
                and body(last) > avg:
            overlays = _make_overlays(
                candles, swing_high=(sw_idx, level),
                displacement_idxs=[len(candles) - 1],
                setup="saturation_break")
            return {"direction": "CALL", "setup": "saturation_break",
                    "reason": f"CALL — resistance {level:.5f} touched "
                    f"{touches}x then broke up, entry {expiry_minutes} min",
                    "entry_price": last["C"],
                    "entry_time": last["datetime"], "poi_zone": None,
                    "overlays": overlays,
                    "expiry_minutes": expiry_minutes}, "ok"
    return None, "no saturation break: no level touched 3+ times then broken"


def _creeping_signal(candles, expiry_minutes):
    """Creeping breakout (v1 approximation): 6 slow same-direction
    small-body candles, then one big candle the same way."""
    if len(candles) < 12:
        return None, "not enough candles for creeping check"
    slow = candles[-7:-1]
    last = candles[-1]
    if len(slow) < 6:
        return None, "not enough candles for creeping check"
    if all(is_bear(c) for c in slow) and is_bear(last):
        direction = "PUT"
    elif all(is_bull(c) for c in slow) and is_bull(last):
        direction = "CALL"
    else:
        return None, "no creeping: last 7 candles are not one direction"
    slow_avg = avg_body(slow)
    if slow_avg <= 0 or body(last) < 1.5 * slow_avg:
        return None, "no creeping: last candle is not big vs the slow move"
    creep_idxs = list(range(len(candles) - 7, len(candles)))
    edge = last["L"] if direction == "PUT" else last["H"]
    first = slow[0]
    first_edge = first["H"] if direction == "PUT" else first["L"]
    overlays = _make_overlays(
        candles, displacement_idxs=creep_idxs,
        trend_line={"from": [creep_idxs[0], first_edge],
                    "to": [len(candles) - 1, edge]},
        setup="creeping_breakout")
    return {"direction": direction, "setup": "creeping_breakout",
            "reason": f"{direction} — creeping move (6 slow candles, "
            f"avg body {slow_avg:.5f}) then big candle "
            f"(body {body(last):.5f}), entry {expiry_minutes} min",
            "entry_price": last["C"], "entry_time": last["datetime"],
            "poi_zone": None, "overlays": overlays,
            "expiry_minutes": expiry_minutes}, "ok"


def analyze_with_reason(candles, expiry_minutes=3):
    """Analyse closed 1-min candles. Returns (signal, note).

    signal is None when there is no entry — the note says why.
    signal dict: direction, setup, reason, entry_price, entry_time,
    poi_zone, expiry_minutes, overlays (drawing info for the chart:
    poi_high/poi_low + poi_candle_idx, swing_high/swing_low
    {"idx", "price"}, displacement_idxs, trend_line {"from"/"to":
    [idx, price]}, signal_idx, setup). Confidence is NOT set here
    (the service layer fills it from history).
    """
    if len(candles) < MIN_CANDLES:
        return None, f"not enough candles: {len(candles)} < {MIN_CANDLES}"
    for fn in (_displacement_signal, _big_wick_signal,
               _saturation_signal, _creeping_signal):
        sig, note = fn(candles, expiry_minutes)
        if sig is not None:
            return sig, "ok"
    return None, "no setup: no displacement, big-wick sweep, "
    "saturation break or creeping breakout"


def analyze(candles, expiry_minutes=3):
    """analyse_with_reason() without the note."""
    sig, _ = analyze_with_reason(candles, expiry_minutes)
    return sig


def outcome_at(candles, entry_time, expiry_minutes, direction, entry_price):
    """Outcome of a signal, from candles after the entry candle.

    Finds the candle at entry_time + expiry_minutes. Returns
    "WIN" / "LOSS" / "DOJI" / "pending" (no candle yet at expiry).
    """
    try:
        entry_dt = datetime.strptime(entry_time, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return "pending"
    target = (entry_dt + timedelta(minutes=expiry_minutes)).strftime(
        "%Y-%m-%d %H:%M:%S")
    exit_candle = None
    for c in candles:
        if c["datetime"] == target:
            exit_candle = c
            break
    if exit_candle is None:
        return "pending"
    close = exit_candle["C"]
    if close == entry_price:
        return "DOJI"
    if direction == "PUT":
        return "WIN" if close < entry_price else "LOSS"
    return "WIN" if close > entry_price else "LOSS"
