"""Cutting a clip like in CapCut: S cuts, a click picks a piece, Del deletes it, Ctrl+Z brings it back; parts only on purpose."""
from backend import db

from .conftest import PROJECT_ID
from .test_ui import clip, open_editor, wait_for


def _at(page, t):
    page.evaluate("t => { document.getElementById('edVideo').currentTime = t }", t)
    page.wait_for_timeout(150)


def _click_track(page, t, **kw):
    """Clicks the wave under the moment t of the clip (30–50 s, nothing folded yet)."""
    x = page.evaluate("""t => { const T = document.getElementById('edTrack').getBoundingClientRect();
        const p = h => document.querySelector(`#edTrack .hd[data-h=${h}]`).offsetLeft + (h === 'start' ? 2 : 12);
        const s = Editor.state(); return T.x + p('start') + (t - s.start) / (s.end - s.start) * (p('end') - p('start')); }""", t)
    box = page.locator("#edTrack").bounding_box()
    page.mouse.click(x, box["y"] + 118, **kw)


def _three_pieces(page):
    _at(page, 36)
    page.keyboard.press("s")
    assert wait_for(page, lambda: len(clip(2)["splits"]) == 1)
    _at(page, 42)
    page.click("#edCutHere")
    assert wait_for(page, lambda: len(clip(2)["splits"]) == 2)


def test_cut_pick_delete_and_undo(page, studio, project):
    open_editor(page, studio)  # clip №2: 30–50 s
    n = len(db.get_candidate_clips(PROJECT_ID))
    _three_pieces(page)
    a, b = clip(2)["splits"]
    assert abs(a - 36) < 0.7 and abs(b - 42) < 0.7
    assert len(db.get_candidate_clips(PROJECT_ID)) == n  # still one clip
    assert page.locator("#edTrack .pc").count() == 3 and page.locator("#edTrack .sp").count() == 2
    assert page.locator("#edDelPiece").is_disabled()
    page.keyboard.press("Delete")  # nothing is picked: nothing happens
    _click_track(page, 39)
    assert page.locator("#edTrack .pc.on").count() == 1 and page.locator("#edDelPiece").is_enabled()
    assert page.locator("#edTrack .phr.lit").count() >= 1
    page.keyboard.press("Escape")
    assert page.locator("#edDelPiece").is_disabled()
    _click_track(page, 39)
    page.keyboard.press("Delete")
    assert wait_for(page, lambda: clip(2)["removed"] == [[a, b]])
    assert (clip(2)["start_sec"], clip(2)["end_sec"], clip(2)["cuts"]) == (30.0, 50.0, [])
    mark = page.locator("#edTrack .rm b")
    assert mark.text_content().startswith("✂") and page.locator("#edTrack .sp").count() == 0
    assert page.locator("#edLen").inner_text().startswith(f"{20 - (b - a):.1f}".replace(".", ","))
    assert page.locator("#edWords .ed-wgone").count() == 1
    page.keyboard.press("Control+KeyZ")
    assert wait_for(page, lambda: clip(2)["removed"] == [])
    assert page.locator("#edTrack .pc").count() == 3
    page.keyboard.press("Control+KeyY")
    assert wait_for(page, lambda: clip(2)["removed"] == [[a, b]])
    page.locator("#edTrack .rm b").click()  # the mark brings the piece back too
    assert wait_for(page, lambda: clip(2)["removed"] == [])
    assert not page.errors


def test_first_piece_moves_the_start_and_edges_can_be_dragged(page, studio, project):
    open_editor(page, studio)
    _three_pieces(page)
    a, b = clip(2)["splits"]
    _click_track(page, 32)
    page.click("#edDelPiece")
    assert wait_for(page, lambda: clip(2)["start_sec"] == a)
    assert clip(2)["removed"] == [] and page.locator("#edTrack .pc").count() == 2
    page.keyboard.press("Control+KeyZ")
    assert wait_for(page, lambda: clip(2)["start_sec"] == 30.0)
    _click_track(page, 39)
    page.click("#edDelPiece")
    assert wait_for(page, lambda: clip(2)["removed"] == [[a, b]])
    h = page.locator("#edTrack .rh[data-s='1']").bounding_box()
    page.mouse.move(h["x"] + 11, h["y"] + 4)
    page.mouse.down()
    page.mouse.move(h["x"] + 95, h["y"] + 4, steps=6)
    page.mouse.up()
    assert wait_for(page, lambda: clip(2)["removed"][0][1] > b + 0.4)
    assert clip(2)["removed"][0][0] == a
    assert not page.errors


def test_mark_menu_makes_parts_or_takes_the_cut_away(page, studio, project):
    open_editor(page, studio)
    n = len(db.get_candidate_clips(PROJECT_ID))
    _three_pieces(page)
    a, b = clip(2)["splits"]
    page.locator("#edTrack .sp b").last.click(button="right")
    page.click("#edPop [data-p='off']")
    assert wait_for(page, lambda: clip(2)["splits"] == [a])
    page.locator("#edTrack .sp b").click()  # a plain click opens the same menu
    page.click("#edPop [data-p='parts']")
    assert wait_for(page, lambda: len(db.get_candidate_clips(PROJECT_ID)) == n + 1)
    assert clip(2)["end_sec"] == a and clip(2)["story_group"]
    assert not page.errors


def test_preview_jumps_over_the_deleted_piece(page, studio, project):
    db.update_clip_fields(PROJECT_ID, 2, removed=[[36.0, 42.0]], cuts_off=True)
    open_editor(page, studio)
    _at(page, 35.6)
    page.evaluate("window.__seen = []; document.getElementById('edVideo').addEventListener('timeupdate', e => __seen.push(e.target.currentTime))")
    page.keyboard.press("Space")
    page.wait_for_function("document.getElementById('edVideo').currentTime > 42.3", timeout=8000)
    assert not [t for t in page.evaluate("__seen") if 36.4 < t < 41.9]
    assert not page.errors


def test_pause_numbers_are_counted_again_after_a_delete(page, studio, project):
    open_editor(page, studio)
    asked = []
    page.on("request", lambda r: asked.append(bool(clip(2)["removed"])) if r.url.endswith("/clips/2/pauses/preview") else None)
    _three_pieces(page)
    _click_track(page, 39)
    page.keyboard.press("Delete")
    assert wait_for(page, lambda: any(asked))  # asked when the piece is already deleted in the base
    assert not page.errors
