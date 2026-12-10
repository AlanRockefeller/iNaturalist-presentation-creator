"""Composite slides: several photos of one observation on one slide.

Pure layout maths, no I/O. ``build_slide_plan()`` calls ``composite_layout()``
and puts the result in the plan, so the browser's Preview and ``write_pptx()``
place the photos in the same cells.

The layout is "justified rows": the photos keep their order and are split into
rows; every photo in a row has the same height and its width follows its
aspect ratio, so nothing is cropped. Of all the ways to split the photos into
rows, the one that shows them largest is used. A caption band at the bottom is
kept free of photos.

Cells are fractions of the slide (x, y, w, h in 0..1). Each photo is fitted
inside its cell again when the deck is written, with the real image size, so a
wrong size in iNaturalist's metadata can only add a little space, never crop.
"""

from __future__ import annotations

from itertools import combinations

SLIDE_W_IN = 12192000 / 914400  # 13.333 in
SLIDE_H_IN = 6858000 / 914400   # 7.5 in

GAPS_IN = {"none": 0.0, "thin": 0.08, "wide": 0.22}
DEFAULT_ASPECT = 4 / 3  # when iNaturalist gives no size
LINE_SPACING = 1.2
BAND_TOP_IN = 0.12     # space between the photos and the caption
BAND_BOTTOM_IN = 0.22  # the caption's bottom margin, as on single-photo slides
MAX_PHOTOS = 9
CAPTION_W_IN = SLIDE_W_IN - 2 * 0.30  # the caption box: the slide less its side margins
CHAR_EM = 0.55     # average character width in ems, on the safe side
MAX_BAND_IN = 0.4 * SLIDE_H_IN  # the photos keep at least 60% of the slide
EVENNESS = 0.5  # how much uneven rows are penalised (0 = largest total area only)


def aspect(width, height) -> float:
    try:
        w, h = float(width or 0), float(height or 0)
    except (TypeError, ValueError):
        return DEFAULT_ASPECT
    if w <= 0 or h <= 0:
        return DEFAULT_ASPECT
    return min(max(w / h, 0.1), 10.0)  # panoramas and slivers stay usable


def chunks(items: list, max_per_slide: int) -> list[list]:
    """Split into as few slides as allowed, as evenly as possible
    (7 photos, at most 6 a slide: 4 + 3, not 6 + 1)."""
    n = len(items)
    if n == 0:
        return []
    size = max(1, min(max_per_slide, MAX_PHOTOS))
    parts = -(-n // size)
    base, extra = divmod(n, parts)
    out, start = [], 0
    for i in range(parts):
        end = start + base + (1 if i < extra else 0)
        out.append(items[start:end])
        start = end
    return out


def wrapped_lines(text: str, size: float, width_in: float = CAPTION_W_IN) -> int:
    """How many lines a caption line takes when wrapped at the caption width.
    An estimate on the safe side: Calibri averages under half an em a character."""
    per_line = max(1, int(width_in * 72 / (size * CHAR_EM)))
    return max(1, -(-len(text or "") // per_line))


def band_height(lines: list[dict]) -> float:
    """Height of the caption band in inches (0 without lines), counting the
    lines a long caption wraps onto."""
    if not lines:
        return 0.0
    text = 0.0
    for line in lines:
        size = float(line.get("size") or 18)
        text += wrapped_lines(line.get("text", ""), size) * size * LINE_SPACING / 72
    return BAND_TOP_IN + text + BAND_BOTTOM_IN


def fit_caption(lines: list[dict]) -> list[dict]:
    """The lines, with smaller text if needed so the band stays within
    MAX_BAND_IN: a very long caption shrinks rather than covering the photos."""
    scale = 1.0
    while scale > 0.4 and band_height(_scaled(lines, scale)) > MAX_BAND_IN:
        scale -= 0.05
    return _scaled(lines, scale) if scale < 1.0 else lines


def _scaled(lines: list[dict], scale: float) -> list[dict]:
    return [{**line, "size": round(float(line.get("size") or 18) * scale * 2) / 2} for line in lines]


def _splits(n: int):
    """Every way to cut n photos, in order, into rows: lists of row lengths."""
    for rows in range(1, n + 1):
        for cuts in combinations(range(1, n), rows - 1):
            bounds = (0, *cuts, n)
            yield [bounds[i + 1] - bounds[i] for i in range(rows)]


def justified_rows(aspects: list[float], box_w: float, box_h: float, gap: float) -> list[tuple[float, float, float, float]]:
    """(x, y, w, h) per photo inside a box_w x box_h box, in the box's units.
    Rows of equal height, the photos' order kept, the block centred."""
    n = len(aspects)
    if n == 0 or box_w <= 0 or box_h <= 0:
        return []
    best = None
    for split in _splits(n):
        rows, i = [], 0
        for k in split:
            rows.append(aspects[i:i + k])
            i += k
        # Each row as wide as the box, then the whole block scaled down to fit.
        heights = [(box_w - gap * (len(r) - 1)) / sum(r) for r in rows]
        if any(h <= 0 for h in heights):
            continue
        avail_h = box_h - gap * (len(rows) - 1)
        if avail_h <= 0:
            continue
        scale = min(1.0, avail_h / sum(heights))
        heights = [h * scale for h in heights]
        area = sum(h * h * sum(r) for h, r in zip(heights, rows))
        # Larger photos, with a mild preference for rows of similar height (a
        # row of tiny photos under a row of big ones looks like an accident);
        # then fewer rows.
        score = area * (min(heights) / max(heights)) ** EVENNESS
        key = (round(score, 9), -len(rows))
        if best is None or key > best[0]:
            best = (key, rows, heights)
    if best is None:
        return []
    _, rows, heights = best
    block_h = sum(heights) + gap * (len(rows) - 1)
    y = (box_h - block_h) / 2
    cells = []
    for r, h in zip(rows, heights):
        widths = [a * h for a in r]
        row_w = sum(widths) + gap * (len(r) - 1)
        x = (box_w - row_w) / 2
        for w in widths:
            cells.append((x, y, w, h))
            x += w + gap
        y += h + gap
    return cells


def composite_layout(sizes: list[tuple], lines: list[dict], gap: str = "thin") -> dict:
    """The cells for photos of the given (width, height) sizes, turned as they
    will be shown, and the caption band, as fractions of the slide; and the
    caption lines, made smaller if they would not fit the band."""
    g = GAPS_IN.get(gap, GAPS_IN["thin"])
    lines = fit_caption(lines)
    band = band_height(lines)
    margin = g
    box_w = SLIDE_W_IN - 2 * margin
    box_h = SLIDE_H_IN - margin - (band if band else margin)
    cells = justified_rows([aspect(w, h) for w, h in sizes], box_w, box_h, g)
    return {
        "cells": [{"x": (margin + x) / SLIDE_W_IN, "y": (margin + y) / SLIDE_H_IN,
                   "w": w / SLIDE_W_IN, "h": h / SLIDE_H_IN} for x, y, w, h in cells],
        "band": band / SLIDE_H_IN,
        "lines": lines,
    }
