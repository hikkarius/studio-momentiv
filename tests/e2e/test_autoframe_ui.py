"""
tests/e2e/test_autoframe_ui.py — «Авто» with two people: the «Кого показувати» row appears, a choice is saved
from the playhead on and changes the plan, a mark can be taken off (face search is faked here;
tests/test_autoframe.py checks the planner).
"""
import vertical_render as vr
from backend import db
from tests.e2e.conftest import PROJECT_ID
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_group, vx_tab
from tests.test_autoframe import QUIET, TALK, two_shot


def test_focus_entry_for_two_people(page, studio, project, monkeypatch):
    from backend import server
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):  # an earlier test's fake faces
        f.unlink()
    # the left person talks the whole clip; the clips are ~20 s
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    assert page.locator("#vxSecOpen").is_visible() and page.locator("#vxFocusPick").is_hidden()  # the old buttons are gone
    assert "говорить" in page.locator("#vxNote").inner_text()

    page.click("#vxSecOpen")
    page.click("#vxSecTiles button[data-v='right']")
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    assert page.locator("#vxSecTiles button[data-v='right']").get_attribute("aria-pressed") == "true"
    page.wait_for_timeout(700)  # the save is debounced
    clip = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")
    assert clip["vertical_opts"]["focus"] == [[0, "right"]]

    page.click("#vxSecTiles button[data-v='both']")
    page.wait_for_function("Vertical.state().sec.marks[0][1] === 'both'")
    page.wait_for_function("document.getElementById('vxNote').innerText.includes('навпіл')")  # the plan comes back a moment later

    page.click("#vxSecAuto")
    page.wait_for_function("Vertical.state().sec.marks.length === 0")
    assert not page.errors


def test_filmstrip_tiles_lane_and_seek(page, studio, project, monkeypatch):
    """The strip under the phone: tiles along the clip, a «who» lane for Авто, click and arrows seek."""
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.wait_for_function("Vertical.state().strip.tiles >= 12", timeout=20000)
    page.wait_for_function("Vertical.state().strip.lane.length > 0")
    assert not page.evaluate("Vertical.state().strip.laneHidden")
    strip = page.locator("#vxStrip")
    assert strip.get_attribute("role") == "slider"
    box = strip.bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + 20)
    t = page.evaluate("Editor.state().time - Editor.state().start")
    dur = float(strip.get_attribute("aria-valuemax"))
    assert abs(t - dur / 2) < 0.6
    assert page.locator("#vxTc").inner_text().startswith("0:")
    strip.focus()
    page.keyboard.press("ArrowRight")
    t2 = page.evaluate("Editor.state().time - Editor.state().start")
    assert abs(t2 - (t + 1)) < 0.3
    # a chip seeks and opens its menu; nothing is chosen until a tile is picked
    page.locator("#vxLane button").first.click()
    page.locator("#vxLanePop").wait_for(state="visible")
    assert page.evaluate("Vertical.state().sec.marks") == []
    page.keyboard.press("Escape")
    page.locator("#vxLanePop").wait_for(state="hidden")
    # another framing: just the tiles
    page.click("#vxFrame button[data-v='blur']")
    page.wait_for_function("Vertical.state().strip.laneHidden")
    assert page.evaluate("Vertical.state().strip.tiles") >= 12
    assert not page.errors


