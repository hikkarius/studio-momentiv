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
