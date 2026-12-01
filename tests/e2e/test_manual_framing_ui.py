"""
tests/e2e/test_manual_framing_ui.py — hand work on the framing: the timeline bar of «Кого показувати», moving the
two halves of the split screen on the phone, and the «Весь кадр» background (face search is faked;
tests/test_manual_framing.py checks the maths and the render).
"""
import vertical_render as vr
from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab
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
    page.locator("#vxFocus").wait_for(state="visible", timeout=20000)


def test_timeline_bar_and_moving_the_halves(page, studio, project, monkeypatch):
    _open_frame_tab(page, studio, monkeypatch)
    assert page.locator("#vxTl i").count() == 1  # no marks yet: «Хто говорить» all along
    page.click("#vxFocusPick button[data-v='both']")
    page.wait_for_function("document.querySelectorAll('#vxFocusList button').length === 1")
    page.wait_for_function("document.querySelector('#vxNote').innerText.includes('навпіл')")
    assert page.locator("#vxTl i").first.inner_text() == "Обох навпіл"

    # a click on the bar moves the playhead
    r = page.locator("#vxTl").bounding_box()
    page.mouse.click(r["x"] + r["width"] * 0.5, r["y"] + r["height"] / 2)
    page.wait_for_function("document.getElementById('edVideo').currentTime > 5")
    page.click("#vxFocusPick button[data-v='left']")
    page.wait_for_function("document.querySelectorAll('#vxTl i').length === 2")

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
    page.click("#vxBgDim button[data-v='0']")
    page.wait_for_timeout(1000)
    assert "bg" not in _opts()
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
    page.locator("#vxBg").wait_for(state="visible")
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
    assert "bg" not in _opts()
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
    page.locator("#vxHand").wait_for(state="visible", timeout=20000)
    page.wait_for_function("document.querySelector('#vxNote').innerText.includes('слідкує')", timeout=20000)
    page.locator("#vxFocusNone").wait_for(state="visible", timeout=5000)  # one person: «Кого показувати» says it changes nothing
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
