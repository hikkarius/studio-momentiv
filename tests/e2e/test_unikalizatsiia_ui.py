"""Step 2, tab «Ефекти»: tiles with the clip's own frame, sliders under their row, the plate, live look on the phone."""
from backend import db
from tests.e2e.conftest import PROJECT_ID

from .test_step2_layout import open_step2


def _on(page, sel):
    return page.get_attribute(sel, "aria-pressed") == "true"


def test_fx_tab_controls_and_live_phone(page, studio, project):
    page.set_viewport_size({"width": 1920, "height": 1032})
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    assert page.locator("#edVx .vx-pane[data-t='fx']").is_visible()
    assert page.locator("#vxSubs button").all_inner_texts() == ["Ефекти", "Плашка", "Музика"]
    assert _on(page, "#fxMirror")  # mirror is on by default
    assert not _on(page, "#fxHdrOn") and not _on(page, "#fxVigOn")
    assert "scaleX(-1)" in page.evaluate("document.getElementById('vxCanvas').style.transform")
    page.wait_for_function("document.querySelector('.vx-fx').style.getPropertyValue('--fx-im').startsWith('url(')")  # the clip's own frame
    assert page.locator("#fxPicSet").is_hidden() and page.locator("#fxColorSet").is_hidden()  # nothing on, no sliders

    page.click("#fxVigOn")
    assert page.locator("#vxVig").is_visible() and page.locator("[data-r='vig.strength']").is_visible()
    assert page.locator("[data-r='hdr.sharp']").is_hidden()
    page.click("#fxHdrOn")
    assert page.input_value("[data-r='hdr.sharp'] .vx-num") == "30" and page.locator("#fxPicReset").is_disabled()
    page.fill("[data-r='hdr.sharp'] .vx-num", "250")  # typed: held to the slider's limits
    page.press("[data-r='hdr.sharp'] .vx-num", "Enter")
    assert page.input_value("[data-r='hdr.sharp'] .vx-num") == "100"
    page.click("#fxPicReset")
    assert page.input_value("[data-r='hdr.sharp'] input[type=range]") == "30"
    page.click("#fxGrainOn")
    assert page.locator("#vxGrain").is_visible()

    page.click("#fxColorPreset button[data-v='cinema']")
    assert page.locator("[data-r='color.power'] span").inner_text() == "Кіно"
    page.locator("[data-r='color.power'] input[type=range]").evaluate("(e) => { e.value = 90; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    assert "#fxCol" in page.evaluate("document.getElementById('vxCanvas').style.filter")
    page.click("#fxColorPreset button[data-v='vivid']")  # every colour keeps its own strength
    assert page.input_value("[data-r='color.power'] .vx-num") == "60"
    # everything on still fits one screen
    assert page.evaluate("(() => { const p = document.querySelector('.vx-tp'); return p.scrollHeight <= p.clientHeight; })()")
    fx = page.evaluate("Vertical.state().opts.fx")
    assert fx["color"]["on"] and fx["color"]["preset"] == "vivid" and fx["color"]["powers"]["cinema"] == 90
    page.click("#fxColorPreset button[data-v='vivid']")  # the chosen one again = off
    assert page.locator("#fxColorSet").is_hidden() and page.evaluate("Vertical.state().opts.fx.color.on") is False
    page.click("#fxMirror")
    assert page.evaluate("document.getElementById('vxCanvas').style.transform") == ""
    assert not page.errors


def test_plate_settings_appear_only_when_on(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='fx'][data-g='plate']")
    assert page.locator("#fxPlateSet").is_hidden() and page.locator("#fxPic").is_hidden()
    page.check("#fxPlateOn")
    page.fill("#fxPlateText", "Одна пісня в США")
    plate = page.locator("#vxPlate")
    assert plate.is_visible() and "одна пісня" in plate.inner_text().lower()
    page.click("#fxPlateColor button[data-v='DD3333']")
    assert page.evaluate("Vertical.state().opts.fx.plate.color") == "DD3333"
    assert page.locator("#fxPlateRange").is_hidden() and page.locator("#fxKeyRow").is_hidden()
    page.click("#fxPlateWhen button[data-v='part']")
    assert page.locator("#fxPlateRange").is_visible()
    page.uncheck("#fxPlateOn")
    assert plate.is_hidden() and page.locator("#fxPlateSet").is_hidden()
    assert not page.errors


def _plate_tab(page, studio):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='fx'][data-g='plate']")
    page.check("#fxPlateOn")


def _start():
    return min(c["start_sec"] for c in db.get_candidate_clips(PROJECT_ID))  # open_step2 opens the first clip


def _seek(page, t):
    page.evaluate("""(t) => new Promise((r) => { const v = document.getElementById('edVideo'); v.pause();
        v.addEventListener('seeked', r, { once: true }); v.currentTime = t; })""", _start() + t)
    page.wait_for_timeout(300)


def _time(page):
    return page.evaluate("document.getElementById('edVideo').currentTime") - _start()


