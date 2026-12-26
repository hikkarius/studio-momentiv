"""«Зараз: …» while the studio works, and one calm bar when it does not answer."""
import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

import vertical_render  # noqa: E402
from backend import activity, server  # noqa: E402
from tests.e2e.test_ui import keep_first_clip, open_editor  # noqa: E402


@pytest.fixture(autouse=True)
def nothing_rendered_yet(project):
    """A 9:16 file left by an earlier test would be handed out at once, with no progress to show."""
    for f in server._vertical_dir(project).glob("*.mp4"):
        f.unlink()


@pytest.fixture
def go_on():
    e = threading.Event()
    yield e
    e.set()  # a failed test must not leave its render running into the next one


def test_line_shows_a_render_and_goes_away(page, studio, project, monkeypatch, go_on):
    real = vertical_render.render_vertical

    def slow(*a, task=None, **kw):
        out = real(*a, **kw)
        f = vertical_render.Path(a[3]).with_name("progress.txt")
        task.watch_ffmpeg(f, 10.0)
        f.write_text("out_time_us=4200000\n")
        go_on.wait(60)
        return out

    monkeypatch.setattr(vertical_render, "render_vertical", slow)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    btn = page.locator("#vxDlSubs")
    btn.click()
    line = page.locator("#editor .now-line")
    expect(line).to_contain_text("Збирання 9:1642%", timeout=45000)
    expect(line).to_have_attribute("title", re.compile("Збираю 9:16 «Перший момент» 42%"))
    assert page.locator("#editor .ed-top").evaluate("e => e.style.getPropertyValue('--now')") == "42%"
    expect(btn).to_contain_text("42%")
    assert "busy" in btn.get_attribute("class")
    go_on.set()
    expect(line).to_be_hidden(timeout=15000)
    expect(btn).to_contain_text("Скачати 9:16 із субтитрами")
    assert page.errors == []


def test_backup_is_seen_on_the_home_page(page, studio, project):
    with activity.running("backup", "Роблю резервну копію бази"):
        page.goto(studio["url"])
        expect(page.locator(".app-header .now-line")).to_contain_text("Резервна копія")
        expect(page.locator(".app-header.now-busy")).to_have_count(0)  # no percent, no line
    expect(page.locator(".app-header .now-line")).to_be_hidden(timeout=10000)


def test_dead_server_shows_one_bar(page, studio, project):
    page.goto(studio["url"])
    page.wait_for_selector("#historyList .hv-card, #historyList > *")
    page.route("**/api/**", lambda r: r.abort())
    page.evaluate("Queue.refresh()")
    bar = page.locator(".offline-bar")
    expect(bar).to_be_visible()
    page.evaluate("showToast('Не вдалося зберегти', 'error')")
    expect(page.locator("#toast.show")).to_have_count(0)
    page.get_by_role("button", name="Спробувати ще раз").click()
    expect(bar).to_be_visible()
    page.unroute("**/api/**")
    with page.expect_navigation():
        page.get_by_role("button", name="Спробувати ще раз").click()
    expect(page.locator(".offline-bar")).to_have_count(0)


def test_uncaught_error_goes_to_the_log(page, studio, project, caplog):
    page.goto(studio["url"])
    with caplog.at_level("WARNING", logger="shorts_core"):
        with page.expect_response("**/api/client-error"):
            page.evaluate("setTimeout(() => { throw new Error('зламалось у тесті'); }, 0)")
        time.sleep(0.2)
    assert "зламалось у тесті" in caplog.text


