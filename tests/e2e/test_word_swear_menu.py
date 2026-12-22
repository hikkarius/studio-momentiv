"""tests/e2e/test_word_swear_menu.py — step 2, «Слова»: the word menu opens at the word, and «Це мат» stars the word out in the
captions (with or without silencing it in the sound)."""
from playwright.sync_api import expect

from tests.e2e.test_ui import clip, keep_first_clip, open_editor, vx_tab, wait_for


def first_idx():
    from backend import db
    from tests.e2e.conftest import PROJECT_ID
    return min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])["clip_index"]


def test_word_menu_next_to_word_and_swear_modes(page, studio, project):
    keep_first_clip()
    idx = first_idx()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    chip = page.locator("#vxWords button[data-i='6']")
    chip.scroll_into_view_if_needed()
    chip.click()
    pop = page.locator("#vxWedit")
    assert pop.is_visible()
    cb, pb = chip.bounding_box(), pop.bounding_box()
    assert abs(pb["y"] - (cb["y"] + cb["height"])) < 60 or abs((pb["y"] + pb["height"]) - cb["y"]) < 60  # right at the word
    raw = page.input_value("#vxWinput")

    # sound + captions
    page.click("#vxWmBoth")
    page.click("#vxWsave")
    assert wait_for(page, lambda: len(clip(idx)["mutes"]) == 1 and clip(idx)["mutes"][0][2] == "swear")
    page.wait_for_function("document.querySelector('#vxWords button[data-i=\"6\"]').classList.contains('swear')")
    expect(page.locator("#vxWords button[data-i='6']")).to_contain_text("*")
    assert "Заглушено" in page.locator("#vxSwearNote").inner_text()

    # only the captions: the sound comes back
    page.locator("#vxWords button[data-i='6']").click()
    assert page.input_value("#vxWinput") == raw  # the editor shows the real word
    page.click("#vxWmSubs")
    page.click("#vxWsave")
    assert wait_for(page, lambda: clip(idx)["mutes"] == []
                    and any(e.get("s") for e in clip(idx)["vertical_opts"].get("edits", {}).values()))
    page.wait_for_function("document.querySelector('#vxWords button[data-i=\"6\"]').classList.contains('swear')")
    expect(page.locator("#vxWords button[data-i='6']")).to_contain_text("*")

    # not a swear word any more
    page.locator("#vxWords button[data-i='6']").click()
    page.click("#vxWmSubs")  # toggles off
    page.click("#vxWsave")
    assert wait_for(page, lambda: not any(e.get("s") for e in clip(idx)["vertical_opts"].get("edits", {}).values()))
    page.wait_for_function("!document.querySelector('#vxWords button[data-i=\"6\"]').classList.contains('swear')")
    assert page.locator("#vxWords button[data-i='6']").inner_text() == raw
    assert not page.errors


def test_editor_mute_shows_in_vertical_captions(page, studio, project):
    """A word muted in the table is starred out in step 2 right away, and marked as a swear word in «Слова»."""
    from backend import db
    from tests.e2e.conftest import PROJECT_ID
    keep_first_clip()
    idx = first_idx()
    db.update_clip_fields(PROJECT_ID, idx, mutes=[[8.1, 8.3, "swear"]], mutes_off=False)  # the word at 8.0-8.4
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    assert page.locator("#vxWords button.swear").count() == 1
    assert "*" in page.locator("#vxWords button.swear").inner_text()
    assert not page.errors
