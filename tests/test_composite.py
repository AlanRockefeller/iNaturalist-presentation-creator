import zipfile

import pytest
from pptx import Presentation

from app.composite import (
    DEFAULT_ASPECT, MAX_BAND_IN, SLIDE_H_IN, SLIDE_W_IN, aspect, band_height, chunks, composite_layout,
    justified_rows, wrapped_lines,
)
from app.models import AnnotationSettings, CompositeSettings
from app.presentation import build_slide_plan, write_pptx
from app.project import load_project, project_to_json
from tests.test_presentation import _deck, _images, _pictures

LINES = [{"field": "scientific", "text": "X", "italic": True, "size": 28},
         {"field": "observer", "text": "Photo: A", "italic": False, "size": 18}]


# ---------------------------------------------------------------- layout maths

@pytest.mark.parametrize("aspects", [
    [4 / 3, 2 / 3], [1, 1, 1], [16 / 9, 3 / 4, 1, 4 / 3], [6, 0.2], [1.5] * 9, [0.75] * 5 + [1.78] * 2,
])
@pytest.mark.parametrize("gap", [0, 0.08, 0.22])
def test_justified_rows_fit_keep_order_and_aspect(aspects, gap):
    W, H = 13.0, 6.0
    cells = justified_rows(aspects, W, H, gap)
    assert len(cells) == len(aspects)
    eps = 1e-9
    for (x, y, w, h), a in zip(cells, aspects):
        assert x >= -eps and y >= -eps and x + w <= W + eps and y + h <= H + eps
        assert abs(w / h - a) < 1e-9  # whole photo: nothing to crop
    # Reading order: left to right in a row, rows top to bottom.
    for (x1, y1, w1, h1), (x2, y2, *_ ) in zip(cells, cells[1:]):
        assert (abs(y2 - y1) < eps and x2 >= x1 + w1 + gap - eps) or y2 >= y1 + h1 + gap - eps
    # Nothing overlaps.
    for i, (x1, y1, w1, h1) in enumerate(cells):
        for x2, y2, w2, h2 in cells[i + 1:]:
            assert x1 + w1 <= x2 + eps or x2 + w2 <= x1 + eps or y1 + h1 <= y2 + eps or y2 + h2 <= y1 + eps


def test_justified_rows_picks_the_largest_split():
    # Two portraits side by side beat two stacked rows on a wide slide.
    (a, b) = justified_rows([2 / 3, 2 / 3], 13.0, 6.0, 0)
    assert a[1] == b[1] and a[3] == pytest.approx(6.0)
    # Four landscape photos: a 2 x 2 grid is larger than one row of four.
    cells = justified_rows([4 / 3] * 4, 13.0, 6.0, 0)
    assert len({round(c[1], 6) for c in cells}) == 2


def test_one_photo_fills_like_a_single_slide():
    (x, y, w, h), = justified_rows([4 / 3], 13.333, 7.5, 0)
    assert h == pytest.approx(7.5) and x == pytest.approx((13.333 - 10) / 2)


def test_chunks_are_even():
    assert [len(c) for c in chunks(list(range(7)), 6)] == [4, 3]
    assert [len(c) for c in chunks(list(range(12)), 6)] == [6, 6]
    assert [len(c) for c in chunks(list(range(3)), 6)] == [3]
    assert [len(c) for c in chunks(list(range(20)), 50)] == [7, 7, 6]  # never more than 9
    assert chunks([], 6) == []
    assert sum(chunks(list(range(13)), 4), []) == list(range(13))


def test_unknown_or_odd_sizes():
    assert aspect(None, 300) == aspect(0, 0) == aspect("x", 1) == DEFAULT_ASPECT
    assert aspect(100000, 1) == 10.0


def test_layout_leaves_the_caption_band_free():
    lay = composite_layout([(4000, 3000), (2000, 3000), (3000, 3000)], LINES, "wide")
    assert lay["band"] == pytest.approx(band_height(LINES) / SLIDE_H_IN)
    for c in lay["cells"]:
        assert c["y"] + c["h"] <= 1 - lay["band"] + 1e-9
        assert c["x"] >= 0 and c["x"] + c["w"] <= 1 + 1e-9
        assert abs((c["w"] * SLIDE_W_IN) / (c["h"] * SLIDE_H_IN) - [4 / 3, 2 / 3, 1][lay["cells"].index(c)]) < 1e-9
    assert composite_layout([(1, 1), (1, 1)], [], "none")["band"] == 0


