"""
tests/e2e/test_allframe_ui.py — «Однаково для всіх» in «Весь кадр»: one look (crop, picture zoom, background) goes to every clip
«В роботі» that is in «Весь кадр», clips in other modes stay as they are, and the look is remembered for new clips.
"""
import json

from backend import db
from tests.e2e.conftest import PROJECT_ID

from .test_step2_layout import open_step2

LOOK = {"crop": [0.1, 0.0, 0.8, 0.8], "fit": [0.0, 0.1, 1.5], "bg": {"mode": "color", "c1": "1C3B7A", "dim": 25}}


def _vo(idx):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == idx)["vertical_opts"]


def test_apply_look_to_all_in_progress(page, studio, project):
    clips = sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    me, same, auto, idle = (c["clip_index"] for c in clips)
    open_step2(page, studio)  # the first clip is «В роботі»
    db.update_clip_fields(PROJECT_ID, same, review_status="keep", vertical_opts={"frame": "blur", "style": "none"})
    db.update_clip_fields(PROJECT_ID, auto, review_status="keep", vertical_opts={"frame": "auto"})
    page.reload()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='blur']")
    page.wait_for_function("Vertical.state().opts.frame === 'blur'")
    # the look of this clip
    page.evaluate("(l) => { const o = Vertical.state().opts; Object.assign(o, l); }", LOOK)
    page.evaluate("localStorage.removeItem('studio-vx-allframe-look')")
    page.locator("#vxAllBtn").scroll_into_view_if_needed()
    page.click("#vxAllBtn")
    dlg = page.locator(".ask-dialog")
    dlg.wait_for()
    assert "до 1 кліпу" in dlg.inner_text() and "Ще 1" in dlg.inner_text()  # `same` gets it, `auto` is skipped
    page.locator('.ask-dialog [data-a="yes"]').click()
    page.wait_for_function("document.getElementById('vxAllForget').hidden === false")
    got = _vo(same)
    assert got["crop"] == LOOK["crop"] and got["fit"] == LOOK["fit"] and got["bg"]["c1"] == "1C3B7A" and got["style"] == "none"
    assert "crop" not in _vo(auto) and _vo(auto)["frame"] == "auto"
    assert "crop" not in _vo(idle)
    saved = json.loads(page.evaluate("localStorage.getItem('studio-vx-allframe-look')"))
    assert saved["look"]["crop"] == LOOK["crop"]
    assert not page.errors


def test_new_clip_in_blur_gets_the_remembered_look(page, studio, project):
    open_step2(page, studio)
    page.evaluate("(l) => localStorage.setItem('studio-vx-allframe-look', JSON.stringify({look: l, pid: Editor.state().projectId || ''}))", LOOK)
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='blur']")  # a clip nobody touched
    page.wait_for_function("Vertical.state().opts.crop")
    opts = page.evaluate("Vertical.state().opts")
    assert opts["crop"] == LOOK["crop"] and opts["fit"] == LOOK["fit"] and opts["bg"]["c1"] == "1C3B7A"
    page.evaluate("localStorage.removeItem('studio-vx-allframe-look')")
    assert not page.errors


# ── preview = render for the look that «Застосувати до всіх» writes (crop + picture zoom/position + background colour) ──
import io  # noqa: E402

import pytest  # noqa: E402

from tests.e2e import test_preview_render_golden as golden  # noqa: E402
from tests.e2e.conftest import VIDEO_SEC  # noqa: E402
from tests.e2e.test_source_crop_golden import BLUE, RED, _centroid, clip as boxes_clip  # noqa: E402,F401  (the fixture makes the video with boxes)
from tests.e2e.test_preview_render_golden import AT, CLIP_END, CLIP_START, _render_frame  # noqa: E402

Image = pytest.importorskip("PIL.Image")
PID2 = "e2e_allframe_golden"


def test_applied_look_preview_matches_the_render(page, studio, boxes_clip, monkeypatch):
    boxes_pid = boxes_clip[0]
    video, pid = db.get_project(boxes_pid)["source_path"], f"{PID2}_{boxes_pid}"  # an own id per video shape
    if db.get_project(pid):
        db.delete_project(pid)
    db.create_project(pid, "Однаково золотий", video, VIDEO_SEC)
    db.save_candidate_clips(pid, [{"start": CLIP_START, "end": CLIP_END, "score": 90, "title": "Вигляд", "reason": "", "caption": "", "hashtags": []}])
    db.update_project_status(pid, "ready")
    idx = db.get_candidate_clips(pid)[0]["clip_index"]
    db.update_clip_fields(pid, idx, review_status="keep", vertical_opts={"style": "none", "frame": "blur", **LOOK})
    monkeypatch.setattr(golden, "PID", pid)
    try:
        page.goto(studio["url"] + "/")
        page.locator(".history-item-left", has_text="Однаково золотий").click()
        page.locator("#editor").wait_for(state="visible")
        page.wait_for_function("Editor.state().words > 0")
        page.click("#edMode button[data-m='vx']")
        page.wait_for_function("Vertical.state().layout", timeout=20000)
        page.keyboard.press("f")
        page.wait_for_function("document.querySelector('.vx-screen').classList.contains('fs')")
        page.add_style_tag(content="#vxSafe,#vxSafeNote,#vxGuides,#vxFsBtn,#vxBigPlay,#vxBusy,#vxTSel,#vxPart,#vxMusicBadge"
                                   ",.vx-sel,#vxFitBox{display:none!important} #vxPhone{outline:none!important;box-shadow:none!important;border-radius:0!important}")
        page.evaluate(f"""async () => {{
            const v = document.getElementById('edVideo');
            v.pause();
            v.currentTime = {CLIP_START + AT};
            await new Promise((r) => v.addEventListener('seeked', r, {{ once: true }}));
        }}""")
        page.wait_for_timeout(600)
        shot = Image.open(io.BytesIO(page.locator("#vxPhone").screenshot())).convert("RGB")
        out = _render_frame(page, studio, idx, shot.size)
        shot.save("_bench_allframe_preview.png"); out.save("_bench_allframe_render.png")
        for name, test in (("red", RED), ("blue", BLUE)):
            a, b = _centroid(shot, test), _centroid(out, test)
            assert a and b, f"{name} box missing: preview {a}, render {b}"
            assert abs(a[0] - b[0]) < 0.03 and abs(a[1] - b[1]) < 0.03, f"{name}: preview {a[:2]}, render {b[:2]}"
            assert abs(a[2] - b[2]) / b[2] < 0.15, f"{name} size: preview {a[2]}, render {b[2]}"
        for img in (shot, out):  # the background colour 1C3B7A (darkened by 25%) shows at the very top
            r, g, b = img.getpixel((img.size[0] // 2, 0))
            assert b > r and b > 30 and r < 40, (r, g, b)
    finally:
        db.delete_project(pid)
