"""Step 2: picking a font for the subtitles and the title (drop-down with a Кирилиця / Латиниця switch)."""
import pytest

from backend import db

from .conftest import CLIPS
from .test_ui import vx_group

PID = "2026-12-01_1200_font_picker_a1b2"


@pytest.fixture(autouse=True)
def _drop_project_after():
    """The e2e database is shared by the whole run: a project left here made the home page of later tests non-empty."""
    yield
    if db.get_project(PID):
        db.delete_project(PID)


def _project(studio):
    if db.get_project(PID):
        db.delete_project(PID)
    db.create_project(PID, "font picker.mp4", studio["video"], 120.0)
    db.save_candidate_clips(PID, [{"start": s, "end": e, "score": sc, "title": t, "caption": "x", "hashtags": ["#t"]} for s, e, sc, t in CLIPS])
    db.update_project_status(PID, "ready")
    for c in db.get_candidate_clips(PID)[:1]:
        db.update_clip_fields(PID, c["clip_index"], review_status="keep")


def test_font_picker_changes_subtitles_and_title(page, studio, project):
    _project(studio)
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="font picker").click()
    page.locator("#editor").wait_for(state="visible")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_group(page, "style", "text")
    page.click("#vxFont .vx-fsel")
    pop = page.locator("#vxFont .vx-fpop")
    assert pop.is_visible()
    # Cyrillic list first; Latin-only fonts sit behind the switch
    assert page.locator("#vxFont .vx-flist button[data-v='pacifico']").count() == 1
    assert page.locator("#vxFont .vx-flist button[data-v='bebas']").count() == 0
    page.click("#vxFont [data-s='lat']")
    assert page.locator("#vxFont .vx-fnote").is_visible()
    page.keyboard.press("Escape")  # right after a click in the list: it is rebuilt, but keeps the focus
    assert not pop.is_visible()
    page.click("#vxFont .vx-fsel")
    page.click("#vxFont [data-s='lat']")
    page.click("#vxFont .vx-flist button[data-v='bebas']")
    assert not pop.is_visible()
    assert page.evaluate("Vertical.state().opts.font") == "bebas"
    assert page.evaluate("document.getElementById('vxPhone').dataset.ff") == "1"
    # the title has its own field
    page.click("#vxTabs button[data-t='hook']")
    page.check("#vxHookOn")
    vx_group(page, "hook", "set")
    page.click("#vxHookFont .vx-fsel")
    page.click("#vxHookFont [data-s='cyr']")  # the last used list (Latin) stays open until switched
    page.click("#vxHookFont .vx-flist button[data-v='rubik']")
    assert page.evaluate("Vertical.state().opts.hook_font") == "rubik"
    # back to the style's own font
    vx_group(page, "style", "text")
    page.click("#vxFont .vx-fsel")
    page.click("#vxFont .vx-flist button.plain")
    assert page.evaluate("Vertical.state().opts.font") is None


def test_undo_redo_works_on_every_tab(page, studio, project):
    """One history for all tabs: Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y, but not inside a text field."""
    _project(studio)
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="font picker").click()
    page.locator("#editor").wait_for(state="visible")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_group(page, "style", "text")
    before = page.evaluate("Vertical.state().opts.font")
    page.click("#vxFont .vx-fsel")
    page.click("#vxFont [data-s='lat']")
    page.click("#vxFont .vx-flist button[data-v='bebas']")
    assert page.evaluate("Vertical.state().opts.font") == "bebas"
    page.wait_for_timeout(700)
    page.click("#vxTabs button[data-t='hook']")
    page.click("#vxHookOn", force=True)
    on = page.evaluate("Vertical.state().opts.hook")
    page.keyboard.press("Control+z")  # the title switch
    assert page.evaluate("Vertical.state().opts.hook") != on
    page.keyboard.press("Control+Shift+Z")
    assert page.evaluate("Vertical.state().opts.hook") == on
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")  # the font, from another tab
    assert page.evaluate("Vertical.state().opts.font") == before
    page.keyboard.press("Control+y")
    assert page.evaluate("Vertical.state().opts.font") == "bebas"
