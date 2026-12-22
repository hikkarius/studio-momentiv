"""tests/e2e/test_quick_looks.py — «Швидко» beside the phone (frontend/js/vx/quick.js): one click sets a whole ready look."""
import json

import pytest
from playwright.sync_api import expect

from backend import db

from .test_step2_layout import open_step2

OPTS = "() => JSON.parse(JSON.stringify(Vertical.state().opts))"


def pressed(page):
    return page.evaluate("[...document.querySelectorAll('#vxQuick button[aria-pressed=true]')].map((b) => b.dataset.q)")


def ids(page):
    return page.evaluate("[...document.querySelectorAll('#vxQuick button')].map((b) => b.dataset.q)")


def frame(page, v):
    page.click("#vxTabs button[data-t='frame']")
    page.click(f"#vxFrame button[data-v='{v}']")
    page.wait_for_function("(v) => Vertical.state().opts.frame === v", arg=v)


def test_one_click_sets_subtitles_and_title_and_nothing_else(page, studio, project):
    open_step2(page, studio)
    frame(page, "auto")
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

    page.click("#vxQuick button[data-q='clean']")
    o = page.evaluate(OPTS)
    assert (o["style"], o["hook"]) == ("min", False) and pressed(page) == ["clean"]

    # a change by hand: no ready look is lit any more
    page.click("#vxTabs button[data-t='style']")
    page.locator("#vxStyle button[data-v='box']").click()
    assert pressed(page) == []
    assert not page.errors


def test_each_framing_has_its_own_looks_and_a_click_keeps_the_framing(page, studio, project):
    """Artur, Dec 22: «Інтерв'ю» on a «Весь кадр» clip threw it over to «Авто» and split the screen in two."""
    open_step2(page, studio)
    seen = {}
    for v in ("auto", "blur", "stream"):
        frame(page, v)
        seen[v] = ids(page)
        assert len(seen[v]) == 4
        for q in seen[v]:
            page.click(f"#vxQuick button[data-q='{q}']")
            assert page.evaluate(OPTS)["frame"] == v, (v, q)
            assert pressed(page) == [q], (v, q)
    assert "stream" not in seen["auto"] + seen["blur"], "«Стрім» is offered only on a stream"
    assert len({tuple(x) for x in seen.values()}) == 3
    # «Весь кадр»: the title over the picture, the subtitles under it
    frame(page, "blur")
    page.click("#vxQuick button[data-q='classic']")
    o = page.evaluate(OPTS)
    assert o["hook_pos"] < 25 and o["pos"] > 70
    frame(page, "auto")
    assert ids(page) == seen["auto"]
    page.wait_for_timeout(700)
    assert not page.errors


def test_right_click_keeps_the_look_on_screen_and_brings_the_ready_one_back(page, studio, project):
    open_step2(page, studio)
    frame(page, "blur")
    page.click("#vxQuick button[data-q='talk']")
    page.evaluate("() => { Object.assign(Vertical.state().opts, { style: 'gold', size: 0.6, hook_text: 'Текст кліпу', fx: { mirror: false, hdr: { on: true, sharp: 40 } } }); }")
    try:
        page.click("#vxQuick button[data-q='talk']", button="right")
        menu = page.locator("#vxQuickMenu")
        expect(menu).to_be_visible()
        expect(menu.locator("button")).to_have_count(1)  # nothing to bring back yet
        menu.locator("[data-a='keep']").click()
        page.wait_for_selector("#vxQuick button[data-q='talk'] .vx-qown")
        assert pressed(page) == ["talk"] and menu.is_hidden()
        saved = db.list_quick_looks()["blur:talk"]
        assert (saved["style"], saved["size"], saved["fx"]["hdr"]["on"]) == ("gold", 0.6, True)
        assert not {"frame", "music", "hook_text", "edits"} & set(saved)

        # it works after another look, and only in its own framing
        page.click("#vxQuick button[data-q='classic']")
        page.evaluate("() => { Vertical.state().opts.fx = null; }")
        page.click("#vxQuick button[data-q='talk']")
        o = page.evaluate(OPTS)
        assert (o["frame"], o["style"], o["size"], o["fx"]["hdr"]["on"], o["fx"]["mirror"]) == ("blur", "gold", 0.6, True, False)
        assert o["hook_text"] == "Текст кліпу"
        frame(page, "auto")
        assert page.locator("#vxQuick .vx-qown").count() == 0
        page.click("#vxQuick button[data-q='talk']")
        assert page.evaluate(OPTS)["style"] == "hl"

        # it survives a restart of the page; the ready one comes back, and «Повернути» undoes that
        page.wait_for_timeout(700)
        open_step2(page, studio)
        frame(page, "blur")
        page.wait_for_selector("#vxQuick button[data-q='talk'] .vx-qown")
        page.locator("#vxQuick button[data-q='talk']").focus()
        page.keyboard.press("Shift+F10")  # the keyboard's right click
        page.click("#vxQuickMenu [data-a='drop']")
        page.wait_for_function("!document.querySelector('#vxQuick .vx-qown')")
        assert db.list_quick_looks() == {}
        page.click(".ed-toast-undo")
        page.wait_for_selector("#vxQuick button[data-q='talk'] .vx-qown")
        assert db.list_quick_looks()["blur:talk"]["style"] == "gold"
        assert not page.errors
    finally:
        db.delete_quick_look("blur", "talk")


def test_quick_look_is_saved_and_undone(page, studio, project):
    open_step2(page, studio)
    frame(page, "auto")
    page.click("#vxQuick button[data-q='clean']")
    page.wait_for_timeout(900)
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
    frame(page, "auto")
    page.evaluate("() => { Vertical.state().opts.hook_text = '¿Quién es ese tipo 🤨 en la foto? 🤨'; }")
    page.click("#vxQuick button[data-q='talk']")
    page.wait_for_timeout(700)  # the renderer's line breaks come from the server
    plates = page.evaluate("[...document.querySelectorAll('#vxHook .vx-hp')].map((p) => Math.round(p.getBoundingClientRect().top))")
    assert plates and len(plates) == len(set(plates)), plates


@pytest.mark.parametrize("w,h", [(1440, 900), (1366, 700), (1920, 1080), (1100, 700)])
def test_column_does_not_cover_the_phone_or_the_arrow(page, studio, project, w, h):
    page.set_viewport_size({"width": w, "height": h})
    open_step2(page, studio)
    r = page.evaluate("""() => { const b = (s) => document.querySelector(s).getBoundingClientRect(), q = b('#vxQuick');
        return { left: q.left, right: q.right, top: q.top, bottom: q.bottom, arrow: b('#vxNext').right, stage: b('.vx-stage').right,
                 sTop: b('.vx-screen').top, sBottom: b('.vx-screen').bottom,
                 low: Math.min(...[...document.querySelectorAll('#vxQuick button')].map((x) => x.getBoundingClientRect().height)) }; }""")
    if r["right"] > r["left"]:  # hidden on a very narrow stage
        assert r["left"] >= r["arrow"] and r["right"] <= r["stage"], r
        assert r["top"] >= r["sTop"] - 2 and r["bottom"] <= r["sBottom"] + 2, r
        assert r["low"] >= 32, r