def test_one_person_hint_in_the_panel(page, studio, project, monkeypatch):
    """One person found: say so next to the buttons (the choice changes nothing now). Two people: no such hint."""
    from backend import server
    from tests.test_autoframe import face
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):  # the test project's earlier fake faces
        f.unlink()
    one = [[0.25 * i, [face(0.4, 0.1)]] for i in range(100)]
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": one})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.click("#vxSecOpen")
    page.locator("#vxSecNote").wait_for(state="visible")
    assert "одна людина" in page.locator("#vxSecNote").inner_text() and "жовту рамку" in page.locator("#vxSecNote").inner_text()
    assert "одна людина" in page.locator("#vxSecBadge").inner_text()
    tile = page.locator("#vxSecTiles button[data-v='right']")
    assert tile.get_attribute("aria-disabled") == "true" and page.locator("#vxSecTiles button[data-v='auto']").get_attribute("aria-disabled") == "false"
    tile.evaluate("e => e.click()")  # (the tile may sit under the sticky «Готово» row on a short screen) nothing is chosen; the yellow frame pulses instead (a real click on an aria-disabled tile works)
    page.wait_for_function("document.getElementById('vxSecBx').classList.contains('pulse')")
    assert page.evaluate("Vertical.state().sec.marks") == []
    assert not page.errors


def _open_sec(page, studio, monkeypatch, samples):
    from backend import server
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": samples})
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):
        f.unlink()
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.click("#vxSecOpen")
    page.locator("#vxSecEd").wait_for(state="visible")


def _seg(page):
    return page.evaluate("Vertical.state().sec.segs")


def test_seconds_panel_select_split_drag_remove(page, studio, project, monkeypatch):
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    page.wait_for_function("document.querySelectorAll('#vxSecBx .person').length === 2")  # both people have a box
    assert page.locator("#vxSecBx .crop").count() >= 1  # the yellow rectangle: what the phone shows
    assert len(_seg(page)) == 1 and _seg(page)[0][2] == "auto"
    # split at 6 s; the right part goes to «Правий» (a click on the person's box does the same)
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 6")
    page.wait_for_timeout(300)
    page.click("#vxSecSplit")
    segs = _seg(page)
    assert len(segs) == 2 and abs(segs[0][1] - 6) < 0.15
    page.locator("#vxSecBx .person.right").click()
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    assert page.evaluate("Vertical.state().sec.marks")[0][1] == "right"
    # a chip only seeks; the choice does not change
    page.locator("#vxSecLane .seg").first.click()
    assert page.evaluate("Vertical.state().sec.marks")[0][1] == "right"
    assert abs(page.evaluate("Editor.state().time - Editor.state().start")) < 0.3
    # the right part gets «Обидва» for 3 s more (drag the border = «to» of the first part: 6 → 9 by the field)
    page.locator("#vxSecLane .seg").first.click()
    page.fill("#vxSecTo", "9,0")
    page.locator("#vxSecTo").dispatch_event("change")
    page.wait_for_function("Math.abs(Vertical.state().sec.segs[0][1] - 9) < 0.05")
    # drag the white handle back to ~5 s
    page.wait_for_function("document.querySelectorAll('#vxSecLane .hd').length === 1")
    page.wait_for_timeout(300)  # the lane has been redrawn after the field change
    h = page.locator("#vxSecLane .hd").first.bounding_box()
    lane = page.locator("#vxSecLane").bounding_box()
    dur = page.evaluate("Vertical.state().sec.segs.slice(-1)[0][1]")
    page.mouse.move(h["x"] + h["width"] / 2, h["y"] + 10)
    page.mouse.down()
    page.mouse.move(lane["x"] + lane["width"] * 5 / dur, h["y"] + 10, steps=6)
    page.mouse.up()
    page.wait_for_function("Math.abs(Vertical.state().sec.segs[0][1] - 5) < 0.3")
    # remove the second part: the first one takes its place
    page.locator("#vxSecLane .seg").last.click()
    page.click("#vxSecDel")
    page.wait_for_function("Vertical.state().sec.segs.length === 1")
    assert page.evaluate("Vertical.state().sec.marks") == []  # the first part was «Авто»: nothing is marked any more
    # «Усе авто» and «Готово»
    page.locator("#vxSecTiles button[data-v='both']").click()
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    page.click("#vxSecAuto")
    page.wait_for_function("Vertical.state().sec.marks.length === 0")
    page.click("#vxSecDone")
    assert page.locator("#vxSecEd").is_hidden()
    assert not page.errors