def test_plate_is_on_the_phone_only_in_its_seconds(page, studio, project):
    _plate_tab(page, studio)
    plate = page.locator("#vxPlate")
    _seek(page, 4)
    assert plate.is_visible()  # «Увесь кліп»
    page.click("#fxPlateWhen button[data-v='part']")  # 0–3 s: the player goes to where the plate is
    page.wait_for_timeout(400)
    assert _time(page) < 0.2 and plate.is_visible()
    _seek(page, 2.8)
    assert plate.is_visible()
    _seek(page, 4)
    assert plate.is_hidden()
    page.click("#fxPlateColor button[data-v='DD3333']")  # a redraw does not bring it back
    assert plate.is_hidden()
    page.fill("#fxPlateTo", "6")
    page.press("#fxPlateTo", "Enter")
    page.wait_for_timeout(300)
    assert plate.is_visible() and abs(_time(page) - 4) < 0.1
    page.click("#fxPlateWhen button[data-v='all']")
    _seek(page, 6.5)
    assert plate.is_visible()
    assert not page.errors


def test_plate_sticks_to_the_middle_and_stays_inside(page, studio, project):
    _plate_tab(page, studio)
    page.fill("#fxPlateText", "Пісня")
    page.wait_for_timeout(300)
    phone, plate = page.locator("#vxPhone").bounding_box(), page.locator("#vxPlate")
    phone, plate = page.locator("#vxPhone").bounding_box(), page.locator("#vxPlate")
    b = plate.bounding_box()
    px = phone["width"] / 1080
    grab = (b["x"] + 6, b["y"] + 6)
    page.mouse.move(*grab)
    page.mouse.down()
    page.mouse.move(grab[0] + 60, grab[1] - 40, steps=4)
    moved = plate.bounding_box()
    assert abs(moved["x"] - b["x"] - 60) < 1.5 and abs(moved["y"] - b["y"] + 40) < 1.5  # no jump to the pointer
    assert page.locator("#vxGuides i").count() == 0
    dy = phone["y"] + phone["height"] / 2 - (b["y"] + b["height"] / 2)
    page.mouse.move(grab[0] + 15 * px, grab[1] + dy - 15 * px, steps=4)  # 15 of 1080 off the middle: sticks
    assert page.locator("#vxGuides i.v").count() == 1 and page.locator("#vxGuides i.h").count() == 1
    page.keyboard.down("Alt")
    page.mouse.move(grab[0] + 16 * px, grab[1] + dy - 16 * px)
    assert page.locator("#vxGuides i").count() == 0  # Alt: free
    page.keyboard.up("Alt")
    page.mouse.move(grab[0] + 15 * px, grab[1] + dy - 15 * px)
    page.mouse.up()
    assert page.locator("#vxGuides i").count() == 0
    p = page.evaluate("Vertical.state().opts.fx.plate")
    assert p["x"] == 50 and p["y"] == 50
    # thrown past the corner: the whole plate stays inside, as in the clip
    c = plate.bounding_box()
    page.mouse.move(c["x"] + 6, c["y"] + 6)
    page.mouse.down()
    page.mouse.move(phone["x"] + phone["width"] + 80, phone["y"] - 80, steps=4)
    page.mouse.up()
    c = plate.bounding_box()
    assert c["x"] + c["width"] <= phone["x"] + phone["width"] + 1.5 and c["y"] >= phone["y"] - 1.5
    assert not page.errors


def test_same_for_all_copies_effects_plate_and_music_separately(page, studio, project):
    me, other, off, idle = (c["clip_index"] for c in sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"]))

    def vo(idx):
        return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == idx)["vertical_opts"] or {}

    db.update_clip_fields(PROJECT_ID, other, review_status="keep",
                          vertical_opts={"frame": "blur", "style": "none", "fx": {"mirror": True, "plate": {"on": True, "text": "Моя", "color": "111111"}}})
    db.update_clip_fields(PROJECT_ID, off, review_status="drop", vertical_opts={"frame": "auto"})
    page.set_viewport_size({"width": 1920, "height": 1032})
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#fxVigOn")
    page.click("#fxMirror")

    def apply(btn):
        page.click(btn)
        page.locator(".ask-dialog").wait_for()
        text = page.locator(".ask-dialog").inner_text()
        page.locator('.ask-dialog [data-a="yes"]').click()
        page.locator(".ask-dialog").wait_for(state="detached")
        page.wait_for_timeout(500)
        return text

    assert "1 кліпі" in apply("#fxAll")
    got = vo(other)
    assert got["fx"]["vig"]["on"] and got["fx"]["mirror"] is False and got["fx"]["plate"]["text"] == "Моя"  # its own plate stays
    assert got["frame"] == "blur" and got["style"] == "none"

    page.click("#vxSubs button[data-g='plate']")
    page.check("#fxPlateOn")
    page.click("#fxPlateColor button[data-v='DD3333']")
    page.click("#fxPlateWhen button[data-v='part']")
    assert "його заголовок" in apply("#fxPlateAll")
    p = vo(other)["fx"]["plate"]
    assert p["on"] and p["color"] == "DD3333" and not p.get("text") and p["to"] == 3 and p["all"] is False
    page.uncheck("#fxPlateOn")
    assert "вимкнено" in apply("#fxPlateAll")
    assert not vo(other)["fx"]["plate"]["on"] and vo(other)["fx"]["vig"]["on"]

    page.click("#vxSubs button[data-t='music']")
    page.wait_for_selector("#mzTracks .mz-t")
    page.click("#mzTracks .mz-t >> nth=2")
    apply("#mzAll")
    assert vo(other)["music"]["on"] and vo(other)["music"]["track"] == page.evaluate("Vertical.state().opts.music.track")
    assert page.evaluate("(() => { const p = document.querySelector('.vx-tp'); return p.scrollHeight <= p.clientHeight; })()")
    assert "fx" not in vo(off) and "music" not in vo(off) and not vo(idle)  # only «В роботі»
    assert not page.errors
