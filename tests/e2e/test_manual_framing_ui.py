"""
tests/e2e/test_manual_framing_ui.py — hand work on the framing: the timeline bar of «Кого показувати», moving the
two halves of the split screen on the phone, and the «Весь кадр» background (face search is faked;
tests/test_manual_framing.py checks the maths and the render).
"""
import json

import vertical_render as vr
from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab, wait_for
from tests.test_autoframe import QUIET, TALK, two_shot


def _opts():
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")["vertical_opts"]


def _open_frame_tab(page, studio, monkeypatch):
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)


def test_timeline_bar_and_moving_the_halves(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxSecOpen")  # who is shown is chosen in «Кадр по секундах»
    assert len(page.evaluate("Vertical.state().sec.segs")) == 1  # no marks yet: «Авто» all along
    page.click("#vxSecTiles button[data-v='both']")
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    page.wait_for_function("document.querySelector('#vxNote').innerText.includes('навпіл')")

    # a second part from 6 s: «Лівий»
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 6")
    page.wait_for_timeout(300)
    page.click("#vxSecSplit")
    page.click("#vxSecTiles button[data-v='left']")
    page.wait_for_function("Vertical.state().sec.marks.length === 2")
    page.click("#vxSecDone")

    # back to the start (split): drag the top half
    page.evaluate("document.getElementById('edVideo').currentTime = 0")
    page.wait_for_timeout(300)
    assert page.locator("#vxHalvesReset").is_disabled()
    ph = page.locator("#vxPhone").bounding_box()
    x, y = ph["x"] + ph["width"] / 2, ph["y"] + ph["height"] * 0.25
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 40, y + 10, steps=5)
    page.mouse.up()
    page.wait_for_function("!document.getElementById('vxHalvesReset').disabled", timeout=10000)
    page.wait_for_timeout(700)
    halves = _opts()["halves"]
    assert set(halves) == {"top"} and halves["top"][0] != 0 and halves["top"][2] == 1.0

    # the wheel over the bottom half zooms it
    page.mouse.move(x, ph["y"] + ph["height"] * 0.75)
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(1500)
    assert _opts()["halves"]["bot"][2] > 1.0

    page.click("#vxHalvesReset")
    page.wait_for_function("document.getElementById('vxHalvesReset').disabled")
    page.wait_for_timeout(700)
    assert "halves" not in _opts()
    assert not page.errors