def test_seconds_panel_old_open_ended_marks_still_work(page, studio, project, monkeypatch):
    """Marks saved before the panel («from here to the end / the next mark») show up as segments."""
    keep_first_clip()
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], vertical_opts={"focus": [[3.0, "left"], [7.0, "both"]]})
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    segs = _seg(page)
    assert [s[2] for s in segs] == ["auto", "left", "both"]
    assert abs(segs[1][0] - 3) < 0.05 and abs(segs[2][0] - 7) < 0.05
    assert not page.errors


def test_seconds_panel_move_and_zoom_the_crop_rectangle(page, studio, project, monkeypatch):
    """The yellow rectangle on the whole frame is draggable like the picture on the phone; «Скинути рамки» undoes it."""
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    page.wait_for_function("document.querySelector('#vxSecBx .crop.drag')")
    assert page.locator("#vxSecReset").is_disabled()
    r = page.locator("#vxSecBx .crop.drag").bounding_box()
    x, y = r["x"] + r["width"] / 2, r["y"] + 10  # the middle is the person's own box: grab the rectangle higher up
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y + 6, steps=5)
    page.mouse.up()
    page.wait_for_function("!document.getElementById('vxSecReset').disabled", timeout=10000)
    page.wait_for_timeout(800)
    opts = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")["vertical_opts"]
    one = opts["seg_frames"][0]["halves"]["one"]  # in the panel the frame belongs to the piece under the red line (here: the only one)
    assert one[0] != 0 and one[2] == 1.0 and "halves" not in opts
    # the corner zooms in when pulled inward
    r = page.locator("#vxSecBx .crop.drag").bounding_box()
    cx, cy = r["x"] + r["width"] - 10, r["y"] + r["height"] - 10  # the round handle sits inside the corner
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx - r["width"] * 0.3, cy - r["height"] * 0.3, steps=5)
    page.mouse.up()
    page.wait_for_timeout(1000)
    page.wait_for_function("(() => { const f = Vertical.state().opts.seg_frames; return f && f[0].halves.one[2] > 1; })()", timeout=10000)
    page.click("#vxSecReset")
    page.wait_for_function("document.getElementById('vxSecReset').disabled")
    assert not page.evaluate("Vertical.state().opts.seg_frames") and not page.evaluate("Vertical.state().opts.halves")
    assert not page.errors


def test_both_with_one_person_in_the_shot_says_so_and_with_two_it_splits(page, studio, project, monkeypatch):
    """«Обидва» needs two people in the shot: with a big face and only a tiny one at the edge the plan sees one person, and the panel
    says so (striped on the lane); with two real people the phone gets the split screen."""
    from tests.test_autoframe import face
    one_and_a_speck = [[0.25 * i, [face(0.4, 0.5, 0.18), [0.97, 0.4, 0.02, 0.04, 0.9, 0.1]]] for i in range(100)]
    _open_sec(page, studio, monkeypatch, one_and_a_speck)
    page.wait_for_function("document.querySelector(\"#vxSecTiles button[data-v='both']\").getAttribute('aria-disabled') === 'true'")
    assert page.locator("#vxSecTiles button[data-v='both']").get_attribute("aria-disabled") == "true"  # a speck is not a second person
    page.locator("#vxSecNote").wait_for(state="visible")
    assert "одна людина" in page.locator("#vxSecNote").inner_text()
    assert page.evaluate("Vertical.state().layout") != "split"
    page.wait_for_function("document.querySelectorAll('#vxSecBx .person').length === 1")
    assert page.evaluate("document.querySelectorAll('#vxSecBx .person').length") == 1  # the speck is not shown as a person

    from backend import server
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):
        f.unlink()
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [], "samples": two_shot(0, 25, TALK, QUIET)})
    page.reload()
    page.wait_for_function("document.getElementById('edVideo').readyState >= 1")
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.click("#vxSecOpen")
    page.locator("#vxSecTiles button[data-v='both']").click()
    page.wait_for_function("document.getElementById('vxNote').innerText.includes('навпіл')")
    page.wait_for_function("document.querySelectorAll('#vxSecLane .gap').length === 0 && document.getElementById('vxSecBadge').innerText.includes('двоє')")
    assert page.locator("#vxSecLane .gap").count() == 0 and page.locator("#vxSecNote").is_hidden()
    assert "двоє" in page.locator("#vxSecBadge").inner_text()
    assert not page.errors


