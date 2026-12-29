"""«Вибрати кілька»: mark clips like messages in Telegram, download them or change their state together."""
import io
import re
import threading
import zipfile

import pytest

pytest.importorskip("playwright.sync_api")
from fastapi import HTTPException  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from backend import db, server  # noqa: E402

from .conftest import CLIPS, expect_saved  # noqa: E402

PID = "2026-12-24_1039_вибір_кліпів_a1b2"  # real ids have Cyrillic letters: links carry them encoded


@pytest.fixture
def picking(page, studio, project, monkeypatch):
    """Step 2 of a video with four clips «В роботі»; a render is a small fake file. Yields (page, made, gate)."""
    made, gate = [], {}

    def fake(project_id, proj, clip, subs, title_only=False, job=None):
        idx = clip["clip_index"]
        if idx in gate:
            gate[idx].wait(20)
        if clip["title"] == "ламається":
            raise HTTPException(status_code=500, detail="ffmpeg впав")
        path, name = server._vertical_target(project_id, clip, subs, proj, title_only), server._vertical_name(project_id, clip, subs, title_only)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        made.append(idx)
        return str(path), name

    monkeypatch.setattr(server, "_ensure_vertical", fake)
    for f in server._vertical_dir(PID).glob("*.mp4"):  # made by an earlier test
        f.unlink()
    if db.get_project(PID):
        db.delete_project(PID)
    db.create_project(PID, "відео для вибору.mp4", studio["video"], 120.0)
    # own titles: the tests share one download folder, and a second file of one name becomes «… (2).mp4» there
    db.save_candidate_clips(PID, [{"start": s, "end": e, "score": sc, "title": f"Вибір: {t}"} for s, e, sc, t in CLIPS])
    db.update_project_status(PID, "ready")
    for c in db.get_candidate_clips(PID):
        db.update_clip_fields(PID, c["clip_index"], review_status="keep")
    page.goto(studio["url"] + "/")
    page.evaluate("localStorage.setItem('studio-vx-view', 'one')")
    page.locator(".history-item-left", has_text="відео для вибору").click()
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    yield page, made, gate
    for g in gate.values():
        g.set()
    db.delete_project(PID)


def card(page, i):
    return page.locator("#edList .ed-row").nth(i)


def index_of(page, i):
    """clip_index of the i-th card of the strip."""
    title = card(page, i).get_attribute("title")
    return next(c["clip_index"] for c in db.get_candidate_clips(PID) if c["title"] == title)


def saved_names(page):
    """Fills up with the names of the files the studio saves."""
    names = []
    page.on("response", lambda r: names.append(r.json()["name"]) if r.url.endswith("/api/downloads/save") else None)
    return names


def test_mark_and_download_one_after_another(picking):
    page, made, _ = picking
    opened = page.evaluate("Editor.state().clipIndex")
    page.click("#vxPickBtn")
    expect(page.locator("#vxPickN")).to_have_text("Познач кліпи")
    assert page.locator("#vxPickGo").is_disabled() and page.locator("#edShelves").is_hidden()
    card(page, 1).click()
    card(page, 2).click()
    card(page, 3).focus()
    page.keyboard.press("Space")
    card(page, 2).click()  # and off again
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 2")
    expect(page.locator("#vxPickGo")).to_have_text("Скачати 2 файли")
    assert card(page, 1).get_attribute("aria-checked") == "true" and card(page, 2).get_attribute("aria-checked") == "false"
    assert page.evaluate("Editor.state().clipIndex") == opened  # a mark does not open the clip
    wanted = {index_of(page, 1), index_of(page, 3)}
    names = saved_names(page)
    page.click("#vxPickGo")
    expect(page.locator("#dlToast")).to_contain_text("Скачано 2 кліпи", timeout=15000)
    page.wait_for_timeout(300)  # the last answer reaches this list a moment after the page
    assert set(made) == wanted and len(names) == 2 and all(n.endswith("9x16.mp4") for n in names), names
    assert page.locator("#vxPickBar").is_hidden() and page.locator(".vx-pickc").count() == 0
    expect(page.locator("#edList .ed-saved")).to_have_count(2)  # «скачано» on the two
    assert card(page, 1).locator(".ed-saved").count() == 1 and card(page, 2).locator(".ed-saved").count() == 0
    expect(page.locator("#edList .ed-row.saved")).to_have_count(2)  # and a green frame around them
    with db.get_db() as conn:  # new bounds: the saved file is no longer this clip, the mark goes
        conn.execute("UPDATE candidate_clips SET start_sec = start_sec + 1 WHERE project_id = ? AND clip_index = ?", (PID, index_of(page, 1)))
    page.reload()  # the open video comes back by itself
    page.click("#edMode button[data-m='vx']")
    expect(page.locator("#edList .ed-saved")).to_have_count(1)
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    card(page, 2).click()  # a click opens clips again
    assert page.evaluate("Editor.state().clipIndex") == index_of(page, 2)
    assert not page.errors


