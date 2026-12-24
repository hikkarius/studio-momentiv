"""«Чому не береш?»: tiles over the video after «Не беру», the reason by the title and in the state menu."""
import pytest

from backend import db

from .conftest import PROJECT_ID
from .test_ui import open_editor, wait_for


def _clip(i):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == i)


def _is(page, i, status, why=""):
    return wait_for(page, lambda: (_clip(i)["review_status"], _clip(i)["drop_reason"]) == (status, why))


def test_key_answers_and_the_next_clip_opens(page, studio, project):
    open_editor(page, studio)
    first = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    assert page.locator("#edWhyNot").is_visible() and page.locator("#edWhyNot .wn-tiles button").count() == 5
    assert page.evaluate("Editor.state().clipIndex") == first and _clip(first)["review_status"] == ""  # nothing is marked yet
    page.keyboard.press("3")
    assert _is(page, first, "drop", "start")
    assert page.locator("#edWhyNot").is_hidden()
    page.wait_for_function(f"Editor.state().clipIndex !== {first}")
    assert "поганий початок" in page.locator("#edToast").inner_text()
    page.keyboard.press("Control+z")
    assert _is(page, first, "")
    page.wait_for_function(f"Editor.state().clipIndex === {first}")
    page.keyboard.press("Control+y")  # the reason comes back too
    assert _is(page, first, "drop", "start")
    assert not page.errors


def test_tile_click_and_no_reason(page, studio, project):
    open_editor(page, studio)
    a = page.evaluate("Editor.state().clipIndex")
    page.evaluate("document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'т', bubbles: true }))")  # the Ukrainian layout
    page.click("#edWhyNot button[data-why='boring']")
    assert _is(page, a, "drop", "boring")
    page.wait_for_function(f"Editor.state().clipIndex !== {a}")
    b = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    page.keyboard.press("n")
    assert _is(page, b, "drop")
    assert not page.errors


@pytest.mark.parametrize("way", ["Escape", "Control+z", "Space", "dark"])
def test_the_clip_stays(page, studio, project, way):
    open_editor(page, studio)
    a = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    if way == "dark":
        page.locator("#edWhyNot").click(position={"x": 5, "y": 5})
    else:
        page.keyboard.press(way)
    assert page.locator("#edWhyNot").is_hidden() and page.locator("#editor").is_visible()
    page.wait_for_timeout(300)
    assert _clip(a)["review_status"] == "" and page.evaluate("Editor.state().clipIndex") == a
    assert not page.errors


def test_another_status_and_going_on(page, studio, project):
    open_editor(page, studio)
    a = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    page.keyboard.press("y")  # changed his mind
    assert _is(page, a, "keep")
    page.wait_for_function(f"Editor.state().clipIndex !== {a}")
    b = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    row = page.locator("#edList .ed-row:not([aria-current='true'])").last
    want = int(row.get_attribute("data-i"))
    row.click()  # went on without an answer
    assert _is(page, b, "drop")
    assert page.locator("#edWhyNot").is_hidden()
    assert page.evaluate("Editor.state().clipIndex") == db.get_candidate_clips(PROJECT_ID)[want]["clip_index"]
    assert not page.errors


def test_leaving_the_video_keeps_the_choice(page, studio, project):
    open_editor(page, studio)
    a = page.evaluate("Editor.state().clipIndex")
    page.keyboard.press("n")
    page.evaluate("Editor.close()")
    assert _is(page, a, "drop")
    assert page.locator("#editor").is_hidden() and "#v=" not in page.url
    assert not page.errors


def test_reason_by_the_title_and_in_the_menu(page, studio, project):
    open_editor(page, studio)
    a = page.evaluate("Editor.state().clipIndex")
    page.click("#edStatusT")
    assert page.locator("#edMenuWhy").is_hidden()  # only a rejected clip has a reason
    page.click("#edStatusMenu button[data-s='drop']")
    page.keyboard.press("1")
    assert _is(page, a, "drop", "boring")
    page.click("#edShelves [data-f='drop']")
    assert page.locator("#edWhyNot").is_hidden()  # looking at rejected clips asks nothing
    assert page.locator("#edStatusT .ed-sbtn-l").inner_text() == "Не беру · нудно"
    page.click("#edStatusT")
    page.click("#edMenuWhy button[data-why='cutoff']")
    assert _is(page, a, "drop", "cutoff")
    page.click("#edStatusT")
    assert page.locator("#edMenuWhy button[aria-checked='true']").inner_text() == "Обірвано"
    page.click("#edMenuWhy button[data-why='cutoff']")  # once more: no reason
    assert _is(page, a, "drop")
    page.keyboard.press("y")
    assert _is(page, a, "keep")
    assert not page.errors
