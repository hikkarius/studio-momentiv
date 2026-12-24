"""Right-button menu of a clip: «Розділити на 2/3 частини» and «Склеїти з наступним/попереднім»."""
from backend import db

from .conftest import PROJECT_ID
from .test_stories_ui import story, story_project  # noqa: F401  (fixture)
from .test_ui import open_editor, wait_for


def _clips():
    return db.get_candidate_clips(PROJECT_ID)


def test_split_story_in_three_and_glue_back_from_the_menu(page, studio, story_project):
    open_editor(page, studio)
    row = page.locator("#edList .ed-row", has_text="Історія з митницею")
    row.click(button="right")
    page.click("#edMenuMore")
    assert page.locator("#edSubSplit").is_visible() and page.locator("#edSplit3").is_hidden()  # closed until opened
    page.hover("#edSubSplit")
    assert page.locator("#edSplit2").is_visible() and page.locator("#edSplit3").is_visible()
    page.hover("#edSubGlue")
    assert page.locator("#edSplit3").is_hidden()  # only one submenu at a time
    assert page.locator("#edMergeNext").is_hidden() and page.locator("#edMergePrev").is_visible()  # the short clip is before it
    page.hover("#edSubSplit")
    page.click("#edSplit3")
    assert wait_for(page, lambda: len(_clips()) == 4)
    parts = [c for c in _clips() if "Історія з митницею" in c["title"]]
    assert [c["title"].rsplit(" · ", 1)[1] for c in sorted(parts, key=lambda c: c["start_sec"])] == ["1/3", "2/3", "3/3"]
    assert (min(c["start_sec"] for c in parts), max(c["end_sec"] for c in parts)) == (20.0, 110.0)
    assert wait_for(page, lambda: page.locator("#edList .ed-row", has_text="Історія з митницею").count() == 3)

    # glue the middle part to the next one, then the result to the previous one
    mid = page.locator("#edList .ed-row", has_text="2/3")
    page.evaluate("document.getElementById('edToast').classList.remove('on', 'act')")  # the «↶ Повернути» toast sits over the strip
    mid.click(button="right", force=True)
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeNext")
    assert wait_for(page, lambda: len(_clips()) == 3)
    page.evaluate("document.getElementById('edToast').classList.remove('on', 'act')")
    page.locator("#edList .ed-row", has_text="1/2").click(button="right", force=True)
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeNext")
    assert wait_for(page, lambda: any(c["title"] == "Історія з митницею" and (c["start_sec"], c["end_sec"]) == (20.0, 110.0) for c in _clips()))
    assert not page.errors