def test_zip_and_select_all(picking):
    page, _, _ = picking
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 4")
    expect(page.locator("#vxPickAll")).to_have_text("Зняти всі")
    card(page, 0).click()  # a press on the card takes the mark off, the clip is not opened
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 3")
    with expect_saved(page) as dl:
        page.click("#vxPickZip")
    assert len(zipfile.ZipFile(io.BytesIO(open(dl.value.path(), "rb").read())).namelist()) == 3
    expect(page.locator("#vxPickBar")).to_be_hidden()
    expect(page.locator("#edList .ed-saved")).to_have_count(3)
    assert not page.errors


def test_stop_keeps_the_rest_marked(picking):
    page, _, gate = picking
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    order = [index_of(page, i) for i in range(4)]
    second = order[1]
    gate[second] = threading.Event()
    page.click("#vxPickGo")
    expect(page.locator("#vxPickN")).to_have_text("Скачую 2 з 4", timeout=15000)
    expect(page.locator("#edList .vx-pickc.got")).to_have_count(1)
    page.keyboard.press("Escape")  # does not drop a running download
    assert page.locator("#vxPickStop").is_visible()
    page.click("#vxPickStop")
    expect(page.locator("#edToast")).to_have_text("Зупинено. Скачано 1 з 4")
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 3")
    gate[second].set()
    page.keyboard.press("Escape")
    expect(page.locator("#vxPickBar")).to_be_hidden()
    assert not page.errors


def test_a_failed_clip_does_not_stop_the_others(picking):
    page, made, _ = picking
    bad = index_of(page, 0)
    db.update_clip_fields(PID, bad, title="ламається")
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.click("#vxPickGo")
    expect(page.locator("#edToast")).to_contain_text("Не вдалося зробити 1 кліп", timeout=15000)
    expect(page.locator("#edToast")).to_contain_text("ffmpeg впав")
    assert len(set(made)) == 3 and bad not in made
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 1")  # the failed one stays marked for another try
    assert not page.errors


def status(page):
    """{clip_index: (state, reason, reserve)} in the database."""
    return {c["clip_index"]: (c["review_status"], c["drop_reason"], c["reserve"]) for c in db.get_candidate_clips(PID)}


def settle(page, want):
    for _ in range(60):
        if status(page) == want:
            return
        page.wait_for_timeout(50)
    assert status(page) == want


@pytest.fixture
def table(picking):
    """Step 1, the shelf «Вірусні» with four clips; one of them has been in «Не беру» with a reason (its own shelf)."""
    page, _, _ = picking
    for c in db.get_candidate_clips(PID):
        db.update_clip_fields(PID, c["clip_index"], review_status="")
    page.evaluate("localStorage.setItem('studio-mode', 'table')")
    page.reload()
    page.click("#edMode button[data-m='table']")
    expect(page.locator("#edList .ed-row")).to_have_count(4)
    return page