def test_whole_frame_background(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    page.locator("#vxBg").wait_for(state="visible")
    corner = "Array.from(document.getElementById('vxCanvas').getContext('2d').getImageData(3, 3, 1, 1).data).slice(0, 3)"
    # black until the switch is on, and only then the kinds of background are seen
    assert not page.locator("#vxBgOn").is_checked() and page.locator("#vxBgMode").is_hidden()
    assert wait_for(page, lambda: _opts().get("bg") == {"mode": "none", "dim": 0})
    page.wait_for_function(f"{corner}.join() === '0,0,0'")
    page.locator("#vxBgOn").click()
    assert page.locator("#vxBgMode button[data-v='blur']").get_attribute("aria-pressed") == "true"
    page.click("#vxBgMode button[data-v='color']")
    page.click("#vxBgSw button[data-c1='1C3B7A']")
    page.click("#vxBgDim button[data-v='0']")
    page.wait_for_timeout(1000)
    assert _opts()["bg"] == {"mode": "color", "c1": "1C3B7A", "dim": 0}
    # the preview paints it: the top-left pixel of the canvas
    page.evaluate("document.getElementById('edVideo').currentTime = 1")
    page.wait_for_timeout(500)
    px = page.evaluate("Array.from(document.getElementById('vxCanvas').getContext('2d').getImageData(3, 3, 1, 1).data)")
    assert px[:3] == [0x1C, 0x3B, 0x7A]
    page.click("#vxBgMode button[data-v='blur']")
    page.click("#vxBgDim button[data-v='25']")
    assert wait_for(page, lambda: _opts()["bg"] == {"mode": "blur", "dim": 25})
    page.locator("#vxBgOn").click()
    assert wait_for(page, lambda: _opts()["bg"] == {"mode": "none", "dim": 0})
    page.locator("#vxBgOn").click()  # what it was comes back
    assert wait_for(page, lambda: _opts()["bg"] == {"mode": "blur", "dim": 25})
    assert not page.errors


def test_whole_frame_zoom_by_mouse_and_slider(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    page.locator("#vxBg").wait_for(state="visible")
    assert page.locator("#vxFitReset").is_disabled() and "fit" not in _opts()
    page.evaluate("document.getElementById('edVideo').pause(); document.getElementById('edVideo').currentTime = 1")
    page.wait_for_timeout(500)
    ph = page.locator("#vxPhone").bounding_box()
    cx, cy = ph["x"] + ph["width"] / 2, ph["y"] + ph["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, -300)  # the wheel zooms in
    page.wait_for_timeout(1500)
    assert _opts()["fit"][2] > 1.0
    z1 = _opts()["fit"][2]
    page.locator("#vxFitBox").wait_for(state="visible")
    # a corner of the frame, grabbed a few pixels off its handle, still zooms
    box = page.locator("#vxFitBox i[data-h='se']").bounding_box()
    hx, hy = box["x"] + box["width"] / 2 + 6, box["y"] + box["height"] / 2 + 6
    page.mouse.move(hx, hy)
    page.mouse.down()
    page.mouse.move(cx + (hx - cx) * 0.6, cy + (hy - cy) * 0.6, steps=6)
    page.mouse.up()
    page.wait_for_timeout(1000)
    assert _opts()["fit"][2] < z1
    page.click("#vxFitReset")
    page.wait_for_timeout(800)
    assert "fit" not in _opts()
    assert not page.errors


def test_whole_frame_drag_snaps_to_the_centre(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    page.locator("#vxBg").wait_for(state="visible")
    page.evaluate("document.getElementById('edVideo').pause(); document.getElementById('edVideo').currentTime = 1")
    page.wait_for_timeout(500)
    ph = page.locator("#vxPhone").bounding_box()
    x, y = ph["x"] + ph["width"] * 0.5, ph["y"] + ph["height"] * 0.5
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 4, y + 3, steps=3)  # a nudge: stays on the middle lines
    assert "snap" in page.locator("#vxFitBox").get_attribute("class")  # the frame lights up while it sticks
    page.mouse.up()
    page.wait_for_timeout(900)
    assert "fit" not in _opts()
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y - 90, steps=6)
    page.mouse.up()
    page.wait_for_timeout(900)
    fit = _opts()["fit"]
    # «Дзеркало» is on: the canvas is flipped on screen, so a drag to the right stores a shift to the left
    assert fit[0] < -0.05 and fit[1] < -0.02 and fit[2] == 1.0
    # the frame sits on the picture as it is seen: its top-left corner is where the picture's edge is on the screen
    page.locator("#vxBgOn").click()
    page.click("#vxBgMode button[data-v='color']")
    page.click("#vxBgSw button[data-c1='000000']")
    page.wait_for_timeout(500)
    edge = page.evaluate("""() => { const cv = document.getElementById('vxCanvas'), g = cv.getContext('2d'), W = cv.width, H = cv.height;
      const row = g.getImageData(0, Math.round(H * 0.3), W, 1).data; let last = -1;
      for (let i = 0; i < W; i++) if (row[i * 4] + row[i * 4 + 1] + row[i * 4 + 2] > 30) last = i;
      // the canvas is flipped by CSS: its picture's edge as the mouse sees it
      const seen = (W - last) / W;
      const pr = document.getElementById('vxPhone').getBoundingClientRect(), r = document.getElementById('vxFitBox').getBoundingClientRect();
      return { seen, box: (r.left - pr.left) / pr.width }; }""")
    assert abs(edge["seen"] - edge["box"]) < 0.03, edge
    assert not page.errors


def test_whole_frame_own_picture_change_and_remove(page, studio, project, monkeypatch, tmp_path):
    import cv2
    import numpy as np
    pics = []
    for i, color in enumerate(((0, 0, 255), (0, 255, 0))):
        p = tmp_path / f"bg{i}.png"
        cv2.imwrite(str(p), np.full((64, 36, 3), color, dtype=np.uint8))
        pics.append(str(p))
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    page.locator("#vxBgOn").click()
    with page.expect_file_chooser() as fc:
        page.click("#vxBgMode button[data-v='image']")
    fc.value.set_files(pics[0])
    page.locator("#vxBgThumb").wait_for(state="visible")
    page.wait_for_timeout(800)
    first = _opts()["bg"]["image"]
    assert page.locator("#vxBgUp").inner_text() == "Змінити картинку"
    assert page.locator("#vxBgDel").is_visible()

    with page.expect_file_chooser() as fc:
        page.click("#vxBgUp")
    fc.value.set_files(pics[1])
    page.wait_for_function(f"!document.getElementById('vxBgThumb').src.endsWith('{first}')")
    page.wait_for_timeout(800)
    assert _opts()["bg"]["mode"] == "image" and _opts()["bg"]["image"] != first

    page.click("#vxBgDel")  # asks first; «Скасувати» keeps the picture
    page.click(".ask-dialog [data-a='no']")
    page.wait_for_timeout(500)
    assert _opts()["bg"]["mode"] == "image"
    page.click("#vxBgDel")
    page.click(".ask-dialog [data-a='yes']")
    page.wait_for_timeout(1000)
    assert _opts()["bg"] == {"mode": "blur", "dim": 0}
    assert page.locator("#vxBgMode button[data-v='blur']").get_attribute("aria-pressed") == "true"
    assert not page.errors


def test_single_person_crop_moves_by_hand(page, studio, project, monkeypatch):
    """One person on screen: «Авто» follows the face, and the crop can still be dragged and zoomed by hand."""
    samples = [[round(i / 4, 3), [[0.3, 0.35, 0.1, 0.2, 0.95, -1]]] for i in range(100)]
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": samples})
    _forget_faces()
    try:
        _drag_and_zoom_single_crop(page, studio)
    finally:
        _forget_faces()  # the next tests fake their own faces


def _forget_faces():
    from backend import server
    for old in server._vertical_dir(PROJECT_ID).glob("faces*.json"):  # cached by the server
        old.unlink()


def _drag_and_zoom_single_crop(page, studio):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.wait_for_function("document.querySelector('#vxNote').innerText.includes('слідкує')", timeout=20000)
    page.locator("#vxSecOpen").wait_for(state="visible", timeout=5000)  # «Кадр по секундах» is the entry for who is shown
    assert page.locator("#vxHalvesReset").is_disabled()
    ph = page.locator("#vxPhone").bounding_box()
    x, y = ph["x"] + ph["width"] / 2, ph["y"] + ph["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 40, y, steps=5)
    page.mouse.up()
    page.wait_for_function("!document.getElementById('vxHalvesReset').disabled", timeout=10000)
    page.wait_for_timeout(700)
    one = _opts()["halves"]["one"]
    assert one[0] > 0 and one[2] == 1.0  # dragged left: the crop moved right
    page.mouse.wheel(0, -200)
    page.wait_for_timeout(1500)
    assert _opts()["halves"]["one"][2] > 1.0
    page.click("#vxHalvesReset")
    page.wait_for_function("document.getElementById('vxHalvesReset').disabled")
    page.wait_for_timeout(700)
    assert "halves" not in _opts()
    assert not page.errors


def test_swap_drag_moves_the_picture_you_grab(page, studio, project, monkeypatch):
    """With «Поміняти місцями» on, the top picture is the right person: dragging it moves the right person's half («bot»)."""
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxSecOpen")
    page.click("#vxSecTiles button[data-v='both']")
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    page.click("#vxSecDone")
    page.click("#vxSwap")
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'true'")
    page.evaluate("document.getElementById('edVideo').currentTime = 0")
    page.wait_for_timeout(500)
    ph = page.locator("#vxPhone").bounding_box()
    x, y = ph["x"] + ph["width"] / 2, ph["y"] + ph["height"] * 0.25
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 40, y + 10, steps=5)
    page.mouse.up()
    page.wait_for_function("!document.getElementById('vxHalvesReset').disabled", timeout=10000)
    page.wait_for_timeout(700)
    assert set(_opts()["halves"]) == {"bot"}
    page.click("#vxSwap")  # swap off: the shift stays with the same person
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'false'")
    page.wait_for_timeout(700)
    assert set(_opts()["halves"]) == {"bot"} and "swap" not in _opts()
    assert not page.errors


def test_frame_tab_fits_one_screen_and_has_one_row_for_all(page, studio, project, monkeypatch):
    page.set_viewport_size({"width": 1920, "height": 1032})
    _open_frame_tab(page, studio, monkeypatch)
    for mode, button in (("auto", "#vxSoloAll"), ("blur", "#vxAllBtn")):
        page.click(f"#vxFrame button[data-v='{mode}']")
        page.locator(button).wait_for(state="visible")
        assert page.locator("#vxFrameFoot > button.ed-btn:visible").count() == 1  # only this framing's «Так само на всіх»
        assert page.evaluate("(() => { const p = document.querySelector('.vx-tp'); return p.scrollHeight <= p.clientHeight; })()"), mode
    page.locator("#vxBgOn").click()
    for mode in ("color", "gradient"):
        page.click(f"#vxBgMode button[data-v='{mode}']")
        assert page.locator("#vxBgSw button").count() == 16
        assert page.evaluate("(() => { const p = document.querySelector('.vx-tp'); return p.scrollHeight <= p.clientHeight; })()"), mode
    page.fill("#vxFitZoomV", "150")  # a typed size goes through the slider and is saved
    page.press("#vxFitZoomV", "Enter")
    page.wait_for_timeout(900)
    assert _opts()["fit"][2] == 1.5
    assert page.locator("#vxFitZoom").input_value() == "150"
    page.click("#vxFitReset")
    page.wait_for_timeout(900)
    assert "fit" not in _opts() and page.locator("#vxFitZoomV").input_value() == "100%"
    assert not page.errors


def test_background_own_colours(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    own, low = "#vxBgColors .vx-cf[data-key='bg_c1']", "#vxBgColors .vx-cf[data-key='bg_c2']"
    page.locator("#vxBgOn").click()
    assert not page.locator("#vxBgColors").is_visible()  # «Розмитий» has no colours
    page.click("#vxBgMode button[data-v='color']")
    assert page.locator(f"{low} .vx-cfh").count() == 1 and not page.locator(f"{low} .vx-cfh").is_visible()
    page.click(f"{own} .vx-cfh")
    page.fill(f"{own} .vx-hex", "#12AB34")
    page.press(f"{own} .vx-hex", "Enter")
    page.wait_for_timeout(1000)
    assert _opts()["bg"] == {"mode": "color", "c1": "12AB34", "dim": 0}
    assert page.locator("#vxBgSw button[aria-pressed='true']").count() == 0
    page.click(f"{own} .vx-cfh")
    page.click("#vxBgMode button[data-v='gradient']")
    page.locator("#vxBgSw button").nth(4).click()
    page.click(f"{low} .vx-cfh")
    box = page.locator(f"{low} .vx-sv").bounding_box()
    page.mouse.move(box["x"] + 5, box["y"] + 5)  # dragging over the field recolours the phone at once, letting go saves
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + 20, steps=5)
    page.mouse.up()
    page.wait_for_timeout(1000)
    bg = _opts()["bg"]
    assert bg["mode"] == "gradient" and bg["c1"] == "3A2C10" and bg["c2"] not in ("000000", None)
    page.click("#vxBgMode button[data-v='gradient']")  # a second click on the chosen kind keeps the own colours
    page.wait_for_timeout(1000)
    assert _opts()["bg"] == bg
    assert not page.errors


def test_filmstrip_forgets_the_previous_background(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    page.locator("#vxBgOn").click()
    page.click("#vxBgMode button[data-v='color']")
    corner = "(() => { const t = document.querySelectorAll('#vxTiles canvas'), c = t[t.length - 1]; return c ? [...c.getContext('2d').getImageData(1, 1, 1, 1).data] : []; })()"
    page.click("#vxBgSw button[data-c1='FFFFFF']")
    page.wait_for_function(f"{corner}[0] === 255 && {corner}[2] === 255", timeout=20000)
    page.click("#vxBgMode button[data-v='blur']")  # the corner of the tile is painted over by the blurred picture
    page.wait_for_function(f"{corner}[0] < 250 || {corner}[1] < 250 || {corner}[2] < 250", timeout=20000)
    c = page.evaluate(corner)
    assert not all(205 <= x <= 230 for x in c[:3]), c  # not the old white under the blur's 15 % shade
    assert not page.errors


def test_black_remembered_before_the_switch_leaves_the_background_off(page, studio, project, monkeypatch):
    look = {"bg": {"mode": "color", "c1": "000000", "dim": 0}, "fit": [0, 0, 1.2]}
    page.add_init_script(f"localStorage.setItem('studio-vx-allframe-look', JSON.stringify({json.dumps({'pid': 'x', 'look': look})}))")
    _open_frame_tab(page, studio, monkeypatch)
    page.click("#vxFrame button[data-v='blur']")
    assert wait_for(page, lambda: _opts().get("bg") == {"mode": "none", "dim": 0} and _opts().get("fit") == [0, 0, 1.2])
    assert not page.locator("#vxBgOn").is_checked()
    assert not page.errors
