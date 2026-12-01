"""
tests/e2e/test_autoframe_ui.py — «Авто» with two people: the «Кого показувати» row appears, a choice is saved
from the playhead on and changes the plan, a mark can be taken off (face search is faked here;
tests/test_autoframe.py checks the planner).
"""
import vertical_render as vr
from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab
from tests.test_autoframe import QUIET, TALK, two_shot


def test_focus_row_for_two_people(page, studio, project, monkeypatch):
    # the left person talks the whole clip; the clips are ~20 s
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFocus").wait_for(state="visible", timeout=20000)
    assert page.locator("#vxFocusPick button[data-v='auto']").get_attribute("aria-pressed") == "true"
    assert "говорить" in page.locator("#vxNote").inner_text()

    page.click("#vxFocusPick button[data-v='right']")
    page.wait_for_function("document.querySelectorAll('#vxFocusList button').length === 1")
    assert "Правого" in page.locator("#vxFocusList").inner_text()
    page.wait_for_function("document.querySelector(\"#vxFocusPick button[data-v='right']\").getAttribute('aria-pressed') === 'true'")
    page.wait_for_timeout(700)  # the save is debounced
    clip = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")
    assert clip["vertical_opts"]["focus"] == [[0, "right"]]

    page.click("#vxFocusPick button[data-v='both']")
    page.wait_for_function("document.querySelector(\"#vxFocusPick button[data-v='both']\").getAttribute('aria-pressed') === 'true'")
    page.wait_for_function("document.getElementById('vxNote').innerText.includes('навпіл')")  # the plan comes back a moment later

    page.click("#vxFocusList button")
    page.wait_for_function("document.querySelectorAll('#vxFocusList button').length === 0")
    assert page.locator("#vxFocusPick button[data-v='auto']").get_attribute("aria-pressed") == "true"
    assert not page.errors


def test_filmstrip_tiles_lane_and_seek(page, studio, project, monkeypatch):
    """The strip under the phone: tiles along the clip, a «who» lane for Авто, click and arrows seek."""
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFocus").wait_for(state="visible", timeout=20000)
    page.wait_for_function("Vertical.state().strip.tiles >= 12", timeout=20000)
    page.wait_for_function("Vertical.state().strip.lane.length > 0")
    assert not page.evaluate("Vertical.state().strip.laneHidden")
    strip = page.locator("#vxStrip")
    assert strip.get_attribute("role") == "slider"
    box = strip.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + 20)
    t = page.evaluate("Editor.state().time - Editor.state().start")
    dur = float(strip.get_attribute("aria-valuemax"))
    assert abs(t - dur / 2) < 0.6
    assert page.locator("#vxTc").inner_text().startswith("0:")
    strip.focus()
    page.keyboard.press("ArrowRight")
    t2 = page.evaluate("Editor.state().time - Editor.state().start")
    assert abs(t2 - (t + 1)) < 0.3
    # a chip only seeks: the choice stays «Хто говорить»
    page.locator("#vxLane span").first.click()
    assert page.locator("#vxFocusPick button[data-v='auto']").get_attribute("aria-pressed") == "true"
    # another framing: just the tiles
    page.click("#vxFrame button[data-v='blur']")
    page.wait_for_function("Vertical.state().strip.laneHidden")
    assert page.evaluate("Vertical.state().strip.tiles") >= 12
    assert not page.errors


def test_focus_hint_only_when_one_person(page, studio, project, monkeypatch):
    """One person found: say so next to the buttons (the choice changes nothing now). Two people: no such hint."""
    from backend import server
    from tests.test_autoframe import face
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):  # the test project's earlier fake faces
        f.unlink()
    one = [[0.25 * i, [face(0.4, 0.1)]] for i in range(100)]
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": one})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFocus").wait_for(state="visible", timeout=20000)
    page.locator("#vxFocusNone").wait_for(state="visible")
    assert "одну людину" in page.locator("#vxFocusNone").inner_text()
    page.click("#vxFocusPick button[data-v='right']")  # still saved, shown on the bar
    page.wait_for_function("document.querySelector('#vxTl i.w-right')")
    assert not page.errors
