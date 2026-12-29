"""
tests/e2e/test_home_settings_details.py — small things a person meets on the home page and in «Налаштування»:
hidden controls stay hidden, Escape closes only the top thing, messages are seen over the settings, an open folder
keeps showing its video while it is processed, menus and long names stay inside the window.
"""
import pytest

from backend import db

from .conftest import PROJECT_ID

LONG = "Дуже довга назва папки для інтерв'ю та подкастів про гроші"


@pytest.fixture(autouse=True)
def clean(project):
    def wipe():
        for i in db.list_queue_items():
            db.delete_queue_item(i["id"])
        for f in db.list_folders():
            db.delete_folder(f["id"])
        for t in db.list_vertical_templates():
            db.delete_vertical_template(t["name"])
    wipe()
    yield
    wipe()


def _open_settings(page, studio, tab):
    page.goto(studio["url"] + "/")
    page.locator(".video-card").first.wait_for()
    page.evaluate(f"Settings.open('{tab}')")


def test_nothing_marked_hidden_is_drawn(page, studio):
    _open_settings(page, studio, "about")
    page.wait_for_function("document.getElementById('setVersion').textContent.includes('.')")
    shown = page.evaluate("[...document.querySelectorAll('[hidden]')].filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.id || e.className)")
    assert shown == []


def test_disabled_button_does_not_look_active(page, studio):
    page.goto(studio["url"] + "/")
    page.click("#fnNew")
    yes = page.locator(".ask-dialog [data-a='yes']")
    assert yes.is_disabled() and float(yes.evaluate("(e) => getComputedStyle(e).opacity")) < 0.7


def test_escape_closes_only_the_top_thing_in_settings(page, studio):
    db.save_vertical_template("Мій", {"style": "gold"})
    for c in db.get_candidate_clips(PROJECT_ID):
        db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="done")
    _open_settings(page, studio, "tpl")
    row = page.locator(".tpl-row")
    row.hover()
    row.locator("[data-act=rename]").click()
    page.keyboard.press("Escape")
    assert page.locator("#tplMgr input").count() == 0 and page.locator("#settingsScreen").is_visible()
    page.evaluate("Settings.setTab('disk')")
    page.click("#btnCleanDone")
    page.keyboard.press("Escape")
    assert page.locator("#rmDialog").is_hidden() and page.locator("#settingsScreen").is_visible()
    page.keyboard.press("Escape")
    assert page.locator("#settingsScreen").is_hidden()


def test_message_is_seen_over_the_settings(page, studio):
    db.save_vertical_template("Мій", {"style": "gold"})
    _open_settings(page, studio, "tpl")
    page.locator(".tpl-row").hover()
    page.locator("[data-act=copy]").click()
    page.wait_for_function("""() => { const t = document.getElementById('toast'), r = t.getBoundingClientRect();
        return t.textContent.includes('Створено') && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === t; }""")


def test_open_folder_keeps_showing_a_video_in_work(page, studio):
    db.create_folder("Стендап", [PROJECT_ID])
    db.create_folder("Порожня", [])
    db.add_queue_item("q_in", project_id=PROJECT_ID, title="Тестовий подкаст")
    db.add_queue_item("q_link", source_url="https://youtu.be/x", title="https://youtu.be/x")
    page.goto(studio["url"] + "/")
    page.locator(".fn-item", has_text="Стендап").click()
    cards = page.locator("#queueList .q-item:visible")
    cards.first.wait_for()
    assert cards.count() == 1 and "Тестовий подкаст" in cards.inner_text()
    assert page.locator("#folderEmpty").is_hidden() and page.locator("#historyQueue").inner_text() == "1 у черзі"
    page.locator(".fn-item", has_text="Порожня").click()
    assert cards.count() == 0 and page.locator("#folderEmpty").is_visible()
    page.locator(".fn-item", has_text="Усі відео").click()
    assert cards.count() == 2


def test_card_menu_stays_inside_the_window(page, studio):
    for n in range(6):
        db.create_folder(f"Папка {n}", [])
    page.set_viewport_size({"width": 1093, "height": 614})
    page.goto(studio["url"] + "/")
    card = page.locator(".video-card").first
    card.wait_for()
    page.evaluate("document.querySelector('.video-card').scrollIntoView({block: 'start'}); scrollBy(0, -420)")
    card.hover()
    card.locator(".vc-dots").click()
    bottom = "document.querySelector('.menu-open .vc-menu').getBoundingClientRect().bottom"
    assert page.evaluate(bottom) <= 614
    card.locator("[data-act=move]").click()
    assert page.evaluate(bottom) <= 614


def test_long_folder_name_on_a_phone(page, studio):
    db.create_folder(LONG, [])
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(studio["url"] + "/")
    item = page.locator(".fn-row .fn-item")
    item.wait_for()
    assert item.get_attribute("title") == LONG  # the whole name on hover
    assert page.evaluate("document.documentElement.scrollWidth") <= 390


def test_failed_download_says_it_is_the_download(page, studio):
    db.add_queue_item("q_fail", source_url="https://youtu.be/x", title="https://youtu.be/x")
    db.update_queue_item("q_fail", status="failed", error="Не вдалося завантажити відео: Private video")
    page.goto(studio["url"] + "/")
    row = page.locator("#queueList .q-item.failed")
    row.wait_for()
    assert "Відео не скачалося" in row.inner_text() and "Не вдалося знайти кліпи" not in row.inner_text()


@pytest.mark.parametrize("window, text", [(True, "вікно можна згорнути"), (False, "можна закрити вкладку")])
def test_running_card_does_not_tell_to_close_the_studio_window(page, studio, window, text):
    page.route("**/api/ui-zoom", lambda r: r.fulfill(json={"available": window, "percent": 100}))
    db.add_queue_item("q_run", source_url="https://youtu.be/x", title="https://youtu.be/x")
    db.update_queue_item("q_run", status="downloading", progress=0.2, message="Завантаження відео 35% · лишилось 3 хв")
    page.goto(studio["url"] + "/")
    page.wait_for_function("(t) => document.querySelector('#queueList .video-card-meta')?.textContent.includes(t)", arg=text)
