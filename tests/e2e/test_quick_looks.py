"""tests/e2e/test_quick_looks.py — «Швидко» beside the phone (frontend/js/vx/quick.js): one click sets a whole ready look."""
import json

import pytest
from playwright.sync_api import expect

from backend import db

from .test_step2_layout import open_step2

OPTS = "() => JSON.parse(JSON.stringify(Vertical.state().opts))"


def pressed(page):
    return page.evaluate("[...document.querySelectorAll('#vxQuick button[aria-pressed=true]')].map((b) => b.dataset.q)")


def test_one_click_sets_framing_subtitles_and_title(page, studio, project):
    open_step2(page, studio)
    page.evaluate("""() => { const o = Vertical.state().opts;
        Object.assign(o, { font: 'oswald', color: 'FF0000', size: 1.6, hook_text: 'Мій заголовок', edits: { 0: { t: 'Слово' } }, fx: { ...(o.fx || {}), vignette: 40 } }); }""")
    before = page.evaluate(OPTS)

    page.click("#vxQuick button[data-q='standup']")
    o = page.evaluate(OPTS)
    assert (o["frame"], o["style"], o["hook"], o["hook_preset"]) == ("auto", "yellow", True, "yel")
    assert (o["font"], o["color"], o["size"]) == (None, None, 1), "leftovers of the old style would break the look"
    assert (o["hook_text"], o["edits"], o["fx"]) == (before["hook_text"], before["edits"], before["fx"])
    assert pressed(page) == ["standup"]
    assert page.locator("#vxHook").inner_text().strip().lower() == "мій заголовок"

    # «Чисто» takes the title away and keeps the framing the clip has
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='blur']")
    page.click("#vxQuick button[data-q='clean']")
    o = page.evaluate(OPTS)
    assert (o["frame"], o["style"], o["hook"]) == ("blur", "min", False)
    assert pressed(page) == ["clean"]

    # a change by hand: no ready look is lit any more
    page.click("#vxTabs button[data-t='style']")
    page.locator("#vxStyle button[data-v='box']").click()
    assert pressed(page) == []
    assert not page.errors


def test_quick_look_is_saved_and_undone(page, studio, project):
    open_step2(page, studio)
    page.wait_for_timeout(700)
    before = page.evaluate(OPTS)
    page.click("#vxQuick button[data-q='talk']")
    page.wait_for_timeout(900)  # the save (0.4 s) and the undo step
    page.keyboard.press("Control+z")
    page.wait_for_function("(b) => Vertical.state().opts.hook === b.hook && Vertical.state().opts.style === b.style", arg=before, timeout=5000)
    page.click("#vxQuick button[data-q='standup']")
    page.wait_for_timeout(900)
    saved = next(c for c in db.get_candidate_clips(project) if c["clip_index"] == page.evaluate("Editor.state().clipIndex"))["vertical_opts"]
    saved = json.loads(saved) if isinstance(saved, str) else saved
    assert (saved["style"], saved["hook_preset"], saved["hook"]) == ("yellow", "yel", True)


def test_title_with_an_emoji_has_one_plate_per_line(page, studio, project):
    open_step2(page, studio)
    page.evaluate("() => { Vertical.state().opts.hook_text = '¿Quién es ese tipo 🤨 en la foto? 🤨'; }")
    page.click("#vxQuick button[data-q='talk']")
    page.wait_for_timeout(700)  # the renderer's line breaks come from the server
    plates = page.evaluate("[...document.querySelectorAll('#vxHook .vx-hp')].map((p) => Math.round(p.getBoundingClientRect().top))")
    assert plates and len(plates) == len(set(plates)), plates


def test_stream_look_only_where_there_is_a_webcam(page, studio, project):
    open_step2(page, studio)
    stream = page.locator("#vxQuick button[data-q='stream']")
    expect(stream).to_be_hidden()  # a talk: «Стрім» would cut the picture around a wrong face
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='stream']")
    expect(stream).to_be_visible()
    page.click("#vxQuick button[data-q='talk']")
    expect(stream).to_be_visible()  # the way back stays
    stream.click()
    assert page.evaluate("Vertical.state().opts.frame") == "stream"
    page.click("#vxQuick button[data-q='talk']")  # leave the video as it was
    page.wait_for_timeout(700)


@pytest.mark.parametrize("w,h", [(1440, 900), (1366, 700), (1920, 1080), (1100, 700)])
def test_column_does_not_cover_the_phone_or_the_arrow(page, studio, project, w, h):
    page.set_viewport_size({"width": w, "height": h})
    open_step2(page, studio)
    page.locator("#vxQuick button[data-q='stream']").evaluate("(b) => { b.hidden = false; }")  # the tallest column: all four
    r = page.evaluate("""() => { const b = (s) => document.querySelector(s).getBoundingClientRect(), q = b('#vxQuick');
        return { left: q.left, right: q.right, top: q.top, bottom: q.bottom, arrow: b('#vxNext').right, stage: b('.vx-stage').right,
                 sTop: b('.vx-screen').top, sBottom: b('.vx-screen').bottom,
                 low: Math.min(...[...document.querySelectorAll('#vxQuick button')].map((x) => x.getBoundingClientRect().height)) }; }""")
    if r["right"] > r["left"]:  # hidden on a very narrow stage
        assert r["left"] >= r["arrow"] and r["right"] <= r["stage"], r
        assert r["top"] >= r["sTop"] - 2 and r["bottom"] <= r["sBottom"] + 2, r
        assert r["low"] >= 32, r