def test_menu_hides_split_for_short_clips(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Короткий момент").click(button="right")
    page.click("#edMenuMore")
    assert page.locator("#edSubSplit").is_hidden()  # 17 s: no 15 + 15
    page.hover("#edSubGlue")
    assert page.locator("#edMergeNext").is_visible()


def _story_pieces():
    return sorted([c for c in _clips() if "Історія з митницею" in c["title"]], key=lambda c: c["start_sec"])


def _parts_here(page):
    """«Розділити на частини ▸ Тут, де стоїть плеєр»: the way to make two videos of one (S only cuts pieces)."""
    page.evaluate("document.getElementById('edToast').classList.remove('on', 'act')")
    page.locator("#edList .ed-row[aria-current='true']").click(button="right", force=True)
    page.click("#edMenuMore")
    page.hover("#edSubSplit")
    page.click("#edSplitHere")


def test_parts_at_the_player_from_the_menu_then_group_seam_and_glue(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Історія з митницею").click()
    page.wait_for_function("Editor.state().clipIndex === 2")
    page.evaluate("document.getElementById('edVideo').currentTime = 50")
    _parts_here(page)
    assert wait_for(page, lambda: len(_story_pieces()) == 2)
    a, b = _story_pieces()
    assert abs(a["end_sec"] - 50) < 1.6 and a["story_group"] == b["story_group"] and b["title"].endswith("2/2")
    page.locator("#edList .ed-row", has_text="2/2").click()
    page.wait_for_function(f"Editor.state().clipIndex === {b['clip_index']}")
    page.evaluate("document.getElementById('edVideo').currentTime = 80")
    _parts_here(page)
    assert wait_for(page, lambda: len(_story_pieces()) == 3)
    assert {c["story_group"] for c in _story_pieces()} == {a["story_group"]}
    # one gold frame around the three cards, a badge on each, the label above
    page.wait_for_function("document.querySelectorAll('#edList .ed-grp .ed-row').length === 3")  # the list redraws after the answer
    assert page.locator("#edList .ed-grp-lab").inner_text().startswith("⛓ Одна історія · 3 частини")
    assert page.locator("#edList .ed-part").count() == 3
    # the seam on the track moves the border between two neighbours
    page.locator("#edList .ed-row", has_text="2/3").click()
    page.wait_for_function("document.querySelectorAll('#edTrack .seam').length === 2")
    assert page.locator("#edTrack .pband.on").count() == 1 and page.locator("#edTrack .pband.dim").count() == 2  # the story is one stretch
    assert page.locator("#edTrack .partlab.grp").count() == 3
    box = page.locator("#edTrack .seam").last.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + 30
    mid = _story_pieces()[1]
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x - 40, y, steps=5); page.mouse.up()
    assert wait_for(page, lambda: _story_pieces()[1]["end_sec"] < mid["end_sec"] - 1)
    p = _story_pieces()
    assert p[1]["end_sec"] == p[2]["start_sec"]
    # × glues the part to the neighbour; the last glue dissolves the frame
    page.locator("#edTrack .seam .x").last.click()
    assert wait_for(page, lambda: len(_story_pieces()) == 2)
    page.locator("#edTrack .seam .x").first.click()
    assert wait_for(page, lambda: len(_story_pieces()) == 1)
    assert _story_pieces()[0]["story_group"] is None and _story_pieces()[0]["title"] == "Історія з митницею"
    assert not page.errors


def test_click_on_a_muted_part_of_the_track_switches_focus(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Історія з митницею").click()
    page.evaluate("document.getElementById('edVideo').currentTime = 50")
    _parts_here(page)
    assert wait_for(page, lambda: len(_story_pieces()) == 2)
    page.wait_for_function("document.querySelectorAll('#edTrack .pband').length === 2")
    first, second = _story_pieces()
    assert page.evaluate("Editor.state().clipIndex") == first["clip_index"]
    page.locator("#edTrack .pband.dim").click()
    page.wait_for_function(f"Editor.state().clipIndex === {second['clip_index']}")
    assert page.locator("#edTrack .pband.on").count() == 1 and page.locator("#edTrack .pband.dim").count() == 1
    assert not page.errors


def test_glue_with_any_clip_chosen_from_a_list(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 40.0, "end": 58.0, "score": 70, "title": "Другий"},
        {"start": 62.0, "end": 80.0, "score": 60, "title": "Третій"},
        {"start": 85.0, "end": 119.0, "score": 50, "title": "Четвертий"},
    ])
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    pick = page.locator("#edMergePick")
    pick.wait_for(state="visible")
    assert pick.locator("button").count() == 3 and page.locator("#edStatusMenu").is_hidden()
    assert "вирізається" in pick.locator("button", has_text="Третій").inner_text()
    pick.locator("button", has_text="Третій").click()
    assert wait_for(page, lambda: len(_clips()) == 3)
    glued = next(c for c in _clips() if c["title"] == "Перший")
    assert (glued["start_sec"], glued["end_sec"]) == (5.0, 80.0) and [20.0, 62.0] in glued["cuts"]
    assert not page.errors


def test_glue_list_shows_the_same_shelf_first(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 40.0, "end": 58.0, "score": 70, "title": "Другий"},
        {"start": 62.0, "end": 80.0, "score": 60, "title": "Третій"},
    ])
    third = next(c for c in _clips() if c["title"] == "Третій")
    db.update_clip_fields(PROJECT_ID, third["clip_index"], review_status="keep")  # the other two stay «Нові»
    open_editor(page, studio)
    first = "Перший"
    page.locator("#edList .ed-row", has_text=first).first.click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    pick = page.locator("#edMergePick")
    pick.wait_for(state="visible")
    assert "Нові" in pick.locator("h4").inner_text()
    assert pick.locator("button[data-i]").count() == 1 and pick.locator("button[data-all]").is_visible()
    pick.locator("button[data-all]").click()
    assert pick.locator("button[data-i]").count() == 2 and pick.locator("button[data-all]").count() == 0
    assert not page.errors


def _settled(page, n):
    """The base has n clips and the strip shows it (2 = the glued frame is there): only then can Ctrl+Z undo it."""
    assert wait_for(page, lambda: len(_clips()) == n)
    assert wait_for(page, lambda: page.locator("#edList .ed-grp-lab", has_text="Склеєно").count() == 3 - n)


def test_ctrl_z_and_toast_undo_a_glue_and_ctrl_y_does_it_again(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 40.0, "end": 58.0, "score": 70, "title": "Другий"},
        {"start": 62.0, "end": 80.0, "score": 60, "title": "Третій"},
    ])
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    page.locator("#edMergePick button", has_text="Другий").click()
    _settled(page, 2)
    page.keyboard.press("Control+KeyZ")
    _settled(page, 3)
    assert next(c for c in _clips() if c["title"] == "Перший")["end_sec"] == 20.0
    page.keyboard.press("Control+KeyY")
    _settled(page, 2)
    page.keyboard.press("Control+KeyZ")
    _settled(page, 3)
    # the toast button right after a glue does the same
    page.locator("#edList .ed-row", has_text="Перший").click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    page.locator("#edMergePick button", has_text="Другий").click()
    _settled(page, 2)
    page.locator("#edToast .ed-toast-undo").click()
    _settled(page, 3)
    assert not page.errors


