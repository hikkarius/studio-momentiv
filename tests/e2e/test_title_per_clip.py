"""
tests/e2e/test_title_per_clip.py — «Показувати заголовок» belongs to the clip you switch it on: other clips (even ones
nobody opened) keep their own, and only the button «Для всіх кліпів» carries it to all of them and to new clips.
"""
from backend import db
from tests.e2e.conftest import PROJECT_ID

from .test_step2_layout import open_step2


def _vo(idx):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == idx)["vertical_opts"]


def test_title_switch_is_per_clip_and_button_does_all(page, studio, project):
    clips = sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    me, other = clips[0]["clip_index"], clips[1]["clip_index"]
    open_step2(page, studio)
    db.update_clip_fields(PROJECT_ID, other, review_status="keep", vertical_opts={"frame": "auto", "hook": True})
    page.reload()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.evaluate("localStorage.removeItem('studio-vertical-template')")
    page.click("#vxTabs button[data-t='hook']")
    page.locator("#vxHookOn").check()
    page.wait_for_function("Vertical.state().opts.hook === true")
    page.locator("#vxHookOn").uncheck()
    page.wait_for_function("Vertical.state().opts.hook === false")
    # switching it off here is not remembered for clips that were never opened
    tpl = page.evaluate("JSON.parse(localStorage.getItem('studio-vertical-template') || '{}')")
    assert not tpl.get("hook")
    page.wait_for_timeout(700)
    assert _vo(me)["hook"] is False and _vo(other)["hook"] is True
    # the button: every other clip «В роботі» follows, and new clips get it too
    page.locator("#vxHookAll").click()
    page.locator('.ask-dialog [data-a="yes"]').click()
    page.wait_for_timeout(1500)
    assert _vo(other)["hook"] is False
    assert page.evaluate("JSON.parse(localStorage.getItem('studio-vertical-template')).hook") is False
    assert not page.errors
