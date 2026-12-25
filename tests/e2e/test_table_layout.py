"""Step 1: the row under the video and the row of tools stay whole at every window width, and nothing is said twice."""
import pytest

from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import open_editor

CUT_OFF = """() => {
  const box = document.querySelector('.ed-stage').getBoundingClientRect();
  const seen = [...document.querySelectorAll('.ed-stage-head button, .ed-controls button, .ed-tbar button, #edTc')].filter((b) => b.offsetWidth && !b.closest('.ed-pop'));
  const out = seen.filter((b) => { const r = b.getBoundingClientRect(); return r.right > box.right - 8 || r.left < box.left + 8 || r.bottom > box.bottom; });
  const over = seen.flatMap((a, i) => seen.slice(i + 1).filter((b) => {
    const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
    return x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1;
  }));
  return [...out, ...over].map((b) => b.id || b.textContent);
}"""


@pytest.mark.parametrize("size", [(1920, 992), (1536, 800), (1366, 768), (1120, 800), (390, 844)])
def test_no_button_is_cut_off(page, studio, project, size):
    open_editor(page, studio)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.wait_for_timeout(300)
    assert page.evaluate(CUT_OFF) == []
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("y")  # the clip is taken: its state changes, the row must still fit
    page.click("#edShelves [data-f='keep']")
    page.wait_for_timeout(300)
    assert page.evaluate(CUT_OFF) == []


def test_state_is_shown_once_and_next_becomes_the_main_button(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edKeep").is_visible()
    page.click("#edKeep")
    page.click("#edShelves [data-f='keep']")
    assert page.locator("#edStatusT .ed-sbtn-l").inner_text() == "В роботі"
    page.locator("#edKeep").wait_for(state="hidden")
    assert "pri" in page.locator("#edGoNext").get_attribute("class")


def test_help_holds_the_keys(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edPopHelp").is_hidden()
    page.click("#edHelp")
    assert "масштаб" in page.locator("#edPopHelp").inner_text()
    page.keyboard.press("Escape")
    assert page.locator("#edPopHelp").is_hidden()
    assert not page.errors


SEEN_WHOLE = """(sel) => {
  const e = document.querySelector(sel), r = e.getBoundingClientRect();
  const hit = [[r.left + 14, r.top + 14], [r.right - 14, r.top + 14], [r.left + 14, r.bottom - 14], [r.right - 14, r.bottom - 14]].map(([x, y]) => e.contains(document.elementFromPoint(x, y)));
  return hit.every(Boolean) && e.scrollHeight <= e.clientHeight + 1 && e.scrollWidth <= e.clientWidth + 1;
}"""


@pytest.mark.parametrize("size", [(1920, 992), (1366, 768), (1120, 800), (390, 844)])
def test_menus_open_whole_on_every_screen(page, studio, project, size):
    db.update_clip_fields(PROJECT_ID, 2, cuts=[[35.0, 36.0]], mutes=[[44.0, 44.5, "swear"], [46.0, 46.5, "risky"], [47.0, 47.5, "own"]])
    open_editor(page, studio)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.wait_for_timeout(300)
    for button, menu in [("#edChipTempo", "#edPopTempo"), ("#edChipMute", "#edPopMute"), ("#edActs", "#edStatusMenu"), ("#edStatusT", "#edStatusMenu")]:
        page.click(button)
        page.wait_for_timeout(250)  # the menu fades in
        assert page.evaluate(SEEN_WHOLE, menu), (button, size)
        page.keyboard.press("Escape")
        page.locator(menu).wait_for(state="hidden")
    assert not page.errors


def test_tempo_shows_what_is_really_cut_and_the_mark_stays_off_the_words(page, studio, project):
    db.update_clip_fields(PROJECT_ID, 2, cuts=[[35.0, 36.0]])  # by hand: the search itself finds no pauses in this clip
    open_editor(page, studio)
    assert "−1,0 с" in page.locator("#edPauses").inner_text()
    page.click("#edChipTempo")
    assert page.locator("#edPopTempo button[data-m][aria-pressed='true'] small").inner_text() == "−1,0 с"
    assert page.locator("#edTrack .cut.in").count() == 1  # inside a phrase: a line under the words, not a square over them
    page.click("#edPopTempo button[data-a='all']")
    page.locator("#edTrack .cut:not(.ghost)").wait_for(state="detached")
    assert page.locator("#edPopTempo [data-a='cut'], #edPopTempo .edp-note").first.is_visible()