def test_state_of_many_on_step_1_and_undo(table):
    page = table
    ids = [index_of(page, i) for i in range(4)]
    base = {i: ("", "", 0) for i in ids}
    card(page, 0).click(modifiers=["Control"])  # starts picking without the button
    card(page, 2).click(modifiers=["Shift"])
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 3")
    assert page.locator("#vxPickTo button[data-s='']").is_hidden()  # the shelf they stand in
    page.click("#vxPickTo [data-s='keep']")
    settle(page, {**base, **{i: ("keep", "", 0) for i in ids[:3]}})
    expect(page.locator("#edList .ed-row")).to_have_count(1)
    expect(page.locator("#edToast")).to_contain_text("3 кліпи → «В роботі»")
    assert page.evaluate("Editor.state().clipIndex") == ids[3]  # the open clip left the shelf: the next one opens
    page.keyboard.press("Control+KeyZ")
    settle(page, base)
    expect(page.locator("#edList .ed-row")).to_have_count(4)
    page.keyboard.press("Control+KeyY")
    settle(page, {**base, **{i: ("keep", "", 0) for i in ids[:3]}})
    assert not page.errors


def test_one_reason_for_all_and_each_gets_its_own_state_back(table):
    page = table
    ids = [index_of(page, i) for i in range(4)]
    db.update_clip_fields(PID, ids[0], review_status="drop", drop_reason="boring")
    db.update_clip_fields(PID, ids[1], review_status="drop", drop_reason="repeat")
    page.reload()
    page.click("#edShelves [data-f='drop']")
    page.click("#vxPickBtn")
    page.keyboard.press("Control+KeyA")
    page.keyboard.press("y")
    settle(page, {ids[0]: ("keep", "", 0), ids[1]: ("keep", "", 0), ids[2]: ("", "", 0), ids[3]: ("", "", 0)})
    page.click("#edToast .ed-toast-undo")
    old = {ids[0]: ("drop", "boring", 0), ids[1]: ("drop", "repeat", 0), ids[2]: ("", "", 0), ids[3]: ("", "", 0)}
    settle(page, old)
    expect(page.locator("#edToast")).to_contain_text("Скасовано")

    page.keyboard.press("Escape")
    page.click("#edShelves [data-f='new']")
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.keyboard.press("n")
    expect(page.locator("#edWhyNotT")).to_have_text("Чому не береш 2 кліпи?")
    expect(page.locator("#edWhyNot [data-stay]")).to_have_text("Esc залишити кліпи")
    settle(page, old)  # nothing is marked before the answer
    page.keyboard.press("Escape")  # the clips stay, and so do the marks
    expect(page.locator("#edWhyNot")).to_be_hidden()
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 2")
    page.click("#vxPickTo [data-s='drop']")
    page.keyboard.press("3")
    settle(page, {**old, ids[2]: ("drop", "start", 0), ids[3]: ("drop", "start", 0)})
    expect(page.locator("#vxPickBar")).to_be_hidden()  # the shelf is empty now
    assert not page.errors


def test_reserve_comes_back_to_reserve(table):
    page = table
    ids = [index_of(page, i) for i in range(4)]
    for i in ids[:2]:
        db.update_clip_fields(PID, i, reserve=True)
    page.reload()
    page.click("#edShelves [data-f='reserve']")
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.click("#vxPickTo button[data-s='']")  # «Вірусні»: out of «Запас»
    settle(page, {i: ("", "", 0) for i in ids})
    page.click("#edToast .ed-toast-undo")
    settle(page, {i: ("", "", int(i in ids[:2])) for i in ids})
    assert not page.errors