def test_seconds_panel_undo_redo_keys_and_buttons(page, studio, project, monkeypatch):
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    assert page.locator("#vxSecUndo").is_disabled()
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 6")
    page.wait_for_timeout(300)
    page.click("#vxSecSplit")
    page.locator("#vxSecTiles button[data-v='right']").click()
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    page.locator("#vxSecTiles button[data-v='both']").click()
    page.wait_for_function("Vertical.state().sec.marks[0][1] === 'both'")
    assert page.locator("#vxSecUndo").is_enabled()
    page.locator("body").click(position={"x": 5, "y": 5})  # focus is not in a text field
    page.keyboard.press("Control+z")
    page.wait_for_function("Vertical.state().sec.marks[0][1] === 'right'")
    page.keyboard.press("Control+Shift+z")
    page.wait_for_function("Vertical.state().sec.marks[0][1] === 'both'")
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")  # the choice is gone, the cut at 6 s is still there
    page.wait_for_function("Vertical.state().sec.marks.length === 0 && Vertical.state().sec.segs.length === 2")
    page.click("#vxSecUndo")  # the cut itself
    page.wait_for_function("Vertical.state().sec.segs.length === 1")
    page.wait_for_function("document.getElementById('vxSecUndo').disabled")  # the button follows on the next frame
    page.keyboard.press("Control+y")
    page.wait_for_function("Vertical.state().sec.segs.length === 2")
    page.click("#vxSecRedo")
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    # in a text field Ctrl+Z belongs to the field
    page.locator("#vxSecFrom").focus()  # (the red line is in the second piece: «Від» is enabled, «До» of the last piece is not)
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert len(page.evaluate("Vertical.state().sec.marks")) == 1
    assert not page.errors


def test_seconds_panel_ruler_and_labels(page, studio, project, monkeypatch):
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    ticks = page.locator("#vxSecRuler i")
    page.wait_for_function("document.querySelectorAll('#vxSecRuler i').length >= 3")
    assert ticks.first.inner_text() == "0:00"
    page.locator("#vxSecTiles button[data-v='left']").click()
    page.wait_for_function("Vertical.state().sec.marks.length === 1")
    page.wait_for_function("(() => { const s = document.querySelector('#vxSecLane .seg'); return s && s.innerText.includes('Лівий') && s.innerText.includes(' с'); })()")  # drawn on the next frame
    page.wait_for_function("document.querySelector('#vxSecLane .ph').dataset.t")  # the time over the red line
    assert not page.errors


def _frames(page):
    return page.evaluate("Vertical.state().opts.seg_frames || []")


