"""Step 2, «Заголовок»: colour emoji in the title preview and the emoji picker."""
import pytest

from backend import db

from .conftest import CLIPS
from .test_ui import vx_group  # noqa: F401  (kept for parity with the other step-2 tests)

PID = "2026-12-01_1200_title_emoji_a1b2"


@pytest.fixture(autouse=True)
def _drop_project_after():
    yield
    if db.get_project(PID):
        db.delete_project(PID)


def _open_hook_tab(page, studio):
    if db.get_project(PID):
        db.delete_project(PID)
    db.create_project(PID, "title emoji.mp4", studio["video"], 120.0)
    db.save_candidate_clips(PID, [{"start": s, "end": e, "score": sc, "title": t, "caption": "x", "hashtags": ["#t"]} for s, e, sc, t in CLIPS])
    db.update_project_status(PID, "ready")
    for c in db.get_candidate_clips(PID)[:1]:
        db.update_clip_fields(PID, c["clip_index"], review_status="keep")
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="title emoji").click()
    page.locator("#editor").wait_for(state="visible")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#vxTabs button[data-t='hook']")
    page.check("#vxHookOn")


def test_title_shows_emoji_pictures_and_drops_unknown_ones(page, studio, project):
    _open_hook_tab(page, studio)
    page.fill("#vxHookText", "Celebró antes de tiempo... pobre 🫢😳 \U0001F9B4")  # the bone is not in the set
    page.dispatch_event("#vxHookText", "input")
    imgs = page.locator("#vxHook img.vx-emo")
    assert imgs.count() == 2
    assert [imgs.nth(i).get_attribute("src") for i in range(2)] == ["/emoji/1fae2.png", "/emoji/1f633.png"]
    page.wait_for_function("[...document.querySelectorAll('#vxHook img.vx-emo')].every(i => i.complete && i.naturalWidth > 0)")
    # a plate never leaves the emoji alone on a line: it is glued to the word before it by a no-break space
    assert "pobre <img" in page.inner_html("#vxHook span") or "pobre&nbsp;<img" in page.inner_html("#vxHook span")


def test_emoji_picker_inserts_at_the_cursor_and_searches(page, studio, project):
    _open_hook_tab(page, studio)
    page.fill("#vxHookText", "Lo dudó mucho")
    page.click("#vxEmoBtn")
    assert page.locator("#vxEmoPanel").is_visible()
    page.fill("#vxEmoQ", "телефон")
    assert page.locator("#vxEmoGrid button").count() >= 2
    page.locator("#vxEmoGrid button[data-c='📲']").click()
    assert page.input_value("#vxHookText") == "Lo dudó mucho 📲"
    assert page.locator("#vxHook img.vx-emo").count() == 1
    assert page.evaluate("Vertical.state().opts.hook_text") == "Lo dudó mucho 📲"
    page.fill("#vxEmoQ", "zzzzzz")
    assert page.locator(".vx-emo-none").count() == 1
    page.keyboard.press("Escape")
    assert not page.locator("#vxEmoPanel").is_visible()


def test_title_line_breaks_follow_the_size_slider(page, studio, project):
    """Dragging the title size asks the renderer again: the old breaks must not stay (they once did, and the title jumped)."""
    _open_hook_tab(page, studio)
    page.fill("#vxHookText", "Куди можна потратити шістсот тисяч за один день")
    page.dispatch_event("#vxHookText", "input")
    seen = []
    page.on("response", lambda r: seen.append(r) if r.url.endswith("/api/vertical-hook-lines") else None)
    for v in ("130", "250", "170"):
        seen.clear()
        page.eval_on_selector("#vxHookSize", "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }", v)
        page.wait_for_timeout(800)
        assert seen, v
        want = len(seen[-1].json()["lines"])
        assert page.locator("#vxHook br").count() + 1 == want, (v, want)


def test_emoji_word_has_no_plate_of_its_own(page, studio, project):
    _open_hook_tab(page, studio)
    page.fill("#vxHookText", "Куди можна потратити день 😳?")
    page.dispatch_event("#vxHookText", "input")
    pad = page.eval_on_selector("#vxHook .vx-glue", "e => getComputedStyle(e).paddingLeft + getComputedStyle(e).backgroundColor")
    assert pad == "0pxrgba(0, 0, 0, 0)", pad
