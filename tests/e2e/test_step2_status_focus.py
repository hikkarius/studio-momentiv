"""Step 2: setting the open clip «Виконано» (or «Не беру») opens the next clip that is still «В роботі»."""
from backend import db

from .conftest import PROJECT_ID
from .test_ui import wait_for


def _open_step2(page, studio):
    for c in db.get_candidate_clips(PROJECT_ID):
        if c["clip_index"] in (1, 2, 4):
            db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="keep")
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="Тестовий подкаст").click()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)


def _cur(page):
    return page.evaluate("Editor.state().clipIndex")


def _status(i):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == i)["review_status"]


def test_done_moves_to_next_clip_in_work(page, studio, project):
    _open_step2(page, studio)
    first = _cur(page)
    page.keyboard.press("u")  # U → Виконано
    page.wait_for_function(f"Editor.state().clipIndex !== {first}")
    nxt = _cur(page)
    # the clip changes on screen at once; the saved status follows a moment later
    assert wait_for(page, lambda: _status(first) == "done") and _status(nxt) == "keep"
    page.keyboard.press("n")  # N → Не беру
    page.wait_for_function(f"Editor.state().clipIndex !== {nxt}")
    last = _cur(page)
    assert wait_for(page, lambda: _status(nxt) == "drop") and _status(last) == "keep"
    page.keyboard.press("u")  # nothing left in work: the screen explains it, no crash
    page.wait_for_function("!document.getElementById('vxEmpty').hidden")
    assert wait_for(page, lambda: _status(last) == "done")
    assert not page.errors
