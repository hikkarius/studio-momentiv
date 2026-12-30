"""tests/e2e/test_news.py — «Що нового» (frontend/js/news.js): the bar after an update, the window and its versions."""
import json

import pytest
from playwright.sync_api import expect

from backend import db
from backend.app_update import ROOT, _parse, read_version

CURRENT = read_version()["version"]
ALL = json.loads((ROOT / "frontend/news/news.json").read_text(encoding="utf-8"))
NOTES = [v for v in ALL if _parse(v["version"]) <= _parse(CURRENT)]  # the next version is written ahead and stays hidden till its release


@pytest.fixture
def fresh(browser, studio):
    """A page that has never seen any news (the common `page` fixture has seen them all)."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    p = ctx.new_page()
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.set_default_timeout(8000)
    yield p
    ctx.close()


def test_the_bar_comes_once_after_an_update_and_opens_the_window(fresh, studio, project):
    fresh.goto(studio["url"])
    expect(fresh.locator("#newsBar")).to_contain_text(f"Студія оновилась до {CURRENT}")
    expect(fresh.locator("#newsDot")).to_be_visible()

    fresh.click("#newsBarOpen")
    expect(fresh.locator("#newsScreen")).to_be_visible()
    expect(fresh.locator("#newsHead")).to_have_text(NOTES[0]["title"])
    expect(fresh.locator("#newsItems .news-more").first).to_be_visible()  # the main change is open at once
    fresh.keyboard.press("Escape")
    expect(fresh.locator("#newsScreen")).to_be_hidden()
    expect(fresh.locator("#newsBar")).to_be_hidden()

    fresh.reload()
    expect(fresh.locator("#btnNews")).to_be_visible()
    fresh.wait_for_load_state("networkidle")
    expect(fresh.locator("#newsBar")).to_be_hidden()
    expect(fresh.locator("#newsDot")).to_be_hidden()

    fresh.evaluate("localStorage.setItem('studio-news-seen', '1.9.0')")  # the next update
    fresh.reload()
    expect(fresh.locator("#newsBar")).to_be_visible()
    fresh.click("#newsBarX")
    assert fresh.evaluate("localStorage.getItem('studio-news-seen')") == CURRENT
    assert not fresh.errors


def test_a_new_person_gets_no_bar(fresh, studio, project):
    db.delete_project(project)
    fresh.goto(studio["url"])
    fresh.wait_for_function("localStorage.getItem('studio-news-seen')")
    expect(fresh.locator("#btnNews")).to_be_visible()
    expect(fresh.locator("#newsBar")).to_be_hidden()


def test_versions_and_details(page, studio, project):
    page.goto(studio["url"])
    page.click("#btnNews")
    tabs = page.locator("#newsVersions button")
    expect(tabs).to_have_count(len(NOTES))
    for i, v in enumerate(NOTES):
        tabs.nth(i).click()
        expect(page.locator("#newsHead")).to_have_text(v["title"])
        expect(page.locator("#newsItems .news-it")).to_have_count(len(v["items"]))
    tabs.nth(1).click()
    btn = page.locator("#newsItems .news-btn").first
    btn.click()
    expect(btn).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#newsItems .news-more").first).to_be_visible()
    btn.click()
    expect(page.locator("#newsItems .news-more").first).to_be_hidden()
    page.keyboard.press("Shift")  # keyboard user: the arrows belong to the tabs
    page.locator("#newsClose").focus()
    tabs.nth(1).focus()
    page.keyboard.press("ArrowDown")
    expect(page.locator("#newsHead")).to_have_text(NOTES[2]["title"])
    page.keyboard.press("Escape")
    expect(page.locator("#btnNews")).to_be_focused()
    assert not page.errors


def test_notes_of_a_version_still_being_made_stay_hidden(page, studio, project):
    future = [{**NOTES[0], "version": "99.0.0", "title": "Майбутнє"}, *NOTES]
    page.route("**/news/news.json", lambda r: r.fulfill(json=future))
    page.goto(studio["url"])
    page.click("#btnNews")
    expect(page.locator("#newsVersions button")).to_have_count(len(NOTES))
    expect(page.locator("#newsHead")).to_have_text(NOTES[0]["title"])


def test_a_guide_shows_its_parts_with_pictures(page, studio, project):
    guide = [{"title": "Перше", "text": "Текст", "img": "recheck-line.webp"}, {"title": "Друге", "text": "Ще текст"}]
    item = {"kind": "new", "title": "Крок", "text": "Що це", "guide": guide}
    page.route("**/news/news.json", lambda r: r.fulfill(json=[{**NOTES[0], "items": [item]}, *NOTES[1:]]))
    page.goto(studio["url"])
    page.click("#btnNews")
    parts = page.locator(".news-guide li")
    expect(parts).to_have_count(2)
    expect(parts.first).to_contain_text("Перше")
    page.wait_for_function("document.querySelector('.news-guide img').naturalWidth > 0")
    assert page.evaluate("document.querySelector('#newsItems').scrollWidth <= document.querySelector('#newsItems').clientWidth")
