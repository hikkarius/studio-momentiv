"""
tests/e2e/test_lane_swap_ui.py — a click on a lane chip opens its menu (Авто/Лівий/Правий/Обидва) and changes only
that stretch; «⇅ Поміняти місцями» turns the split screen over (whole clip, or one stretch); undo, reload, narrow window.
Face search is faked (tests/test_autoframe.py checks the planner).
"""
import vertical_render as vr
from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab
from tests.test_autoframe import two_shot


def _open(page, studio, monkeypatch):
    from backend import server
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):  # an earlier test's fake faces
        f.unlink()
    # 0-5 s the left talks, 5-10 s both talk (split screen), 10-15 s the right talks, then both again
    def mouths(t):
        return ((0.8, 0.1) if t < 5 else (0.8, 0.8) if t < 10 else (0.1, 0.8) if t < 15 else (0.8, 0.8))
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": two_shot(
        0, 25, lambda t: mouths(t)[0], lambda t: mouths(t)[1])})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.wait_for_function("Vertical.state().strip.lane.length > 2", timeout=20000)


def _opts():
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")["vertical_opts"]


def _chip_at(page, sec):
    """Click the lane chip over second `sec` of the clip."""
    dur = float(page.locator("#vxStrip").get_attribute("aria-valuemax"))
    box = page.locator("#vxLane").bounding_box()
    page.mouse.click(box["x"] + box["width"] * sec / dur, box["y"] + box["height"] / 2)


def _marks(page):
    return page.evaluate("Vertical.state().sec.marks")


def test_lane_chip_menu_and_swap(page, studio, project, monkeypatch):
    _open(page, studio, monkeypatch)
    pop = page.locator("#vxLanePop")
    n0 = page.locator("#vxLane button").count()
    _chip_at(page, 7)  # the split-screen stretch
    pop.wait_for(state="visible")
    page.click("#vxLaneTiles button[data-v='left']")
    page.wait_for_function("Vertical.state().sec.marks.length >= 1")
    left = _marks(page)
    assert page.locator("#vxLane button").count() >= n0
    # the same chip again: a stretch of its own now, a second choice changes only it
    _chip_at(page, 7)
    pop.wait_for(state="visible")
    page.click("#vxLaneTiles button[data-v='right']")
    page.wait_for_function("JSON.stringify(Vertical.state().sec.marks) !== %s" % __import__("json").dumps(__import__("json").dumps(left)))
    assert any(m[1] == "right" for m in _marks(page))
    _chip_at(page, 2)  # another stretch is untouched
    page.keyboard.press("Escape")
    pop.wait_for(state="hidden")
    _chip_at(page, 7)
    page.click("#vxLaneTiles button[data-v='auto']")
    page.wait_for_function("!Vertical.state().sec.marks.some(m => m[1] === 'right' || m[1] === 'left')")
    page.wait_for_timeout(900)
    assert not _opts().get("focus")

    # whole-clip swap
    page.wait_for_function("!document.getElementById('vxSwap').disabled")
    page.click("#vxSwap")
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'true'")
    page.wait_for_timeout(900)
    assert _opts().get("swap") is True
    page.keyboard.press("Control+z")
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'false'")
    page.keyboard.press("Control+y")
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'true'")
    # one stretch back (swap is on for the clip, so «only here» turns this stretch the other way)
    _chip_at(page, 7)
    page.click("#vxLaneSwap")
    page.wait_for_function("Vertical.state().sec.marks.some(m => m[1] === 'swap')")
    page.wait_for_timeout(900)
    assert _opts()["swap"] is True and any(m[1] == "swap" for m in _opts()["focus"])
    page.keyboard.press("Control+z")
    page.wait_for_function("!Vertical.state().sec.marks.some(m => m[1] === 'swap')")
    page.keyboard.press("Control+y")
    page.wait_for_function("Vertical.state().sec.marks.some(m => m[1] === 'swap')")
    page.wait_for_timeout(900)

    # reload: the choice and the swap are still there
    page.reload()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.wait_for_function("document.getElementById('vxSwap').getAttribute('aria-pressed') === 'true'")
    assert any(m[1] == "swap" for m in page.evaluate("Vertical.state().sec.marks"))

    # a narrow window: the row and the menu stay inside the screen
    page.set_viewport_size({"width": 1280, "height": 680})
    page.wait_for_timeout(300)
    row = page.locator("#vxFrameActs").bounding_box()
    assert row["x"] + row["width"] <= 1280 + 1
    assert page.evaluate("document.getElementById('vxFrameActs').scrollWidth <= document.getElementById('vxFrameActs').clientWidth + 1")
    page.locator("#vxLane button").nth(1).click()
    page.locator("#vxLanePop").wait_for(state="visible")
    pb = page.locator("#vxLanePop").bounding_box()
    assert pb["x"] >= 0 and pb["x"] + pb["width"] <= 1280 and pb["y"] >= 0 and pb["y"] + pb["height"] <= 680
    assert not page.errors


def test_untouched_clip_keeps_its_opts(page, studio, project, monkeypatch):
    """Nothing chosen: no `swap` key saved, so the cached renders of untouched clips stay valid."""
    _open(page, studio, monkeypatch)
    page.wait_for_timeout(800)
    assert "swap" not in _opts() and not _opts().get("focus")
    assert not page.errors
