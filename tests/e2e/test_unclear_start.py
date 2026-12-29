"""tests/e2e/test_unclear_start.py — step 1: «Без початку незрозуміло» and the «Почати раніше» button."""
import json

from backend import db
from tests.e2e.test_ui import open_editor


def _mark(note):
    with db.get_db() as conn:
        pid, idx, start, end = conn.execute("SELECT project_id, clip_index, start_sec, end_sec FROM candidate_clips "
                                            "WHERE start_sec > 4 ORDER BY start_sec LIMIT 1").fetchone()
        conn.execute("UPDATE candidate_clips SET unclear = ? WHERE project_id = ? AND clip_index = ?",
                     (json.dumps(note(start)), pid, idx))
    return idx, start, end


def test_label_button_and_undo(page, studio, project):
    idx, start, end = _mark(lambda s: {"missing": "не чути питання <b>", "at": s, "start": s - 3})
    open_editor(page, studio)
    title = db.get_candidate_clips(project)[idx - 1]["title"]
    page.locator("#edList [data-i]", has_text=title).first.click()
    page.wait_for_selector("#edUnclear:not([hidden])")
    assert page.inner_text("#edUnclearWhy") == "не чути питання <b>"
    assert page.inner_text("#edEarlier") == "Почати раніше · 3 с"
    colour = "id => getComputedStyle(document.querySelector(id)).color"
    assert page.evaluate(colour, "#edEarlier") == page.evaluate(colour, ".ed-unclear-tag")  # the theme colour, as in the mockup
    with page.expect_response(lambda r: r.url.endswith("/trim")):
        page.click("#edEarlier")
    clip = db.get_candidate_clips(project)[idx - 1]
    assert (clip["start_sec"], clip["end_sec"]) == (round(start - 3, 2), end)
    assert page.locator("#edUnclear").is_hidden()
    page.locator("body").press("Control+z")
    page.wait_for_selector("#edUnclear:not([hidden])")
    page.wait_for_timeout(600)
    assert db.get_candidate_clips(project)[idx - 1]["start_sec"] == start


def test_no_label_on_a_clear_clip(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edUnclear").is_hidden()


def test_a_clip_gemini_did_not_check_says_so(page, studio, project):
    idx, _, _ = _mark(lambda s: {"skipped": s})
    open_editor(page, studio)
    title = db.get_candidate_clips(project)[idx - 1]["title"]
    page.locator("#edList [data-i]", has_text=title).first.click()
    page.wait_for_selector("#edUnchecked:not([hidden])")
    assert page.inner_text("#edUnchecked") == "Початок не перевірено: Gemini не відповів"
    assert page.locator("#edUnclear").is_hidden()
