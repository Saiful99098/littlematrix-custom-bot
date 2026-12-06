"""Candlestick chart screenshots, drawn locally from DB candles.

No paid API, no network — the bot draws the chart itself with
Pillow and sends it as a Telegram photo. Used by Live Auto Signal
(the signal screenshot and the result screenshot, with a tick on a
winning candle and a cross on a losing one) and by the Loss Candle
report. Candles are normalized dicts (see signal_engine.
normalize_candle): {"datetime", "hhmm", "open", "high", "low",
"close"}.
"""
from __future__ import annotations

import io

BG = (22, 22, 26)        # dark ash, like the candle viewer
GRID = (58, 58, 68)
TEXT = (237, 238, 242)
MUTED = (154, 156, 168)
GREEN = (34, 197, 94)
RED = (244, 63, 94)
AMBER = (245, 158, 11)
WICK = (200, 200, 210)

# Strategy overlays — the mentor's drawings, on the dark ash chart.
TEAL = (45, 212, 191)        # POI/OB zone (mentor's teal rectangles)
TEAL_FILL_ALPHA = 70         # zone fill — see-through, candles stay visible
TEAL_LINE_ALPHA = 200        # zone border
TREND_COLOR = AMBER          # trend line through the swing
SWING_HIGH_DOT = (251, 191, 36)   # amber dot + tick on a swing high
SWING_LOW_DOT = (96, 165, 250)    # light-blue dot + tick on a swing low
DISP_OUTLINE = (255, 255, 255)    # white border on displacement candles

WATERMARK_TEXT = "LITTLE MATRIX"
# Very light — just barely visible (alpha ~0.10), so the watermark
# never distracts from the chart (the owner, 2026-11-30, Fix 49).
WATERMARK_ALPHA = 26


def chart_title(title):
    """Chart title with the QUOTEX brand suffix (Fix 49): every
    chart title ends with " QUOTEX" — the signal line
    "CADCHF-OTC 16:24 M1 PUT" becomes
    "CADCHF-OTC 16:24 M1 PUT QUOTEX". None/empty titles stay as-is,
    and a title that already ends with " QUOTEX" is left alone."""
    if not title:
        return title
    if title.endswith(" QUOTEX"):
        return title
    return f"{title} QUOTEX"


