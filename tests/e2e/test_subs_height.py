"""tests/e2e/test_subs_height.py — how low the subtitles stand is one rule everywhere on step 2: the ready looks («Швидко»),
the styles, templates, the safe zone, a split screen and clips nobody opened, on the phone and in the render."""
import json

import vertical_render as vr
from backend import db, server
from tests.e2e.conftest import PROJECT_ID, expect_saved
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_more, vx_tab, wait_for
from tests.test_autoframe import QUIET, TALK, two_shot

from .test_quick_looks import frame
from .test_step2_layout import open_step2


def cap(page):
    """The height on the phone and on the slider (they must agree)."""
    top, slider = page.evaluate("[parseFloat(document.getElementById('vxCap').style.top), Number(document.getElementById('vxPos').value)]")
    assert abs(top - slider) <= 0.5
    return top


def rendered(page):
    """The height the server renders this clip with, for the settings on the phone."""
    opts = vr.normalize_opts(page.evaluate("() => JSON.parse(JSON.stringify(Vertical.state().opts))"))
    c = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")
    proj = db.get_project(PROJECT_ID)
    layout = vr.plan_layout(server._auto_frame_faces(PROJECT_ID, proj, c, opts), opts["frame"], c["end_sec"] - c["start_sec"])
    return vr.caption_pos(opts, vr.finish_layout(layout, opts))


def test_every_look_and_style_stands_low(page, studio, project):
    open_step2(page, studio)
    for v in ("auto", "blur"):
        frame(page, v)
        for q in page.evaluate("[...document.querySelectorAll('#vxQuick button')].map((b) => b.dataset.q)"):
            page.click(f"#vxQuick button[data-q='{q}']")
            assert cap(page) >= 78 and cap(page) == rendered(page), (v, q)
    frame(page, "auto")
    page.click("#vxQuick button[data-q='talk']")
    vx_tab(page, "style")
    for s in vr.CAPTION_STYLES:
        page.click(f"#vxStyle button[data-v='{s}']")
        assert cap(page) == 80 == rendered(page), s
    # an app with a tall bottom panel: the default goes just above it, and back
    for net, want in (("reels", 78), ("tiktok", 80), ("shorts", 78), ("off", 80)):
        page.evaluate("(n) => VxSafe.set(n)", net)
        assert cap(page) == want == rendered(page), net
    assert not page.errors


def test_split_screen_seam_also_for_a_template_under_the_mouse(page, studio, project, monkeypatch):
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):  # an earlier test's fake faces
        f.unlink()
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": two_shot(0, 25, TALK, QUIET)})
    for t in db.list_vertical_templates():
        db.delete_vertical_template(t["name"])
    db.save_vertical_template("Без висоти", {"style": "one", "mode": "auto", "frame": "auto"})
    try:
        keep_first_clip()
        open_editor(page, studio)
        page.click("#edMode button[data-m='vx']")
        vx_tab(page, "frame")
        page.click("#vxSecOpen")
        page.locator("#vxSecTiles button[data-v='both']").click()
        page.wait_for_function("document.getElementById('vxCap').style.top === '50%'")
        assert rendered(page) == 50
        page.click("#vxSecDone")
        page.click("#vxQuick button[data-q='talk']")
        assert cap(page) == 50 == rendered(page)
        page.click("#vxTplBtn")
        page.locator("#vxTmMine button[data-use='Без висоти']").hover()
        page.wait_for_function("document.getElementById('vxPhone').className.includes('vx-s-one')")
        assert page.evaluate("document.getElementById('vxCap').style.top") == "50%"
        assert not page.errors
    finally:
        db.delete_vertical_template("Без висоти")
        for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):
            f.unlink()


def test_clips_nobody_opened_get_the_same_look_in_the_archive(page, studio, project):
    first, second = sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])[:2]
    for c in (first, second):
        db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="keep", vertical_opts={})
    page.add_init_script("localStorage.setItem('studio-vertical-template', %s)" % json.dumps(json.dumps({"style": "one", "frame": "blur", "pos": 74})))
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    assert cap(page) == 74
    with expect_saved(page, timeout=180000):
        vx_more(page, "#vxZip")
        page.click("#vxDlSubs")

    def looks():
        return [(c["vertical_opts"].get("style"), c["vertical_opts"].get("pos")) for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep"]
    assert wait_for(page, lambda: looks() == [("one", 74.0)] * 2), looks()
    assert not page.errors
