"""State of a clip without opening it: right mouse button on a card, a chip by the title, shelves on step 2."""
from backend import db

from .conftest import PROJECT_ID
from .test_ui import open_editor, wait_for


def _status(i):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == i)["review_status"]


def test_right_click_card_sets_state_without_opening_it(page, studio, project):
    open_editor(page, studio)
    opened = page.evaluate("Editor.state().clipIndex")
    other = page.locator("#edList .ed-row:not([aria-current='true'])").first
    other.click(button="right")
    assert page.locator("#edStatusMenu").is_visible()
    assert page.locator("#edList .ed-row.ctx").count() == 1  # the card under the pointer is marked
    assert page.locator("#edMenuOpen").is_visible() and page.locator("#edMenuBack").is_hidden()
    page.click("#edStatusMenu button[data-s='keep']")
    assert wait_for(page, lambda: sum(c["review_status"] == "keep" for c in db.get_candidate_clips(PROJECT_ID)) == 1)
    assert _status(opened) == ""  # not the open clip but the one under the pointer
    assert page.evaluate("Editor.state().clipIndex") == opened  # the open clip stayed open
    assert page.locator("#edStatusMenu").is_hidden() and page.locator("#edList .ed-row.ctx").count() == 0
    assert not page.errors


def test_right_click_video_and_chip_by_title(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edStatusT .ed-sbtn-l").inner_text() == "Нове"
    page.locator("#edScreen").click(button="right", position={"x": 40, "y": 40})
    assert page.locator("#edStatusMenu").is_visible()
    page.click("#edStatusMenu button[data-s='done']")  # the open clip leaves the shelf: the next one opens
    assert page.locator("#edStatusMenu").is_hidden()
    page.click("#edStatusT")
    assert page.locator("#edStatusMenu").is_visible()
    page.keyboard.press("Escape")
    assert page.locator("#edStatusMenu").is_hidden()
    assert not page.errors


def test_step2_shelves_and_back_to_work(page, studio, project):
    for c in db.get_candidate_clips(PROJECT_ID):
        db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="keep" if c["clip_index"] in (1, 2) else "done" if c["clip_index"] == 4 else "")
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="Тестовий подкаст").click()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    assert page.locator("#edShelves [data-f='new']").is_hidden() and page.locator("#edShelves [data-f='done']").is_visible()
    assert page.locator("#edList .ed-row").count() == 2
    page.click("#edShelves [data-f='done']")  # look at the finished ones
    assert page.locator("#edList .ed-row").count() == 1
    page.locator("#edList .ed-row").first.click(button="right")
    assert page.locator("#edMenuBack").is_visible()
    page.click("#edMenuBack")  # ↩ back to work
    assert wait_for(page, lambda: _status(4) == "keep")
    page.click("#edShelves [data-f='keep']")
    assert page.locator("#edList .ed-row").count() == 3
    assert not page.errors


def test_ctrl_z_undoes_status_change(page, studio, project):
    open_editor(page, studio)
    first = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("u")  # Виконано: the next clip opens
    assert wait_for(page, lambda: _status(first) == "done")
    page.wait_for_function(f"Editor.state().clipIndex !== {first}")
    page.keyboard.press("Control+z")  # back to «Нове», and that clip is open again
    assert wait_for(page, lambda: _status(first) == "")
    page.wait_for_function(f"Editor.state().clipIndex === {first}")
    page.keyboard.press("Control+y")  # again «Виконано»
    assert wait_for(page, lambda: _status(first) == "done")
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")  # nothing more to undo: no crash
    assert wait_for(page, lambda: _status(first) == "")
    assert not page.errors