def test_long_captions_get_a_taller_band_then_smaller_text():
    long = [{"field": "location", "text": "word " * 40, "italic": False, "size": 18}]
    assert wrapped_lines("word " * 40, 18) >= 2
    assert band_height(long) > band_height([{**long[0], "text": "short"}])
    lay = composite_layout([(1, 1), (1, 1)], long, "thin")
    assert lay["lines"] == long  # fits as it is
    huge = [{"field": f, "text": "x" * 300, "italic": f == "scientific", "size": 28 if f == "scientific" else 18}
            for f in ("scientific", "common_name", "date", "location", "observer", "rarity")]
    lay = composite_layout([(1, 1), (1, 1)], huge, "thin")
    assert lay["band"] * SLIDE_H_IN <= MAX_BAND_IN + 1e-9
    assert all(a["size"] < b["size"] for a, b in zip(lay["lines"], huge))
    assert band_height(lay["lines"]) <= MAX_BAND_IN + 1e-9
    for c in lay["cells"]:
        assert c["y"] + c["h"] <= 1 - lay["band"] + 1e-9


# ---------------------------------------------------------------- plan

def _with(pr, mode="composite", layout=None, **kw):
    settings = pr.settings.model_copy(update={"composite": CompositeSettings(mode=mode, **kw)})
    states = [s.model_copy(update={"layout": layout}) if s.id == 1 else s for s in pr.observations]
    return pr.model_copy(update={"settings": settings, "observations": states})