def test_click_on_the_line_says_what_the_work_is_for(page, studio, project):
    with activity.running("copy", "Роблю легку копію 4K для плавного перегляду", project_id="x"):
        open_editor(page, studio)
        line, pop = page.locator("#editor .now-line"), page.locator(".now-pop")
        line.click()
        expect(pop).to_be_visible()
        expect(pop).to_contain_text("Готові кліпи робляться з оригіналу")
        expect(pop).to_contain_text("Можна працювати далі")
        line.click()
        expect(pop).to_be_hidden()
        line.click()
        page.keyboard.press("Escape")
        expect(pop).to_be_hidden()
        line.click()
        pop.get_by_role("button").click()  # everything the studio does by itself, to read at any time
        expect(page.locator("#aboutWork .now-row")).to_have_count(8)
        page.keyboard.press("Escape")
        expect(page.locator("#settingsScreen")).to_be_hidden()
        assert page.evaluate("document.body.style.overflow") == "hidden"  # the page behind the editor does not scroll
        line.click()
        expect(pop).to_be_visible()
    expect(pop).to_be_hidden(timeout=15000)  # the work is over
    assert page.errors == []


def test_download_menu_shows_the_state_of_every_download(page, studio, project, monkeypatch, go_on):
    """The line of the menu and the big button show the percent, then «скачано»; the folder button counts new files."""
    real = vertical_render.render_vertical

    def slow(*a, task=None, **kw):
        out = real(*a, **kw)
        f = vertical_render.Path(a[3]).with_name("progress.txt")
        task.watch_ffmpeg(f, 10.0)
        f.write_text("out_time_us=5000000\n")
        go_on.wait(60)
        return out

    monkeypatch.setattr(vertical_render, "render_vertical", slow)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    badge = page.locator("#edDownloads .dl-new")
    expect(badge).to_be_hidden()

    # an archive: chosen in the menu, started by the big button only
    btn, more = page.locator("#vxDlSubs"), page.locator("#vxMoreBtn")
    more.click()
    page.click("#vxZip")
    expect(btn).to_have_text("Скачати ZIP · 9:16 · 1 кліп")
    btn.click()
    expect(btn).to_contain_text("ZIP: кліп 1 з 1 · 50%", timeout=45000)
    more.click()
    expect(page.locator("#vxZip .vx-mi-st")).to_have_text("50%")

    # another file can be downloaded meanwhile, and each line tells its own state
    page.click("#vxSrt")
    expect(btn).to_have_text("Скачати субтитри SRT")
    btn.click()
    expect(btn).to_have_text("✓ Скачано")
    expect(badge).to_have_text("1")
    more.click()
    expect(page.locator("#vxSrt .vx-mi-st")).to_have_text("✓ скачано")
    expect(page.locator("#vxZip .vx-mi-st")).to_have_text("50%")
    go_on.set()
    expect(page.locator("#vxZip .vx-mi-st")).to_have_text("✓ скачано", timeout=15000)
    expect(badge).to_have_text("2")

    # remembered after a reload; opening the folder clears it
    page.reload()
    expect(page.locator(".dl-new").first).to_have_text("2")
    page.route("**/api/downloads/reveal", lambda r: r.fulfill(json={"status": "opened"}))
    page.evaluate("Downloads.openFolder()")
    expect(page.locator(".dl-new").first).to_be_hidden()
    assert page.errors == []


def test_failed_download_says_so_in_the_menu(page, studio, project, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("ffmpeg впав")

    monkeypatch.setattr(vertical_render, "render_vertical", broken)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#vxDlSubs")
    expect(page.locator("#edToast")).to_contain_text("ffmpeg впав", timeout=30000)
    page.click("#vxMoreBtn")
    expect(page.locator("#vxDlFull .vx-mi-st")).to_have_text("не вдалося")
    expect(page.locator("#edDownloads .dl-new")).to_be_hidden()
    assert page.errors == []


def test_download_menu_fits_a_low_window(page, studio, project):
    keep_first_clip()
    page.set_viewport_size({"width": 1280, "height": 720})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#vxMoreBtn")
    pop, panel = page.locator("#vxMorePop").bounding_box(), page.locator("#edVx").bounding_box()
    assert pop["y"] >= panel["y"]  # the first lines are not cut off by the panel
    page.click("#vxDlFull")
    page.click("#vxMoreBtn")
    page.click("#vxZipClean")
    expect(page.locator("#vxDlSubs")).to_contain_text("ZIP · 16:9")
    assert page.errors == []