def _draw_watermark(img):
    """Straight (horizontal), very light "LITTLE MATRIX" watermark,
    centred on the chart (Fix 49). Drawn on a separate RGBA overlay
    at ~0.10 alpha and composited, so it stays barely visible and
    never distracts from the candles. Returns a new RGB image."""
    from PIL import Image, ImageDraw, ImageFont
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    size = max(28, img.size[0] // 16)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", size)
        except Exception:
            font = ImageFont.load_default()
    bbox = od.textbbox((0, 0), WATERMARK_TEXT, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (img.size[0] - tw) // 2 - bbox[0]
    y = (img.size[1] - th) // 2 - bbox[1]
    od.text((x, y), WATERMARK_TEXT, font=font,
            fill=(255, 255, 255, WATERMARK_ALPHA))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _fmt_price(v):
    """Same price format as the candle viewer: >=1000 -> 2 decimals,
    >=100 -> 3 decimals, else 5 decimals."""
    if abs(v) >= 1000:
        return f"{v:,.2f}"
    if abs(v) >= 100:
        return f"{v:.3f}"
    return f"{v:.5f}"


def _check_mark(draw, cx, y, size, color):
    """A tick (checkmark) drawn with lines, centered at (cx, y)."""
    draw.line([(cx - size, y), (cx - size // 3, y + size),
               (cx + size, y - size)], fill=color, width=4)


def _cross_mark(draw, cx, y, size, color):
    """A cross (X) drawn with lines, centered at (cx, y)."""
    draw.line([(cx - size, y - size), (cx + size, y + size)],
              fill=color, width=4)
    draw.line([(cx - size, y + size), (cx + size, y - size)],
              fill=color, width=4)


def _clamp_idx(i, n):
    """Chart index, or None when it is outside the drawn candles."""
    if isinstance(i, bool):
        return None
    try:
        i = int(i)
    except (TypeError, ValueError):
        return None
    return i if 0 <= i < n else None


def _draw_poi_zone(img, draw, rows, overlays, left, right, top, bottom,
                   slot, y_of):
    """Semi-transparent teal POI/OB rectangle, BEHIND the candles:
    POI candle's high-to-low, from the POI candle to the signal
    candle. Drawn on an RGBA overlay and composited, so the
    candles stay visible through it. Returns (possibly new) img
    and a fresh ImageDraw for it. Missing/invalid zone -> unchanged.
    """
    from PIL import Image, ImageDraw
    if not overlays:
        return img, draw
    hi = overlays.get("poi_high")
    lo = overlays.get("poi_low")
    f = _clamp_idx(overlays.get("poi_from_idx"), len(rows))
    t = _clamp_idx(overlays.get("poi_to_idx"), len(rows))
    if hi is None or lo is None or f is None or t is None or hi <= lo:
        return img, draw
    if t < f:
        f, t = t, f
    x0 = int(left + slot * f)
    x1 = int(left + slot * (t + 1))
    y0 = max(top, min(int(y_of(hi)), bottom))
    y1 = max(top, min(int(y_of(lo)), bottom))
    if y1 <= y0 or x1 <= x0:
        return img, draw
    zone = Image.new("RGBA", img.size, (0, 0, 0, 0))
    zd = ImageDraw.Draw(zone)
    zd.rectangle([x0, y0, x1, y1], fill=TEAL + (TEAL_FILL_ALPHA,),
                 outline=TEAL + (TEAL_LINE_ALPHA,), width=2)
    img = Image.alpha_composite(img.convert("RGBA"), zone).convert("RGB")
    return img, ImageDraw.Draw(img)


def _draw_overlays(draw, rows, overlays, left, slot, top, bottom, y_of,
                   body_w):
    """Trend line, swing marks, displacement outlines — drawn ON TOP
    of the candles. Any missing/invalid element is skipped, so
    partial overlays never crash the chart."""
    if not overlays:
        return
    n = len(rows)

    def cx(i):
        return int(left + slot * (i + 0.5))

    def cy(price):
        return max(top, min(int(y_of(price)), bottom))

    # Trend line through the swing points.
    tl = overlays.get("trend_line")
    if isinstance(tl, dict):
        a, b = tl.get("from"), tl.get("to")
        if (isinstance(a, (list, tuple)) and len(a) == 2
                and isinstance(b, (list, tuple)) and len(b) == 2):
            ia, ib = _clamp_idx(a[0], n), _clamp_idx(b[0], n)
            if ia is not None and ib is not None:
                draw.line([(cx(ia), cy(a[1])), (cx(ib), cy(b[1]))],
                          fill=TREND_COLOR, width=2)
    # Swing high / low: dot + short horizontal tick at the level.
    for key, color in (("swing_high", SWING_HIGH_DOT),
                       ("swing_low", SWING_LOW_DOT)):
        sw = overlays.get(key)
        if isinstance(sw, dict):
            i = _clamp_idx(sw.get("idx"), n)
            if i is not None and sw.get("price") is not None:
                x, y = cx(i), cy(sw["price"])
                draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=color)
                draw.line([(x - 9, y), (x + 9, y)], fill=color, width=2)
    # Displacement candles: white border around the body.
    for i in overlays.get("displacement_idxs") or []:
        j = _clamp_idx(i, n)
        if j is None:
            continue
        c = rows[j]
        y_o, y_c = int(y_of(c["open"])), int(y_of(c["close"]))
        x = cx(j)
        draw.rectangle([x - body_w // 2 - 1, min(y_o, y_c) - 1,
                        x + body_w // 2 + 1, max(y_o, y_c) + 1],
                       outline=DISP_OUTLINE, width=2)


def draw_candles_png(candles, highlight_idx=None, mark=None,
                     title=None, width=720, height=420, marks=None,
                     overlays=None):
    """Draw `candles` (a list of normalized candle dicts) as a PNG.

    `highlight_idx` marks one candle (the signal candle); `mark` is
    "win" (a green tick above it) or "loss" (a red cross above it).
    `marks` is an optional {candle_index: "win"/"loss"} map — a
    small tick (win) or cross (loss) above EVERY marked candle
    (Candle Scan marks each candle by its direction, the owner
    2026-11-29).
    `overlays` (optional, all keys optional) draws the strategy
    elements on the chart, like the mentor draws them in the
    videos: poi_high/poi_low + poi_from_idx/poi_to_idx -> a
    semi-transparent teal POI/OB rectangle; trend_line
    {"from": [idx, price], "to": [idx, price]} -> an amber trend
    line; swing_high/swing_low {"idx", "price"} -> a dot + tick;
    displacement_idxs -> a white border on those candles. Indices
    are in the drawn candle list. Returns the PNG as bytes.
    Raises ValueError when there are no candles to draw."""
    from PIL import Image, ImageDraw

    rows = list(candles or [])
    if not rows:
        raise ValueError("no candles to draw")
    title = chart_title(title)
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    top = 34 if title else 10
    bottom = height - 26
    left = 8
    right = width - 74  # room for price labels
    lo = min(c["low"] for c in rows)
    hi = max(c["high"] for c in rows)
    if hi <= lo:
        hi = lo + 1
    pad = (hi - lo) * 0.08 or 1
    lo -= pad
    hi += pad

    def y_of(price):
        return top + (hi - price) / (hi - lo) * (bottom - top)

    # Horizontal gridlines + price labels.
    for i in range(5):
        price = lo + (hi - lo) * i / 4
        y = int(y_of(price))
        draw.line([(left, y), (right, y)], fill=GRID, width=1)
        draw.text((right + 6, y - 6), _fmt_price(price), fill=MUTED)
    if title:
        draw.text((left, 8), title, fill=TEXT)
    # Candlesticks.
    n = len(rows)
    slot = (right - left) / n
    body_w = max(2, int(slot * 0.7))
    # POI/OB zone behind the candles (semi-transparent teal).
    img, draw = _draw_poi_zone(img, draw, rows, overlays, left, right,
                               top, bottom, slot, y_of)
    for i, c in enumerate(rows):
        cx = int(left + slot * (i + 0.5))
        o, h, l, cl = c["open"], c["high"], c["low"], c["close"]
        color = GREEN if cl > o else (RED if cl < o else AMBER)
        draw.line([(cx, int(y_of(h))), (cx, int(y_of(l)))],
                  fill=WICK, width=1)
        y_o, y_c = int(y_of(o)), int(y_of(cl))
        if y_o == y_c:
            draw.line([(cx - body_w // 2, y_o), (cx + body_w // 2, y_o)],
                      fill=color, width=2)
        else:
            draw.rectangle([cx - body_w // 2, min(y_o, y_c),
                            cx + body_w // 2, max(y_o, y_c)],
                           fill=color)
        if highlight_idx is not None and i == highlight_idx and mark:
            my = int(y_of(h)) - 22
            if mark == "win":
                _check_mark(draw, cx, my, 9, GREEN)
            elif mark == "loss":
                _cross_mark(draw, cx, my, 9, RED)
        elif marks and i in marks:
            # Per-candle mark (Candle Scan): a small tick for an up
            # candle, a small cross for a down candle.
            my = int(y_of(h)) - 14
            if marks[i] == "win":
                _check_mark(draw, cx, my, 6, GREEN)
            elif marks[i] == "loss":
                _cross_mark(draw, cx, my, 6, RED)
    # Strategy overlays on top of the candles: trend line, swing
    # high/low dots, displacement candle borders.
    _draw_overlays(draw, rows, overlays, left, slot, top, bottom, y_of,
                   body_w)
    # Time labels: first, middle, last.
    for i in (0, n // 2, n - 1):
        hhmm = rows[i].get("hhmm", "")
        if not hhmm:
            continue
        cx = int(left + slot * (i + 0.5))
        draw.text((max(left, min(cx - 14, right - 30)), height - 20),
                  hhmm, fill=MUTED)
    # Last close price, bottom-right.
    last = rows[-1]
    draw.text((right + 6, bottom - 6), _fmt_price(last["close"]),
              fill=GREEN if last["close"] >= last["open"] else RED)
    # Fix 49: straight, very light "LITTLE MATRIX" watermark.
    img = _draw_watermark(img)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