def test_frame_moved_by_hand_belongs_to_one_stretch(page, studio, project, monkeypatch):
    """Split a piece, move the yellow frame in the second one: the first piece and the whole-clip frame stay as planned."""
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    page.wait_for_function("document.querySelector('#vxSecBx .crop.drag')")
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 6")
    page.wait_for_timeout(300)
    page.click("#vxSecSplit")
    page.wait_for_function("Vertical.state().sec.segs.length === 2")
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 8")  # the red line is in the second piece
    page.wait_for_timeout(500)
    r = page.locator("#vxSecBx .crop.drag").bounding_box()
    x, y = r["x"] + r["width"] / 2, r["y"] + 10
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y + 6, steps=5)
    page.mouse.up()
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 1", timeout=10000)
    f = _frames(page)[0]
    assert abs(f["t0"] - 6) < 0.15 and f["halves"]["one"][0] != 0
    assert "halves" not in page.evaluate("Vertical.state().opts") or not page.evaluate("Vertical.state().opts.halves")  # not the whole clip
    page.wait_for_function("document.querySelectorAll('#vxSecLane .seg.own').length === 1")
    assert page.locator("#vxSecLane .seg").nth(1).get_attribute("class").count("own") == 1  # the mark is on the second piece
    # the preview: the first piece keeps the planned crop, the second one is moved
    page.wait_for_function("Vertical.state().layout === 'mix'")
    first = page.evaluate("Vertical.plan().parts[0].one || null")
    second = page.evaluate("Vertical.plan().parts[1].one || null")
    assert first == [0, 0, 1] and second and second[0] != 0
    # saved
    page.wait_for_timeout(800)
    saved = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")["vertical_opts"]
    assert saved["seg_frames"][0]["halves"]["one"][0] != 0 and "halves" not in saved
    # splitting the moved piece copies its frame to both pieces
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 14")
    page.wait_for_timeout(400)
    page.click("#vxSecSplit")
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 2")
    one0, one1 = (fr["halves"]["one"] for fr in _frames(page))
    assert one0 == one1
    # undo takes the split back, then the move
    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("Control+z")
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 1")
    page.keyboard.press("Control+z")
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 0")
    page.keyboard.press("Control+Shift+z")
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 1")
    page.keyboard.press("Control+Shift+z")  # the split again: two pieces with a frame
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 2")
    # «Скинути рамки» resets the selected piece only
    page.locator("#vxSecLane .seg.own").first.click()
    page.click("#vxSecReset")
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 1")
    page.wait_for_function("document.querySelectorAll('#vxSecLane .seg.own').length === 1")  # the lane is redrawn a frame later
    assert page.locator("#vxSecLane .seg.own").count() == 1
    assert not page.errors


def test_split_button_is_off_near_the_edges_and_the_steps_line(page, studio, project, monkeypatch):
    _open_sec(page, studio, monkeypatch, two_shot(0, 25, TALK, QUIET))
    assert "1 Постав лінію" in page.locator("#vxSecSteps").inner_text() and "3 Готово" in page.locator("#vxSecSteps").inner_text()
    page.wait_for_function("document.getElementById('vxSecSplit').disabled")  # the red line is at 0:00
    assert "всередину" in page.locator("#vxSecSplit").get_attribute("title")
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 6")
    page.wait_for_function("!document.getElementById('vxSecSplit').disabled")
    assert "двоє" in page.locator("#vxSecBadge").inner_text()
    page.click("#vxSecSplit")
    page.wait_for_function("Vertical.state().sec.segs.length === 2")
    page.wait_for_function("document.getElementById('vxSecSplit').disabled")  # right on the new border
    # dragging the frame names what it changes
    r = page.locator("#vxSecBx .crop.drag").bounding_box()
    x, y = r["x"] + r["width"] / 2, r["y"] + 10
    page.evaluate("document.getElementById('edVideo').currentTime = Editor.state().start + 9")
    page.wait_for_timeout(400)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y + 4, steps=4)
    assert page.locator("#vxSecCap").is_visible() and "тільки для цього відрізка" in page.locator("#vxSecCap").inner_text()
    page.mouse.up()
    page.wait_for_function("(Vertical.state().opts.seg_frames || []).length === 1", timeout=10000)
    page.wait_for_function("document.getElementById('vxSecSteps').textContent.includes('✋')")
    assert not page.errors


def test_sec_editor_done_row_reachable_on_laptop_screen(page, studio, project, monkeypatch):
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, QUIET)})
    keep_first_clip()
    page.set_viewport_size({"width": 1366, "height": 640})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.locator("#vxFrameActs").wait_for(state="visible", timeout=20000)
    page.click("#vxSecOpen")
    # the stage scrolls, and the sticky «Готово» row sits inside the visible stage
    page.locator("#vxSecDone").scroll_into_view_if_needed()
    done = page.locator("#vxSecDone").bounding_box()
    stage = page.locator("#edVx .vx-stage").bounding_box()
    assert done["y"] + done["height"] <= stage["y"] + stage["height"] + 1
    assert done["y"] >= stage["y"]