def test_plan_composite_modes():
    pr, obs = _deck()
    plan = build_slide_plan(_with(pr, "separate"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title"] + ["image"] * 5

    plan = build_slide_plan(_with(pr, "composite"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title", "composite", "image", "image"]
    comp = plan["slides"][1]
    assert [p["photo_id"] for p in comp["photos"]] == [101, 102, 103]
    assert comp["observation_id"] == 1 and comp["frame"] == "none" and comp["lines"]
    assert plan["counts"]["composites"] == 1 and plan["counts"]["images"] == 5
    assert plan["counts"]["total"] == 4

    plan = build_slide_plan(_with(pr, "composite_then_singles"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title", "composite", "image", "image", "image", "image", "image"]
    assert plan["counts"]["images"] == 8


def test_card_layout_beats_the_default_and_one_photo_stays_single():
    pr, obs = _deck()
    plan = build_slide_plan(_with(pr, "separate", layout="composite"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title", "composite", "image", "image"]
    plan = build_slide_plan(_with(pr, "composite", layout="separate"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title"] + ["image"] * 5
    st = [s.model_copy(update={"selected_photo_ids": [102]}) if s.id == 1 else s for s in pr.observations]
    plan = build_slide_plan(_with(pr.model_copy(update={"observations": st}), "composite"), obs)
    assert [s["kind"] for s in plan["slides"]] == ["title", "image", "image", "image"]


def test_max_per_slide_spills_and_order_follows_photo_order():
    pr, obs = _deck()
    st = [s.model_copy(update={"photo_order": [103, 101]}) if s.id == 1 else s for s in pr.observations]
    pr = pr.model_copy(update={"observations": st})
    plan = build_slide_plan(_with(pr, "composite", max_per_slide=2), obs)
    comps = [s for s in plan["slides"] if s["kind"] == "composite"]
    assert [[p["photo_id"] for p in c["photos"]] for c in comps] == [[103, 101], [102]]
    # 3 photos at most 2 a slide: 2 + 1, and the lone one is still a composite slide.
    assert len(comps) == 2


def test_composite_settings_round_trip_and_defaults():
    pr, _ = _deck()
    data = project_to_json(_with(pr, "composite_then_singles", layout="separate", gap="wide", frame="white"))
    again = load_project(data)
    assert again.settings.composite == CompositeSettings(mode="composite_then_singles", gap="wide", frame="white")
    assert next(s for s in again.observations if s.id == 1).layout == "separate"
    plain = project_to_json(pr)
    assert all("layout" not in o for o in plain["observations"])
    with pytest.raises(Exception):
        CompositeSettings(max_per_slide=12)


# ---------------------------------------------------------------- pptx

@pytest.mark.parametrize("gap", ["none", "thin", "wide"])
@pytest.mark.parametrize("frame", ["none", "white"])
def test_pptx_composite_never_crops_and_keeps_the_band_free(tmp_path, gap, frame):
    pr, obs = _deck({"annotations": AnnotationSettings(common_name=True, observer=True)})
    pr = _with(pr, "composite", gap=gap, frame=frame)
    st = [s.model_copy(update={"rotations": {102: 90}}) if s.id == 1 else s for s in pr.observations]
    pr = pr.model_copy(update={"observations": st})
    plan = build_slide_plan(pr, obs)
    out = tmp_path / "deck.pptx"
    write_pptx(plan, _images(tmp_path, obs), None, out)
    prs = Presentation(str(out))
    assert len(prs.slides) == len(plan["slides"]) == 4
    slide, spec = prs.slides[1], plan["slides"][1]
    pics = _pictures(slide)
    assert len(pics) == 3
    sw, sh = prs.slide_width, prs.slide_height
    dims = {101: (4000, 3000), 102: (2000, 3000), 103: (3000, 3000)}
    band_top = sh - spec["band"] * sh
    for pic, p in zip(pics, spec["photos"]):
        w, h = dims[p["photo_id"]]
        assert pic.crop_left == pic.crop_right == pic.crop_top == pic.crop_bottom == 0
        assert abs(pic.width / pic.height - w / h) < 0.01  # the frame is the unturned photo
        assert pic.image.size == (w, h)
        # The shown (turned) extent stays inside its cell and above the caption.
        turned = p["rotation"] in (90, 270)
        vw, vh = (pic.height, pic.width) if turned else (pic.width, pic.height)
        cx, cy = pic.left + pic.width / 2, pic.top + pic.height / 2
        c = p["cell"]
        assert cx - vw / 2 >= c["x"] * sw - 2 and cx + vw / 2 <= (c["x"] + c["w"]) * sw + 2
        assert cy - vh / 2 >= c["y"] * sh - 2 and cy + vh / 2 <= (c["y"] + c["h"]) * sh + 2
        assert cy + vh / 2 <= band_top + 2
        if frame == "white":
            assert str(pic.line.color.rgb) == "FFFFFF"
    box = next(s for s in slide.shapes if s.has_text_frame and s.name == "Annotation")
    assert box.top >= band_top - 2 and box.top + box.height <= sh
    notes = slide.notes_slide.notes_text_frame.text
    assert notes.count("https://www.inaturalist.org/observations/1") == 1
    credits = [line for line in notes.split("\n") if "alice" in line.lower() and "CC" in line]
    assert len(credits) == len(set(credits)) >= 1  # each different credit once
    with zipfile.ZipFile(out) as z:
        assert b"favorite" not in b"".join(z.read(n).lower() for n in z.namelist() if n.endswith(".xml"))


def test_composite_and_singles_share_the_downloads(tmp_path):
    pr, obs = _deck()
    plan = build_slide_plan(_with(pr, "composite_then_singles"), obs)
    out = tmp_path / "deck.pptx"
    write_pptx(plan, _images(tmp_path, obs), None, out)
    prs = Presentation(str(out))
    assert [len(_pictures(s)) for s in prs.slides] == [0, 3, 1, 1, 1, 1, 1]


def test_composite_skips_a_missing_photo(tmp_path):
    pr, obs = _deck()
    plan = build_slide_plan(_with(pr, "composite"), obs)
    imgs = _images(tmp_path, obs)
    del imgs[102]
    res = write_pptx(plan, imgs, None, tmp_path / "deck.pptx")
    assert res["skipped"] == 1
    prs = Presentation(str(tmp_path / "deck.pptx"))
    assert len(_pictures(prs.slides[1])) == 2