def test_glued_far_clips_stand_in_one_frame_in_the_strip(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 40.0, "end": 58.0, "score": 70, "title": "Другий"},
    ])
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    page.locator("#edMergePick button", has_text="Другий").click()
    assert wait_for(page, lambda: len(_clips()) == 1)
    grp = page.locator("#edList .ed-grp")
    grp.wait_for(state="visible")
    assert "Склеєно" in grp.locator(".ed-grp-lab").inner_text() and "2 кліпи" in grp.locator(".ed-grp-lab").inner_text()
    assert grp.locator(".ed-row").count() == 2
    assert "Кліп 1/2" in grp.inner_text() and "Кліп 2/2" in grp.inner_text()
    h = page.evaluate("[...document.querySelectorAll('#edList .ed-row')].map(r => Math.round(r.getBoundingClientRect().height))")
    assert len(set(h)) == 1, h  # every card in the strip has the same height
    assert not page.errors


def test_glued_clip_shows_a_stik_on_the_track_and_unglues_from_it(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 60.0, "end": 78.0, "score": 70, "title": "Другий"},
    ])
    db.merge_clips(PROJECT_ID, 1, 2)
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").first.click()
    fold = page.locator("#edTrack .fold")
    fold.wait_for(state="visible")
    assert page.locator("#edTrack .cut").count() == 0  # no long hatched cut for the 40 s between the pieces
    labs = page.locator("#edTrack .partlab.glab").all_inner_texts()
    assert labs[0].startswith("Кліп 1 з 2") and labs[1].startswith("Кліп 2 з 2")
    # the two pieces take the track, the стик is narrow: the 40 s cut out are folded
    box, tr = fold.bounding_box(), page.locator("#edTrack").bounding_box()
    assert tr["x"] + tr["width"] * 0.3 < box["x"] < tr["x"] + tr["width"] * 0.7
    page.locator("#edList .ed-row", has_text="Перший").first.click(button="right")
    page.click("#edMenuMore")
    assert "два кліпи" in page.locator("#edMenuUnglue").inner_text()  # the same in the clip menu
    page.keyboard.press("Escape")
    fold.click()
    page.locator("#edPop button[data-p='unglue']").click()
    assert wait_for(page, lambda: len(_clips()) == 2)
    a, b = sorted(_clips(), key=lambda c: c["start_sec"])
    assert (a["start_sec"], a["end_sec"], b["start_sec"], b["end_sec"]) == (5.0, 20.0, 60.0, 78.0)
    assert not page.errors


def test_drop_a_piece_of_a_glued_clip_from_the_stik_menu(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 60.0, "end": 78.0, "score": 70, "title": "Другий"},
    ])
    db.merge_clips(PROJECT_ID, 1, 2)
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").first.click()
    page.locator("#edTrack .fold").click()
    page.locator("#edPop button[data-p='drop'][data-k='1']").click()
    assert wait_for(page, lambda: (_clips()[0]["start_sec"], _clips()[0]["end_sec"]) == (60.0, 78.0))
    page.wait_for_function("!document.querySelector('#edTrack .fold')")
    page.evaluate("document.getElementById('edToast').classList.remove('on', 'act')")
    page.keyboard.press("Control+z")
    assert wait_for(page, lambda: (_clips()[0]["start_sec"], _clips()[0]["end_sec"]) == (5.0, 78.0))
    assert not page.errors


def test_third_far_clip_can_join_a_glued_clip_and_the_track_shows_three_pieces(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 20.0, "score": 80, "title": "Перший"},
        {"start": 40.0, "end": 55.0, "score": 70, "title": "Другий"},
        {"start": 90.0, "end": 105.0, "score": 60, "title": "Третій"},
    ])
    db.merge_clips(PROJECT_ID, 1, 2)
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").first.click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    btn = page.locator("#edMergePick button", has_text="Третій")
    assert btn.is_enabled()
    btn.click()
    assert wait_for(page, lambda: len(_clips()) == 1 and _clips()[0]["end_sec"] == 105.0)
    page.wait_for_function("document.querySelectorAll('#edTrack .fold').length === 2")
    assert page.locator("#edTrack .partlab.glab").count() == 3
    assert page.locator("#edWords .ed-wseam").all_inner_texts() == ["⛓ Кліп 2", "⛓ Кліп 3"]
    assert not page.errors


def test_story_switch_of_a_glued_clip_counts_what_plays(page, studio, story_project):
    db.save_candidate_clips(PROJECT_ID, [
        {"start": 5.0, "end": 45.0, "score": 80, "title": "Перший"},
        {"start": 70.0, "end": 110.0, "score": 70, "title": "Другий"},
    ])
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Перший").click(button="right")
    page.click("#edMenuMore")
    page.hover("#edSubGlue")
    page.click("#edMergeAny")
    page.locator("#edMergePick button", has_text="Другий").click()
    assert wait_for(page, lambda: len(_clips()) == 1)
    page.locator("#edList .ed-row").first.click()
    page.wait_for_selector("#edStory:not([hidden])")
    # 40 s + 40 s play: the 25 s of video between them is cut out, so it is not in the numbers (1:20, not 1:45)
    assert "1:20" in page.locator("#edStoryWhole").inner_text()
    assert not page.errors
