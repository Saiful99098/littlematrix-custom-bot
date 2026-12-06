"""Chart PNG tests — bytes produced, watermark, errors, overlays."""
import io

import pytest
from PIL import Image

from custombot.chart import WATERMARK_ALPHA, draw_candles_png
from custombot.strategy import analyze

from conftest import put_setup_candles, to_chart


def _teal_pixels(png_bytes):
    """Pixels of the semi-transparent teal POI zone: blended teal
    over the dark background is ~(28, 74, 71) — green-ish blue,
    unlike candles (green G~197), gridlines (grey) or the amber
    trend line. Returns [(x, y), ...]."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    out = []
    w, h = img.size
    px = img.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if 60 <= g <= 130 and b > r + 10 and g >= b - 5:
                out.append((x, y))
    return out


def test_chart_png_bytes():
    png = draw_candles_png(to_chart(put_setup_candles()),
                           highlight_idx=11,
                           title="USDEGP-OTC 10:08 M1 PUT")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"  # PNG magic
    assert len(png) > 1000  # a real chart, not an empty image


def test_chart_with_full_overlays():
    """A PUT signal's overlays draw on the chart — valid PNG."""
    sig = analyze(put_setup_candles(), 3)
    assert sig is not None
    png = draw_candles_png(to_chart(put_setup_candles()),
                           highlight_idx=11, overlays=sig["overlays"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 1000


def test_chart_poi_rectangle_inside_chart_area():
    """The teal POI rectangle is visible and its pixels all fall
    inside the chart area (top=10, bottom=height-26, no title)."""
    sig = analyze(put_setup_candles(), 3)
    png = draw_candles_png(to_chart(put_setup_candles()),
                           overlays=sig["overlays"])
    teal = _teal_pixels(png)
    assert teal, "no teal POI-zone pixels found on the chart"
    height = 420
    for x, y in teal:
        assert 10 <= y <= height - 26, (x, y)


def test_chart_overlays_partial_never_crash():
    """Partial overlays — only a POI zone, only a trend line, an
    empty dict, or None — all draw a valid chart."""
    candles = to_chart(put_setup_candles())
    partials = [
        {"poi_high": 101.1, "poi_low": 99.9,
         "poi_from_idx": 8, "poi_to_idx": 11},
        {"trend_line": {"from": [8, 101.1], "to": [11, 99.05]}},
        {"swing_high": {"idx": 8, "price": 101.1}},
        {"displacement_idxs": [9, 10, 11]},
        {},
        None,
    ]
    for ov in partials:
        png = draw_candles_png(candles, overlays=ov)
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(png) > 1000


def test_chart_overlays_out_of_range_ignored():
    """Overlay indices outside the drawn candles are ignored,
    not a crash — and an inverted POI zone draws nothing."""
    candles = to_chart(put_setup_candles())
    bad = {"poi_high": 101.1, "poi_low": 99.9,
           "poi_from_idx": 999, "poi_to_idx": -5,
           "swing_high": {"idx": 999, "price": 101.1},
           "trend_line": {"from": [999, 101.1], "to": [-1, 99.0]},
           "displacement_idxs": [999, -3]}
    png = draw_candles_png(candles, overlays=bad)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    inverted = {"poi_high": 99.9, "poi_low": 101.1,
                "poi_from_idx": 8, "poi_to_idx": 11}
    png = draw_candles_png(candles, overlays=inverted)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_chart_png_30_candles():
    candles = to_chart(put_setup_candles() * 4)[:30]
    png = draw_candles_png(candles)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 1000


def test_chart_empty_raises():
    with pytest.raises(ValueError):
        draw_candles_png([])


def test_watermark_is_very_faint():
    # Straight, horizontal, barely-visible watermark (alpha ~26).
    assert WATERMARK_ALPHA <= 30