def test_random_look_button_respects_alphabet_and_choices(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_tab(page, "style")
    page.evaluate("document.querySelector('.vx-rndopts').open = true")  # the options sit under «Налаштувати»
    # Cyrillic + only «Шрифт»: the font must come from the Cyrillic list, the style stays
    page.click("#vxRndScript button[data-v='cyr']")
    for k in ("style", "preset", "color"):
        page.uncheck(f"#vxRndWhat input[data-k='{k}']")
    style_before = page.evaluate("Vertical.state().opts.style")
    cyr = {"montserrat", "rubik", "unbounded", "oswald", "russo", "playfair", "pacifico", "lobster", "comfortaa", "caveat", "nunito", "fira"}
    for _ in range(12):
        page.click("#vxRndGo")
        assert page.evaluate("Vertical.state().opts.font") in cyr
    assert page.evaluate("Vertical.state().opts.style") == style_before
    # Latin + only the plate-less preset: the preset is never a plate one
    page.click("#vxRndScript button[data-v='lat']")
    page.click("#vxRndPlate button[data-v='no']")
    page.check("#vxRndWhat input[data-k='preset']")
    for _ in range(12):
        page.click("#vxRndGo")
        assert page.evaluate("Vertical.state().opts.preset") in (None, "ow", "oy")


def test_title_random_look_has_its_own_button(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_group(page, "hook", "look")
    page.check("#vxHookOn")
    style_before = page.evaluate("Vertical.state().opts.style")
    font_before = page.evaluate("Vertical.state().opts.font")
    page.evaluate("document.querySelector('#vxHRndGo').closest('.vx-rnd').querySelector('.vx-rndopts').open = true")
    page.click("#vxHRndScript button[data-v='cyr']")
    page.click("#vxHRndPlate button[data-v='no']")
    cyr = {"montserrat", "rubik", "unbounded", "oswald", "russo", "playfair", "pacifico", "lobster", "comfortaa", "caveat", "nunito", "fira"}
    for _ in range(10):
        page.click("#vxHRndGo")
        o = page.evaluate("Vertical.state().opts")
        assert o["hook_font"] in cyr
        assert o.get("hook_preset") in (None, "ow", "oy")  # no plate asked: only plate-less looks, never a plate one
        assert o["hook_style"] in ("white", "duo") and (o["hook_style"] == "duo" or o.get("hook_preset"))
    # the title's dice never touch the subtitles
    assert page.evaluate("Vertical.state().opts.style") == style_before
    assert page.evaluate("Vertical.state().opts.font") == font_before


def test_colour_picker_free_colour_and_my_colours(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_group(page, "style", "text")
    page.click("#vxSubColors .vx-cf[data-key='text'] .vx-cfh")
    page.fill("#vxSubColors .vx-cf[data-key='text'] .vx-hex", "#12AB34")
    page.dispatch_event("#vxSubColors .vx-cf[data-key='text'] .vx-hex", "change")
    assert page.evaluate("Vertical.state().opts.text") == "12AB34"  # any colour, not only the old three
    assert page.evaluate("getComputedStyle(document.getElementById('vxCap')).color") == "rgb(18, 171, 52)"  # and the preview really shows it
    page.click("#vxSubColors .vx-cf[data-key='text'] .vx-add")  # «+»: keep it in «Мої кольори»
    assert page.locator("#vxSubColors .vx-cf[data-key='text'] .vx-my .vx-q:not(.vx-add)").count() == 1
    page.click("#vxSubColors .vx-cf[data-key='text'] .vx-my .vx-del")  # the little × removes it again
    assert page.locator("#vxSubColors .vx-cf[data-key='text'] .vx-my .vx-q:not(.vx-add)").count() == 0
    page.click("#vxSubColors .vx-cf[data-key='text'] .vx-add")
    # dragging in the square changes the colour live and saves on release
    box = page.locator("#vxSubColors .vx-cf[data-key='text'] .vx-sv").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.2)
    page.mouse.up()
    assert page.evaluate("Vertical.state().opts.text") not in (None, "12AB34")
    # «Авто» clears it; the title's colours are separate and stay untouched
    page.click("#vxSubColors .vx-cf[data-key='text'] .vx-auto")
    assert page.evaluate("Vertical.state().opts.text") is None
    assert page.evaluate("Vertical.state().opts.hook_fg || null") is None


def test_title_presets_after_ready_made_title(page, studio, project):
    """Every ready-made title and every «Aa» preset of the title draws what it promises (plates under the letters, none for the rest)."""
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_tab(page, "hook")
    page.check("#vxHookOn")
    page.fill("#vxHookText", "ЩО Я ЗАМІЖНЯ ТАКЕ ВЖЕ ДОВГО ТАК")
    page.keyboard.press("Enter")
    vx_group(page, "hook", "look")
    for v in ("yellow", "duo", "bold"):
        page.click(f"#vxHookReady button[data-v='{v}']")
        assert page.evaluate("document.querySelector('#vxHook').innerText.length") > 5
        assert page.evaluate("document.querySelectorAll('#vxHook .vx-hp').length") == 0  # no plate on these
    for pid in ("", "duo", "yel", "pur", "wpu", "wbk", "blk", "ow", "oy"):
        page.click(f"#vxHookPreset button[data-v='{pid}']")
        n = page.evaluate("document.querySelectorAll('#vxHook .vx-hp').length")
        assert (n > 0) == (pid in ("", "yel", "pur", "wpu", "wbk", "blk")), (pid, n)  # ⊘ is the white plate even right after an outline title


def test_reset_style_to_default(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    vx_group(page, "style", "look")
    page.click("#vxStyle button[data-v='kar']")
    vx_group(page, "style", "text")
    page.click("#vxDeco button[data-k='ital']")
    page.click("#vxDeco button[data-k='bold']")
    page.click("#vxCaps button[data-v='low']")
    assert page.evaluate("Vertical.state().opts.ital") is True and page.evaluate("Vertical.state().opts.light") is True
    vx_group(page, "style", "look")
    page.click("#vxSubReset")
    o = page.evaluate("Vertical.state().opts")
    assert o["style"] == "kar"  # the style itself stays
    assert not o.get("ital") and not o.get("light") and not o.get("caps") and o.get("size") == 1


def test_solo_switch_keeps_one_person_on_screen(page, studio, project, monkeypatch):
    from backend import server
    for f in server._vertical_dir(PROJECT_ID).glob("faces4_*.json"):
        f.unlink()
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 320, "h": 180, "cuts": [],
                                                              "samples": two_shot(0, 25, TALK, TALK)})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.wait_for_function("document.getElementById('vxNote').innerText.includes('навпіл')", timeout=20000)
    page.check("#vxSolo")
    page.wait_for_function("!document.getElementById('vxNote').innerText.includes('навпіл')")
    page.click("#vxSoloAll")
    page.click(".ask-dialog button:has-text('Для всіх')")
    page.wait_for_function("localStorage.getItem('studio-vx-solo') === '1'")
    page.wait_for_timeout(600)
    clip = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep")
    assert clip["vertical_opts"]["solo"] is True
    page.keyboard.press("Control+z")  # the switch is a step like any other
    page.wait_for_function("document.getElementById('vxNote').innerText.includes('навпіл') && !document.getElementById('vxSolo').checked")
    page.evaluate("localStorage.removeItem('studio-vx-solo')")
    assert not page.errors
