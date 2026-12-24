"""«Вибрати кілька» on step 2: mark clips like messages in Telegram, download them file after file or as one archive."""
import io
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

    def fake(project_id, proj, clip, subs, title_only=False):
        idx = clip["clip_index"]
        if idx in gate:
            gate[idx].wait(20)
        if clip["title"] == "ламається":
            raise HTTPException(status_code=500, detail="ffmpeg впав")
        path, name = server._vertical_target(project_id, clip, subs, proj, title_only)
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
    names = []
    page.on("response", lambda r: names.append(r.json()["name"]) if r.url.endswith("/api/downloads/save") else None)
    page.click("#vxPickGo")
    expect(page.locator("#dlToast")).to_contain_text("Скачано 2 кліпи", timeout=15000)
    assert set(made) == wanted and len(names) == 2 and all(n.endswith("9x16.mp4") for n in names), names
    assert page.locator("#vxPickBar").is_hidden() and page.locator(".vx-pickc").count() == 0
    expect(page.locator("#edList .ed-saved")).to_have_count(2)  # «скачано» on the two
    assert card(page, 1).locator(".ed-saved").count() == 1 and card(page, 2).locator(".ed-saved").count() == 0
    with db.get_db() as conn:  # new bounds: the saved file is no longer this clip, the mark goes
        conn.execute("UPDATE candidate_clips SET start_sec = start_sec + 1 WHERE project_id = ? AND clip_index = ?", (PID, index_of(page, 1)))
    page.reload()  # the open video comes back by itself
    page.click("#edMode button[data-m='vx']")
    expect(page.locator("#edList .ed-saved")).to_have_count(1)
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    card(page, 2).click()  # a click opens clips again
    assert page.evaluate("Editor.state().clipIndex") == index_of(page, 2)
    assert not page.errors


def test_zip_from_the_list_and_select_all(picking):
    page, _, _ = picking
    page.click("#vxToList")
    page.locator("#vxLRows .vx-lrow").first.wait_for()
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 4")
    expect(page.locator("#vxPickAll")).to_have_text("Зняти всі")
    page.locator("#vxLRows .vx-lname").nth(0).click()  # a press anywhere on the row marks it, the clip is not opened
    assert page.locator("#vxList").is_visible()
    expect(page.locator("#vxPickN")).to_have_text("Вибрано 3")
    with expect_saved(page) as dl:
        page.click("#vxPickZip")
    assert len(zipfile.ZipFile(io.BytesIO(open(dl.value.path(), "rb").read())).namelist()) == 3
    expect(page.locator("#vxPickBar")).to_be_hidden()
    expect(page.locator("#vxLRows .vx-lok")).to_have_count(3)
    expect(page.locator("#vxLRows .ed-saved")).to_have_count(3)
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