def test_right_click_menu_template_and_state_on_step_2(picking, studio):
    page, _, _ = picking
    name = "Для вибраних"
    page.request.put(studio["url"] + "/api/vertical-templates", data={"name": name, "opts": {"frame": "auto", "style": "karaoke"}})
    page.reload()
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    ids = [index_of(page, i) for i in range(4)]
    page.click("#vxPickBtn")
    card(page, 1).click()
    card(page, 2).click()
    card(page, 0).click(button="right")  # not marked: the menu of this one clip
    expect(page.locator("#edStatusMenu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 2")
    card(page, 1).click(button="right")
    expect(page.locator("#vxPickMenuN")).to_have_text("Вибрано 2 кліпи")
    page.hover("#vxPickTpl")
    page.click(f"#vxPickTpl [data-tpl='{name}']")
    page.locator(".modal-backdrop:visible button", has_text="Застосувати").last.click()
    expect(page.locator("#edToast")).to_contain_text(f"«{name}» на 2 кліпах")
    assert [bool(c["vertical_opts"]) for c in sorted(db.get_candidate_clips(PID), key=lambda c: ids.index(c["clip_index"]))][1:3] == [True, True]
    card(page, 2).click(button="right")
    page.click("#vxPickMenu [data-s='drop']")  # step 2 does not ask why, as for one clip
    settle(page, {ids[0]: ("keep", "", 0), ids[1]: ("drop", "", 0), ids[2]: ("drop", "", 0), ids[3]: ("keep", "", 0)})
    page.keyboard.press("Control+KeyZ")
    settle(page, {i: ("keep", "", 0) for i in ids})
    assert not page.errors


def test_pauses_and_clean_files_on_step_1(table):
    page = table
    ids = [index_of(page, i) for i in range(4)]
    clips = {c["clip_index"]: c for c in db.get_candidate_clips(PID)}
    kept_cut = [[clips[ids[0]]["start_sec"] + 1, clips[ids[0]]["start_sec"] + 2]]
    db.update_clip_fields(PID, ids[0], cuts=kept_cut)  # cut by the author already: stays as it is
    page.reload()
    asked = []

    def pauses(route):
        i = int(route.request.url.split("/clips/")[1].split("/")[0])
        asked.append(i)
        cut = [[clips[i]["start_sec"] + 3, clips[i]["start_sec"] + 4]]
        db.update_clip_fields(PID, i, cuts=cut)
        route.fulfill(json={"cuts": cut, "count": 1, "removed_sec": 1.0, "clip": {"cuts": cut}})

    page.route("**/clips/*/pauses", pauses)
    page.click("#vxPickBtn")
    card(page, 0).click()
    card(page, 1).click()
    page.click("#vxPickMore")
    assert page.locator("#vxPickTpl").is_hidden() and page.locator("#vxPickMZip").is_hidden()
    page.click("#vxPickPauses")
    expect(page.locator("#edToast")).to_contain_text("Паузи прибрано: 1 кліп · −1,0 с")
    assert asked == [ids[1]]
    page.click("#edToast .ed-toast-undo")
    expect(page.locator("#edToast")).to_contain_text("Паузи повернуто")
    cuts = {c["clip_index"]: c["cuts"] for c in db.get_candidate_clips(PID)}
    assert cuts[ids[1]] == [] and cuts[ids[0]] == kept_cut

    names = saved_names(page)
    page.click("#vxPickGo")
    expect(page.locator("#dlToast")).to_contain_text("Скачано 2 кліпи", timeout=30000)
    page.wait_for_timeout(300)
    assert len(names) == 2 and not any("9x16" in n for n in names), names
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    with expect_saved(page) as dl:
        page.click("#vxPickZip")
    inside = zipfile.ZipFile(dl.value.path()).namelist()
    assert len([n for n in inside if n.endswith(".mp4")]) == 4 and "posts.txt" in inside
    assert not page.errors


def test_undo_while_the_states_are_still_being_saved(picking):
    page, _, _ = picking
    ids = [index_of(page, i) for i in range(4)]
    sent = []

    def slow(route):
        sent.append(1)
        if len(sent) == 1:
            page.wait_for_timeout(600)
        route.continue_()

    page.route("**/clip-states", slow)
    page.click("#vxPickBtn")
    card(page, 0).click()
    card(page, 1).click()
    page.click("#vxPickTo button[data-s='done']")
    page.keyboard.press("Control+KeyZ")  # before the server answered
    expect(page.locator("#edToast")).to_contain_text("Скасовано")
    settle(page, {i: ("keep", "", 0) for i in ids})
    assert len(sent) == 2 and not page.errors


def test_cards_with_a_translation_are_no_taller_than_the_others(picking):
    page, _, _ = picking
    low = card(page, 0).bounding_box()["height"]
    ids = [index_of(page, i) for i in range(4)]
    db.mark_downloaded(PID, ids[:2], "9x16")
    assert 78 <= low <= 92
    page.route("**/translation", lambda r: r.fulfill(json={"foreign": True, "titles": {str(i): "Довгий переклад заголовка на кілька рядків картки" for i in ids}, "clips": {}}))
    page.reload()
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    expect(page.locator("#edList .ed-row.saved")).to_have_count(2)
    expect(page.locator("#edList .ed-saved")).to_have_count(2)
    expect(page.locator("#edList .ed-rtu")).to_have_count(4)
    for i in range(4):
        assert card(page, i).bounding_box()["height"] <= low + 3
    assert "Довгий переклад заголовка на кілька рядків картки" in card(page, 0).get_attribute("title")  # in full on hover
    mark, star = card(page, 1).locator(".ed-saved").bounding_box(), card(page, 1).locator(".ed-rm .s").bounding_box()
    assert abs(mark["y"] - star["y"]) < 4 and mark["x"] + mark["width"] <= star["x"]
    page.click("#edMode button[data-m='table']")
    page.click(".ed-strip-head .ed-shelf[data-f='keep']")
    expect(page.locator("#edList .ed-saved")).to_have_count(2)  # step 1 says the same
    expect(page.locator("#edList .ed-row.saved")).to_have_count(2)
    assert not page.errors


def test_both_steps_show_the_same_marks_of_downloaded_clips(picking):
    page, _, _ = picking
    titles = [card(page, i).get_attribute("title") for i in range(4)]  # the steps sort the cards differently
    one, two = titles[0], titles[1]
    of = lambda t: page.locator(f'#edList .ed-row[title="{t}"]')  # noqa: E731
    marks = lambda: {t: (of(t).locator(".ed-saved").all_text_contents(), "saved" in of(t).get_attribute("class").split()) for t in titles}  # noqa: E731
    # the green frame: the 9:16 is made
    wanted = {one: (["⬇ 16:9"], False), two: (["⬇ скачано"], True), titles[2]: ([], False), titles[3]: ([], False)}
    db.mark_downloaded(PID, [index_of(page, 1)], "9x16")
    page.reload()
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#edMode button[data-m='table']")
    page.click(".ed-strip-head .ed-shelf[data-f='keep']")
    of(one).click()
    with expect_saved(page):
        page.click("#edMp4")
    expect(page.locator("#edList .ed-saved")).to_have_count(2)
    assert marks() == wanted
    page.click("#edMode button[data-m='vx']")
    assert marks() == wanted
    page.click("#edMode button[data-m='table']")
    of(two).click()
    with expect_saved(page):
        page.click("#edMp4")
    expect(of(two).locator(".ed-saved")).to_have_attribute("title", re.compile("9:16 скачано .*\n.*16:9 скачано"))
    assert marks() == wanted
    # new bounds on step 1: the files are no longer this clip, the mark goes at once
    page.wait_for_function("document.querySelector('#edVideo').readyState >= 1")
    page.evaluate("document.activeElement.blur(); document.querySelector('#edVideo').currentTime = Editor.state().start + 2")
    page.wait_for_timeout(300)
    page.keyboard.press("[")
    expect(of(two).locator(".ed-saved")).to_have_count(0)
    assert "saved" not in of(two).get_attribute("class").split()
    assert not page.errors


def test_marked_clips_are_made_in_advance_only_by_the_button(picking):
    page, made, gate = picking
    page.wait_for_timeout(1500)
    assert not made  # nothing starts by itself
    expect(page.locator("#vxPrep")).to_be_hidden()
    gate[2] = threading.Event()
    page.click("#vxPickBtn")
    card(page, 0).click()
    card(page, 1).click()
    page.click("#vxPickPrep")
    expect(page.locator("#vxPickBar")).to_be_hidden()  # the work goes on
    expect(page.locator("#vxPrep > span")).to_contain_text("з 2")
    page.wait_for_timeout(500)
    gate[2].set()
    expect(page.locator("#edToast")).to_contain_text("Підготовлено 2 кліпи", timeout=15000)
    expect(page.locator("#vxPrep")).to_be_hidden()
    expect(page.locator("#edList .ed-rdy")).to_have_count(2)
    assert len(made) == 2
    page.click("#edMode button[data-m='table']")
    page.click(".ed-strip-head .ed-shelf[data-f='keep']")
    expect(page.locator("#edList .ed-rdy")).to_have_count(2)  # step 1 says the same
    assert not page.errors


def test_making_in_advance_is_stopped_with_the_cross_and_is_not_offered_on_step_one(picking):
    page, made, gate = picking
    for i in (1, 2, 3, 4):
        gate[i] = threading.Event()
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.click("#vxPickPrep")
    expect(page.locator("#vxPrep > span")).to_contain_text("Готую 1 з 4")
    expect(page.locator("#edList .ed-rdy.wait")).to_have_count(3)
    page.click("#vxPrepStop")
    expect(page.locator("#vxPrep")).to_be_hidden()
    expect(page.locator("#edList .ed-rdy")).to_have_count(0)
    for g in gate.values():
        g.set()
    page.click("#edMode button[data-m='table']")
    page.wait_for_timeout(300)
    assert len(made) <= 1
    page.click(".ed-strip-head .ed-shelf[data-f='keep']")
    page.click("#vxPickBtn")
    expect(page.locator("#vxPickGo")).to_be_visible()
    expect(page.locator("#vxPickPrep")).to_be_hidden()
    assert not page.errors


@pytest.mark.parametrize("width", [1250, 1366, 1920])
def test_the_buttons_of_the_marked_clips_stand_on_the_right_and_the_states_on_the_left(picking, width):
    page, _made, _gate = picking
    page.set_viewport_size({"width": width, "height": 900})
    at = page.locator("#vxPickBtn").bounding_box()
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    right = lambda q: (lambda b: b["x"] + b["width"])(page.locator(q).bounding_box())  # noqa: E731
    head = right(".ed-strip-head")
    assert abs(at["x"] + at["width"] - head) < 2  # «Вибрати кілька» in the corner, its buttons open in the same place
    assert abs(right("#vxPickPrep") - head) < 2
    left = [page.locator(f"#{i}").bounding_box()["x"] for i in ("vxPickMore", "vxPickX", "vxPickN", "vxPickAll", "vxPickGo", "vxPickZip", "vxPickPrep")]
    assert left == sorted(left)
    assert abs(page.locator("#vxPickTo").bounding_box()["x"] - page.locator(".ed-strip-head").bounding_box()["x"]) < 2  # the states start on the left


def test_a_downloaded_clip_made_once_more_keeps_one_line_on_its_card(picking):
    page, _made, gate = picking
    gate.update({i: threading.Event() for i in (1, 2, 3, 4)})
    db.mark_downloaded(PID, [1, 2, 3, 4], "9x16")
    page.reload()
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    expect(page.locator("#edList .ed-saved")).to_have_count(4)
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.click("#vxPickPrep")
    expect(page.locator("#edList .ed-rdy")).to_have_count(4)
    lines = page.eval_on_selector_all("#edList .ed-rm", "els => els.map((e) => e.offsetHeight)")
    page.click("#vxPrepStop")
    expect(page.locator("#edList .ed-rdy")).to_have_count(0)
    expect(page.locator("#edList .ed-saved").first).to_be_visible()
    assert set(lines) == set(page.eval_on_selector_all("#edList .ed-rm", "els => els.map((e) => e.offsetHeight)"))
