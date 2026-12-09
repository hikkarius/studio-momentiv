"""
tests/e2e/test_folders_ui.py — folders on the home page: panel, «Перемістити в папку», drag onto the panel,
one card onto another (new folder from two), asking before the unclear, delete keeps the videos.
"""
import pytest

from backend import db

from .test_home import _clear

VIDS = {"fe_a": "Львів подкаст", "fe_b": "Одеса стендап", "fe_c": "Київ інтерв'ю"}


@pytest.fixture
def three(studio):
    _clear(studio)
    for f in db.list_folders():
        db.delete_folder(f["id"])
    for pid, title in VIDS.items():
        db.create_project(pid, title, f"/nonexistent/{pid}.mp4", 60)
        db.save_candidate_clips(pid, [{"start": 1, "end": 20, "score": 50, "title": "x", "reason": "", "caption": "", "hashtags": []}])
        db.update_project_status(pid, "ready")
    yield
    _clear(studio)
    for f in db.list_folders():
        db.delete_folder(f["id"])


def _open(page, studio):
    page.add_init_script("localStorage.removeItem('studio-home-view')")
    page.goto(studio["url"] + "/")
    page.locator(".video-card").first.wait_for()


def _card(page, title):
    return page.locator(".video-card", has_text=title)


def _fill_name(page, name):
    page.locator(".fd-input").fill(name)
    page.locator('.ask-dialog [data-a="yes"]').click()


def test_new_folder_from_the_panel_and_move_by_menu(page, studio, three):
    _open(page, studio)
    assert page.locator(".fn-hint-empty").is_visible()          # no folders yet: the hint
    page.locator("#fnNew").click()
    page.locator(".fd-input").fill("Гео")
    _fill_name(page, "Гео")
    page.locator(".fn-row .fn-item", has_text="Гео").wait_for()
    assert page.locator(".fn-row .fn-item.on", has_text="Гео").count() == 1   # the new folder opens
    assert page.locator(".folder-empty").is_visible()
    page.locator(".fn-item", has_text="Усі відео").click()
    card = _card(page, "Львів")
    card.hover()
    card.locator(".vc-dots").click()
    card.locator('[data-act="move"]').click()
    card.locator('[data-m]', has_text="Гео").click()
    page.locator("#fdToast.show").wait_for()
    assert db.get_project("fe_a")["folder_id"] == db.list_folders()[0]["id"]
    # «Без папки» no longer lists it, the folder does
    page.locator(".fn-item", has_text="Без папки").click()
    assert _card(page, "Львів").count() == 0 and _card(page, "Одеса").count() == 1
    page.locator(".fn-row .fn-item", has_text="Гео").click()
    assert _card(page, "Львів").count() == 1 and _card(page, "Одеса").count() == 0
    # undo
    page.locator(".fn-item", has_text="Усі відео").click()
    _card(page, "Львів").hover()
    assert not page.errors


def test_undo_after_move(page, studio, three):
    fid = db.create_folder("Папка")["id"]
    _open(page, studio)
    page.locator(".fn-item", has_text="Усі відео").click()
    card = _card(page, "Одеса")
    card.hover()
    card.locator(".vc-dots").click()
    card.locator('[data-act="move"]').click()
    card.locator('[data-m]:text-is("Папка")').click()
    page.locator("#fdToast.show button").click()
    page.wait_for_function("() => true")
    page.wait_for_timeout(300)
    assert db.get_project("fe_b")["folder_id"] == ""
    assert fid


def test_drag_card_onto_a_folder_in_the_panel(page, studio, three):
    fid = db.create_folder("Стендап")["id"]
    _open(page, studio)
    page.locator(".fn-item", has_text="Усі відео").click()
    _card(page, "Одеса").locator(".history-item-left").drag_to(page.locator(".fn-row .fn-item", has_text="Стендап"))
    page.locator("#fdToast.show").wait_for()
    assert db.get_project("fe_b")["folder_id"] == fid
    assert not page.errors


def test_drag_one_card_onto_another_makes_a_folder_after_asking(page, studio, three):
    _open(page, studio)
    _card(page, "Львів").locator(".history-item-left").drag_to(_card(page, "Київ").locator(".history-item-left"))
    page.locator(".ask-dialog .fd-two").wait_for()
    assert page.locator(".fd-two > div").count() == 2
    page.locator('.ask-dialog [data-a="no"]').click()           # «Скасувати»: nothing happens
    assert db.list_folders() == [] and db.get_project("fe_a")["folder_id"] == ""
    _card(page, "Львів").locator(".history-item-left").drag_to(_card(page, "Київ").locator(".history-item-left"))
    page.locator(".ask-dialog .fd-input").wait_for()
    _fill_name(page, "Дует")
    page.locator("#fdToast.show").wait_for()
    fid = db.list_folders()[0]["id"]
    assert db.get_project("fe_a")["folder_id"] == db.get_project("fe_c")["folder_id"] == fid
    assert db.get_project("fe_b")["folder_id"] == ""
    assert not page.errors


def test_name_window_refuses_empty_and_taken_names(page, studio, three):
    db.create_folder("Львів")
    _open(page, studio)
    page.locator("#fnNew").click()
    yes = page.locator('.ask-dialog [data-a="yes"]')
    assert yes.is_disabled()                                      # empty
    page.locator(".fd-input").fill("львів")
    assert yes.is_disabled() and "вже є" in page.locator(".fd-err").inner_text()
    page.keyboard.press("Escape")
    assert page.locator(".ask-dialog").count() == 0


def test_moving_between_folders_asks_and_delete_keeps_videos(page, studio, three):
    a = db.create_folder("Кіно", ["fe_a"])["id"]
    b = db.create_folder("Подкасти")["id"]
    _open(page, studio)
    page.locator(".fn-row .fn-item", has_text="Кіно").click()
    card = _card(page, "Львів")
    card.hover()
    card.locator(".vc-dots").click()
    card.locator('[data-act="move"]').click()
    card.locator('[data-m]', has_text="Подкасти").click()
    page.locator(".ask-dialog").wait_for()                        # «Перемістити з «Кіно» в «Подкасти»?»
    assert "Кіно" in page.locator("#askTitle").inner_text()
    page.locator('.ask-dialog [data-a="no"]').click()
    assert db.get_project("fe_a")["folder_id"] == a
    # delete the folder: the video goes back to «Без папки»
    row = page.locator(".fn-row", has_text="Кіно")
    row.hover()
    row.locator(".fn-dots").click()
    row.locator('[data-a="delete"]').click()
    page.locator('.ask-dialog [data-a="yes"]').click()
    page.wait_for_timeout(400)
    assert db.get_project("fe_a") is not None and db.get_project("fe_a")["folder_id"] == ""
    assert b in [f["id"] for f in db.list_folders()] and a not in [f["id"] for f in db.list_folders()]
    assert not page.errors


def test_unfiled_item_hidden_while_empty(page, studio, three):
    """«Без папки» shows only while some video has no folder; it comes back when one appears."""
    db.create_folder("Усі в папці", list(VIDS))
    _open(page, studio)
    assert page.locator(".fn-item", has_text="Без папки").count() == 0
    assert page.locator(".fn-item.on", has_text="Усі відео").count() == 1      # fell back
    db.set_project_folder("fe_a", "")
    _open(page, studio)
    assert page.locator(".fn-item", has_text="Без папки").count() == 1
    assert not page.errors
