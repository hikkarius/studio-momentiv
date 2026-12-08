"""Screenshots of the main screens (dark and light). See conftest.py for how to run and update them."""
import pytest

from e2e.test_ui import keep_first_clip, open_editor

pytestmark = pytest.mark.visual


def test_home(vpage, studio, project, snap):
    vpage.goto(studio["url"] + "/")
    vpage.locator(".history-item-left", has_text="Тестовий подкаст").wait_for()
    snap("home")


def test_settings_modal(vpage, studio, project, snap):
    vpage.goto(studio["url"] + "/")
    vpage.locator(".history-item-left", has_text="Тестовий подкаст").wait_for()
    vpage.evaluate("Settings.open()")
    vpage.locator("[role=tab][data-tab=clips][aria-selected=true]").wait_for()
    # only the window: the home page thumbnail under the backdrop would otherwise get its mask painted over the modal
    snap("settings-clips", scope="#settingsScreen")


def test_editor_step1_with_clip_strip(vpage, studio, project, snap):
    open_editor(vpage, studio)
    vpage.locator("#edShelves").wait_for()
    # the clip strip must be a row of cards, not giant text lines (the 2026-11 CSS class bug)
    rows = vpage.locator("#edList .ed-row")
    rows.first.wait_for()
    assert rows.count() == 4
    heights = rows.evaluate_all("els => els.map(e => Math.round(e.getBoundingClientRect().height))")
    assert max(heights) < 200, heights
    snap("editor-step1", scope="#editor")


# ─── Step 2 (vertical editor). Its baselines are added only once the redesign is committed: until
# then they were `optional`; now a missing baseline fails like any other.

def open_step2(page, studio):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.wait_for_function("Vertical.state().words > 0")
    page.wait_for_timeout(600)


def test_editor_step2_vertical(vpage, studio, project, snap):
    open_step2(vpage, studio)
    snap("editor-step2", scope="#editor")


def test_editor_step2_templates_window(vpage, studio, project, snap):
    open_step2(vpage, studio)
    vpage.click("#vxTplBtn")
    vpage.locator("#vxTplModal").wait_for(state="visible")
    # only the window: masks are painted over everything, so the editor's masked filmstrip under the
    # backdrop used to show through the window as a purple bar (a test artefact, not in the studio)
    snap("step2-templates", scope="#vxTplModal")


def test_editor_step2_all_together(vpage, studio, project, snap):
    open_step2(vpage, studio)
    vpage.click("#vxToList")
    vpage.locator("#vxList").wait_for(state="visible")
    snap("step2-all-together", scope="#editor")
