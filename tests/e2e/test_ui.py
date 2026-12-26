"""
tests/e2e/test_ui.py — clicks through the real UI in Chromium: theme switch on the home page,
opening a project, reviewing clips («Беру» / «Не беру», keys), player clicks, jumping by words,
scrubbing and changing clip bounds on the track under the video, editing the post, and downloading one clip or the ZIP of kept clips.
"""
import io
import zipfile

import pytest
from playwright.sync_api import expect as pw_expect

import title_ideas
from backend import db

from .conftest import PROJECT_ID, expect_saved


def pop_click(page, selector):
    """Темп / Мат settings live in pop-ups under the track: opens the right one (if closed), then clicks inside it."""
    chip = "#edChipTempo" if selector.startswith("#edPauseBar") else "#edChipMute"
    if not page.locator(selector).first.is_visible():
        page.click(chip)
    page.click(selector)


def clip(idx):
    return next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == idx)


def wait_for(page, fn, timeout=6000):
    """Polls a Python condition (e.g. DB state written by the page) while letting the page run."""
    step = 100
    for _ in range(timeout // step):
        if fn():
            return True
        page.wait_for_timeout(step)
    return fn()


def keep_first_clip():
    """Takes the earliest clip «В роботі», so step 2 shows the phone (with none it explains what to do)."""
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], review_status="keep")


def open_editor(page, studio):
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="Тестовий подкаст").click()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.wait_for_function("document.getElementById('edVideo').readyState >= 1")


# ─── Home page ───────────────────────────────────────────────────────────────

def pick_editor_theme(page, mode):
    """In the editor the theme lives in a drop-down: open it, pick one, it closes again."""
    page.click("#editor .theme-menu-btn")
    page.click(f"#editor .theme-switch button[data-theme='{mode}']")
    assert page.locator("#editor .theme-menu-pop").is_hidden()


def pick_theme(page, mode):
    """The theme is picked right in «Меню», which stays open to show the result."""
    if page.locator("#homeMenuPop").is_hidden():
        page.click("#homeMenuBtn")
    page.click(f"#homeMenuPop .theme-switch button[data-theme='{mode}']")
    assert page.locator("#homeMenuPop").is_visible()


def test_home_theme_switch_persists(page, studio, project):
    page.goto(studio["url"] + "/")
    assert page.locator("#homeMenuPop").is_hidden()
    pick_theme(page, "light")
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")

    pick_theme(page, "dark")
    dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert light_bg != dark_bg

    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    assert page.locator("#homeMenuPop button[data-theme='dark']").get_attribute("aria-pressed") == "true"
    pick_theme(page, "system")
    assert page.evaluate("document.documentElement.hasAttribute('data-theme')") is False
    assert not page.errors


def test_header_menu(page, studio, project):
    """«Меню» holds the downloads folder, settings and theme; the count of new files shows on the closed button too."""
    page.add_init_script("localStorage.setItem('studio-dl-new', '2')")
    page.route("**/api/downloads/reveal", lambda r: r.fulfill(json={"ok": True}))
    page.goto(studio["url"] + "/")
    btn, pop = page.locator("#homeMenuBtn"), page.locator("#homeMenuPop")
    assert btn.locator(".dl-new").inner_text() == "2"

    btn.click()
    assert pop.is_visible() and btn.get_attribute("aria-expanded") == "true"
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.id") == "btnOpenDownloads"
    page.keyboard.press("Escape")
    assert pop.is_hidden() and page.evaluate("document.activeElement.id") == "homeMenuBtn"

    btn.click()
    page.click(".home-add-title")
    assert pop.is_hidden()

    btn.click()
    page.click("#btnOpenSettings")
    page.locator("#settingsScreen").wait_for(state="visible")
    assert pop.is_hidden()
    page.keyboard.press("Escape")
    page.wait_for_function("document.activeElement.id === 'homeMenuBtn'")

    btn.click()
    page.click("#btnOpenDownloads")
    page.locator("#homeMenuBtn .dl-new").wait_for(state="hidden")
    assert not page.errors


def head(page):
    """«№N · title» of the open clip, as the stage heading shows it."""
    return f'{page.locator("#edNo").text_content()} · {page.locator("#edClipTitle").text_content()}'


def test_open_project_shows_editor_sorted_by_score(page, studio, project):
    open_editor(page, studio)
    rows = page.locator("#edList .ed-row")
    assert rows.count() == 4
    assert "Найкращий момент" in rows.nth(0).inner_text()
    # numbers follow the place in the video: the best clip (30–50 s) is the 2nd one in time
    assert head(page).startswith("№2 · Найкращий момент")
    assert page.locator("#edList .ed-num").all_inner_texts() == ["№2", "№4", "№1", "№3"]
    assert page.locator("#edTrack").is_visible()  # the clip track sits right under the video
    screen = page.locator("#edScreen").bounding_box()
    track = page.locator("#edTrack").bounding_box()
    assert 0 <= track["y"] - (screen["y"] + screen["height"]) < 110  # only the «Початок · с · Кінець» line, the clip map and the time ruler between
    # trimmed screen: no score line next to the title, no ±0,5 / ↑↓ buttons, no bottom bar with the ZIP
    assert page.locator("#edClipMeta, [data-nudge], #edPrev, #edNext, .ed-bar, #edZip, #hwBadge").count() == 0
    # step rail with both steps, download always on top of the side panel, «Чому» under the title
    assert page.locator("#edMode button[data-m='table'][aria-selected='true']").is_visible()
    assert "розібрано 0 з 4" in page.locator("#edStep1").inner_text()
    assert page.locator("#edMp4").is_visible()
    assert "Сильний хук" in page.locator("#edWhy").inner_text()
    # five status shelves are tabs of the «Кліпи» strip; it opens on «Вірусні»
    assert page.locator("#edCnt_new").inner_text() == "4"
    assert page.locator("#edShelves [data-f='new'][aria-pressed='true']").is_visible()
    assert page.locator("#edFilters").count() == 0
    assert not page.errors


def test_editor_theme_menu(page, studio, project):
    open_editor(page, studio)
    pick_editor_theme(page, "dark")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.click("#editor .theme-menu-btn")
    page.mouse.click(5, 300)  # a click elsewhere closes it
    assert page.locator("#editor .theme-menu-pop").is_hidden()
    assert not page.errors


# ─── Reviewing ───────────────────────────────────────────────────────────────

def test_status_menu_shelves_and_keys(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edStatusT").inner_text().startswith("Нове")
    page.click("#edStatusT")  # the menu lists all four statuses
    assert page.locator("#edStatusMenu").is_visible()
    assert page.locator("#edStatusMenu button[data-s]").count() == 4
    assert page.locator("#edPromote").is_hidden()  # «⬆ Перенести у «Вірусні»» only for clips from «Запас»
    page.click("#edStatusMenu button[data-s='keep']")  # best clip (#2) → В роботі
    assert wait_for(page, lambda: clip(2)["review_status"] == "keep")
    assert page.locator("#edStatusMenu").is_hidden()
    # it left the «Вірусні» shelf, so the next new clip opens by itself; the counters moved
    assert head(page).startswith("№4")
    assert page.locator("#edStatusT").inner_text().startswith("Нове")
    assert page.locator("#edList .ed-row").count() == 3
    assert page.locator("#edCnt_new").inner_text() == "3" and page.locator("#edCnt_keep").inner_text() == "1"
    assert "№2" in page.locator("#edToast").inner_text()

    page.keyboard.press("n")  # second best (#4) → Не беру
    page.keyboard.press("n")  # «Чому не береш?» → no reason
    assert wait_for(page, lambda: clip(4)["review_status"] == "drop")
    assert page.locator("#edToast .ed-toast-undo").is_visible()
    page.click("#edToast .ed-toast-undo")  # ↶ Повернути
    assert wait_for(page, lambda: clip(4)["review_status"] == "")
    page.wait_for_function("Editor.state().num === 4")  # undo brings the clip back on screen
    page.keyboard.press("u")  # U → Виконано
    assert wait_for(page, lambda: clip(4)["review_status"] == "done")

    page.click("#edShelves [data-f='keep']")
    assert page.locator("#edList .ed-row").count() == 1
    assert head(page).startswith("№2")
    page.click("#edShelves [data-f='done']")
    page.locator("#edList .ed-row").click()
    assert page.locator("#edShelves [data-f='done'][aria-pressed='true']").is_visible()
    page.keyboard.press("0")  # 0 → back to Нове
    assert wait_for(page, lambda: clip(4)["review_status"] == "")
    assert not page.errors


def test_pauses_button_and_track(page, studio, project):
    open_editor(page, studio)  # best clip №2: 30-50 s, words every 0.5 s, so there are no long pauses
    assert page.locator("#edTrack .phr").count() > 0  # phrase cards
    assert page.locator("#edTrack canvas.wave").count() == 1
    page.click("#edPauses")
    page.wait_for_function("document.getElementById('edToast').textContent.includes('Пауз')")
    # no long pauses: nothing is cut and the button says so (the 3-way tempo switch is only offered when there is something to cut)
    page.wait_for_function("document.getElementById('edPauses').textContent.includes('Пауз немає')")
    assert clip(2)["cuts"] == [] and page.locator("#edPauseBar button[data-m]").count() == 0
    # a saved cut shows as a band; clicking it restores the pause
    db.update_clip_fields(PROJECT_ID, 2, cuts=[[35.0, 36.0]])
    open_editor(page, studio)
    page.locator("#edTrack .cut").first.wait_for(state="visible")
    assert page.locator("#edChipTempo").is_visible() and page.locator("#edMp4Raw").is_visible()
    page.click("#edPauses")  # already cut: this half of the button opens the menu too and cuts nothing
    assert page.locator("#edPopTempo").is_visible() and clip(2)["cuts"] == [[35.0, 36.0]]
    page.click("#edPauses")
    assert page.locator("#edPopTempo").is_hidden()
    page.locator("#edTrack .cut").first.click()
    assert wait_for(page, lambda: clip(2)["cuts"] == [])
    assert page.locator("#edTrack .cut.ghost").count() == 1
    assert not page.errors


def test_manual_pause_editing(page, studio, project):
    """Own cut by dragging on the track, drag a cut's edge, the master switch, a filler mark."""
    db.update_clip_fields(PROJECT_ID, 2, cuts=[], cuts_off=False)
    open_editor(page, studio)
    pop_click(page, "#edPauseBar button[data-a='own']")
    track = page.locator("#edTrack").bounding_box()
    y = track["y"] + 105  # on the wave strip
    x0 = track["x"] + track["width"] * 0.30
    page.mouse.move(x0, y)
    page.mouse.down()
    page.mouse.move(x0 + 80, y, steps=6)
    page.mouse.up()
    assert wait_for(page, lambda: len(clip(2)["removed"]) == 1)  # a deleted piece, not a pause: no tempo brings it back
    a, b = clip(2)["removed"][0]
    assert b - a >= 0.15 and clip(2)["cuts"] == []
    page.click("#edOptsLive button[data-a='own']")  # «✓ Готово»
    db.update_clip_fields(PROJECT_ID, 2, cuts=[[35.0, 36.0]], removed=[])
    open_editor(page, studio)
    b = 36.0
    # drag the end edge to the right: the cut grows
    handle = page.locator("#edTrack .ch[data-s='1']").bounding_box()
    page.mouse.move(handle["x"] + 4, handle["y"] + 15)
    page.mouse.down()
    page.mouse.move(handle["x"] + 44, handle["y"] + 15, steps=6)
    page.mouse.up()
    assert wait_for(page, lambda: clip(2)["cuts"][0][1] > b + 0.05)
    # the master switch keeps the cuts but cuts nothing
    pop_click(page, "#edPauseBar button[data-a='toggle']")
    assert wait_for(page, lambda: clip(2)["cuts_off"] == 1)
    assert len(clip(2)["cuts"]) == 1 and page.locator("#edTrack .cut.off").count() == 1
    pop_click(page, "#edPauseBar button[data-a='toggle']")
    assert wait_for(page, lambda: clip(2)["cuts_off"] == 0)
    assert not page.errors


def test_muted_words_marks_and_switch(page, studio, project):
    """Muted words show on the track; a click on the mark gives the sound back; own words by clicking; the master switch; the risk card."""
    db.update_clip_fields(PROJECT_ID, 2, mutes=[[44.0, 44.5, "swear"], [46.0, 46.5, "risky"]], mutes_off=False,
                          ban_risk={"score": 72, "level": "high", "label": "Високий", "summary": "Є небезпечні теми.",
                                    "reasons": [{"topic": "Наркотики", "quote": "слово", "why": "обмежують", "fix": "заглушити"}],
                                    "advice": "Заглуши слово.", "found": {"swear": 1, "risky": 1}})
    open_editor(page, studio)
    page.locator("#edTrack .mu").first.wait_for(state="visible")
    assert page.locator("#edTrack .mu").count() == 2 and page.locator("#edTrack .mu.risky").count() == 1
    assert page.locator("#edMp4Raw").is_visible() and "заглушено" in page.locator("#edMp4Lab").inner_text()
    page.locator("#edTrack .mu").first.click()
    assert wait_for(page, lambda: len(clip(2)["mutes"]) == 1)
    # «＋ Слова вручну»: a click on a word of the track mutes it
    pop_click(page, "#edMuteBar button[data-a='mown']")
    pos = page.evaluate("""() => { const t = document.getElementById('edTrack').getBoundingClientRect();
      for (const e of document.querySelectorAll('#edTrack .phr .w')) {
        const r = e.getBoundingClientRect(), n = parseInt(e.textContent.replace(/\\D/g, ''), 10);
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        if (n >= 72 && n <= 84 && r.left > t.left + 40 && r.right < t.right - 40 && document.elementFromPoint(x, y) === e) return [x, y];
      }
      return null; }""")
    assert pos
    page.mouse.click(pos[0], pos[1])
    assert wait_for(page, lambda: len(clip(2)["mutes"]) == 2 and clip(2)["mutes"][0][2] == "own")
    page.click("#edOptsLive button[data-a='mown']")  # «✓ Готово»
    pop_click(page, "#edMuteBar button[data-a='mtoggle']")
    assert wait_for(page, lambda: clip(2)["mutes_off"] == 1)
    assert page.locator("#edTrack .mu.off").count() == 2 and len(clip(2)["mutes"]) == 2
    pop_click(page, "#edMuteBar button[data-a='mtoggle']")
    assert wait_for(page, lambda: clip(2)["mutes_off"] == 0)
    pop_click(page, "#edMuteBar button[data-a='mall']")
    assert wait_for(page, lambda: clip(2)["mutes"] == [])
    assert not page.errors


def test_ban_risk_card_in_the_check_tab(page, studio, project):
    db.update_clip_fields(PROJECT_ID, 2, ban_risk={"score": 72, "level": "high", "label": "Високий", "summary": "Є небезпечні теми.",
                                                   "reasons": [{"topic": "Наркотики", "quote": "слово", "why": "обмежують", "fix": "заглушити"}],
                                                   "advice": "Заглуши слово.", "found": {"swear": 1, "risky": 1}})
    open_editor(page, studio)
    text = " ".join(page.locator("#vxRisk").text_content().split())
    assert "Ризик бану високий" in text and "72" in text and "Наркотики" in text and "Заглуши слово." in text
    assert page.locator("#vxRisk .vx-dial.high").count() == 1
    assert not page.errors


def test_sort_best_or_in_order(page, studio, project):
    open_editor(page, studio)
    first = lambda: page.locator("#edList .ed-row").first.inner_text()
    assert "Найкращий момент" in first()
    page.click("#edSort button[data-s='time']")
    assert "Перший момент" in first()
    page.reload()  # F5 opens the same video again
    page.locator("#editor").wait_for(state="visible")
    assert "Перший момент" in first()  # remembered
    page.click("#edSort button[data-s='score']")
    assert not page.errors


def test_arrows_navigate(page, studio, project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="№1").click()  # №1 = first clip in time
    page.wait_for_function("Editor.state().clipIndex === 1")
    page.keyboard.press("ArrowDown")
    page.wait_for_function("Editor.state().clipIndex !== 1")
    page.keyboard.press("ArrowUp")
    page.wait_for_function("Editor.state().clipIndex === 1")


@pytest.mark.parametrize("step", ["table", "vx"])
def test_a_click_on_a_card_opens_it_even_with_an_unsteady_hand(page, studio, project, step):
    """The mouse that moves a little between press and release is a click, and so is a press during which the cards are redrawn."""
    for i in (1, 2, 3):
        db.update_clip_fields(PROJECT_ID, i, review_status="keep")
    open_editor(page, studio)
    page.click("#edShelves [data-f='keep']")
    if step == "vx":
        page.click("#edMode button[data-m='vx']")
        page.wait_for_function("Vertical.state().layout", timeout=20000)
    rows = page.locator("#edList .ed-row")
    assert rows.count() == 3
    for n, (fx, fy, redraw) in enumerate(((0.1, 0.2, False), (0.5, 0.5, False), (0.9, 0.9, True), (0.3, 0.9, True), (0.8, 0.2, False), (0.5, 0.1, True))):
        row = rows.nth(n % 3)
        want, box = row.locator(".ed-num").inner_text(), row.bounding_box()
        x, y = box["x"] + box["width"] * fx, box["y"] + box["height"] * fy
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + (9 if fx < 0.5 else -9), y, steps=3)
        if redraw:
            page.evaluate("(u) => document.dispatchEvent(new CustomEvent('studio:downloaded', { detail: u }))", f"/api/projects/{PROJECT_ID}/clips/1/vertical")
        page.mouse.up()
        page.wait_for_function("(num) => `№${Editor.state().num}` === num", arg=want, timeout=4000)
    assert not page.errors


def test_the_undo_note_never_takes_the_click_from_a_card(page, studio, project):
    open_editor(page, studio)
    page.keyboard.press("u")  # «Виконано · Повернути»
    undo = page.locator("#edToast .ed-toast-undo")
    undo.wait_for(state="visible")
    takes = "(() => { const t = document.getElementById('edToast'), b = t.getBoundingClientRect(); return t.contains(document.elementFromPoint(b.left + 6, b.top + 6)); })()"
    assert not page.evaluate(takes)
    undo.click()  # the button itself works; a plain note comes in its place
    page.wait_for_timeout(300)
    assert not page.evaluate(takes)
    page.wait_for_function("!document.getElementById('edToast').classList.contains('on')")
    assert not page.evaluate(takes)
    assert not page.errors


# ─── Player ──────────────────────────────────────────────────────────────────

def test_click_on_video_plays_and_pauses(page, studio, project):
    open_editor(page, studio)
    assert page.evaluate("Editor.state().paused") is True
    page.click("#edScreen")
    page.wait_for_function("!Editor.state().paused")
    page.wait_for_function("document.getElementById('edPlay').getAttribute('aria-label') === 'Пауза'")
    page.wait_for_timeout(400)
    page.click("#edScreen")
    page.wait_for_function("Editor.state().paused")
    t = page.evaluate("Editor.state().time")
    assert 30.0 <= t <= 50.0  # stayed inside the clip


def test_click_on_word_opens_menu_and_listens_from_there(page, studio, project):
    open_editor(page, studio)
    page.locator("#edWords .ed-w", has_text="слово90").first.click()  # 90 * 0.5 s = 45 s
    page.locator("#edPop [data-p=play]").click()
    page.wait_for_function("Math.abs(Editor.state().time - 45) < 1.0")
    page.click("#edScreen")  # pause
    page.wait_for_function("Editor.state().paused")
    page.locator("#edWords .ed-w", has_text="слово80").first.dblclick()  # 40 s: double click listens at once
    page.wait_for_function("Math.abs(Editor.state().time - 40) < 1.0 && !Editor.state().paused")
    assert page.locator("#edPop").count() == 0
    # the clip bounds are NOT changed by listening
    assert clip(2)["start_sec"] == 30.0 and clip(2)["end_sec"] == 50.0

    # a grey word after the clip: the menu offers only start/end, no listening
    page.click("#edScreen")  # pause
    page.wait_for_function("Editor.state().paused")
    page.locator("#edWords .ed-w.out", has_text="слово110").first.click()  # 55 s, outside 30–50
    assert page.locator("#edPop [data-p=play]").count() == 0
    assert page.locator("#edPop [data-p=end]").count() == 1


def test_text_word_menu_sets_start_and_end(page, studio, project):
    open_editor(page, studio)
    page.locator("#edWords .ed-w", has_text="слово70").first.click()  # 35 s
    page.locator("#edPop [data-p=start]").click()
    assert wait_for(page, lambda: abs(clip(2)["start_sec"] - 34.88) < 0.3)
    page.locator("#edWords .ed-w", has_text="слово90").first.click()  # 45 s
    page.locator("#edPop [data-p=end]").click()
    assert wait_for(page, lambda: abs(clip(2)["end_sec"] - 45.3) < 0.5)


def test_ctrl_z_and_ctrl_y_undo_bounds(page, studio, project):
    open_editor(page, studio)
    page.locator("#edWords .ed-w", has_text="слово70").first.click()  # 35 s
    page.locator("#edPop [data-p=start]").click()
    assert wait_for(page, lambda: abs(clip(2)["start_sec"] - 34.88) < 0.3)
    page.locator("#edWords .ed-w", has_text="слово90").first.click()  # 45 s
    page.locator("#edPop [data-p=end]").click()
    assert wait_for(page, lambda: abs(clip(2)["end_sec"] - 45.3) < 0.5)

    assert page.locator("#edTrack .rl b").count() > 0  # the time ruler is drawn
    assert page.locator("#edChg").is_hidden()
    page.keyboard.press("Control+z")  # the end goes back
    assert "кінець" in page.locator("#edChg").inner_text()  # a line says what changed
    assert page.locator("#edTrack .trace").count() == 1  # and a dashed frame shows the old bounds
    assert wait_for(page, lambda: clip(2)["end_sec"] == 50.0 and abs(clip(2)["start_sec"] - 34.88) < 0.3)
    page.keyboard.press("Control+z")  # then the start
    assert wait_for(page, lambda: clip(2)["start_sec"] == 30.0)
    page.keyboard.press("Control+z")  # nothing left: no change, no error
    page.keyboard.press("Control+y")
    assert wait_for(page, lambda: abs(clip(2)["start_sec"] - 34.88) < 0.3 and clip(2)["end_sec"] == 50.0)
    page.keyboard.press("Control+Shift+z")
    assert wait_for(page, lambda: abs(clip(2)["end_sec"] - 45.3) < 0.5)


def test_bracket_keys_set_bounds_at_playhead(page, studio, project):
    open_editor(page, studio)
    page.evaluate("document.getElementById('edVideo').currentTime = 33.0")
    page.wait_for_function("Math.abs(Editor.state().time - 33) < 0.2")
    page.keyboard.press("[")
    assert wait_for(page, lambda: abs(clip(2)["start_sec"] - 32.88) < 0.3)  # snapped just before the word at 33.0

    page.evaluate("document.getElementById('edVideo').currentTime = 47.1")
    page.wait_for_function("Math.abs(Editor.state().time - 47.1) < 0.2")
    page.keyboard.press("]")
    assert wait_for(page, lambda: abs(clip(2)["end_sec"] - 47.5) < 0.3)  # snapped to the end of the word


def test_drag_on_track_scrubs_video(page, studio, project):
    open_editor(page, studio)
    page.wait_for_function("document.querySelectorAll('#edTrack .w').length > 0")
    track = page.locator("#edTrack").bounding_box()
    y = track["y"] + track["height"] - 6  # below the word chips: plain track
    page.mouse.move(track["x"] + track["width"] * 0.3, y)
    page.mouse.down()
    first = page.evaluate("Editor.state().time")
    page.mouse.move(track["x"] + track["width"] * 0.7, y, steps=8)
    page.wait_for_function(f"Editor.state().time > {first} + 3")
    page.mouse.up()
    assert page.evaluate("Editor.state().paused") is True
    assert page.locator("#edPop").count() == 0
    # bounds untouched by scrubbing
    assert clip(2)["start_sec"] == 30.0 and clip(2)["end_sec"] == 50.0


def test_playhead_stays_inside_the_clip(page, studio, project):
    open_editor(page, studio)
    page.wait_for_function("document.querySelectorAll('#edTrack .w').length > 0")
    track = page.locator("#edTrack").bounding_box()
    y = track["y"] + track["height"] - 4
    page.mouse.move(track["x"] + track["width"] * 0.5, y)
    page.mouse.down()
    page.mouse.move(track["x"] + track["width"] - 2, y, steps=6)  # far past the end bracket
    page.mouse.up()
    page.wait_for_function("Math.abs(Editor.state().time - 50) < 0.3")  # stopped at the clip end (50 s)
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    for _ in range(12):
        page.keyboard.press("ArrowLeft")
    page.wait_for_function("Math.abs(Editor.state().time - 30) < 0.3")  # and at the start (30 s)

    # moving the end bracket later lets the playhead reach further.
    # Drag the bracket, as a person does: the editor never lets the playhead stand past the end,
    # so setting currentTime = 51 and pressing «]» raced its clamp and failed on a slow machine.
    handle = page.locator("#edTrack .hd[data-h='end']").bounding_box()
    hy = handle["y"] + handle["height"] / 2
    page.mouse.move(handle["x"] + handle["width"] / 2, hy)
    page.mouse.down()
    page.mouse.move(handle["x"] + handle["width"] / 2 + track["width"] * 0.08, hy, steps=5)
    page.mouse.up()
    assert wait_for(page, lambda: clip(2)["end_sec"] > 50.7)
    new_end = clip(2)["end_sec"]
    page.evaluate("document.getElementById('edVideo').currentTime = 40.0")
    page.wait_for_function("Math.abs(Editor.state().time - 40) < 0.2")
    track = page.locator("#edTrack").bounding_box()  # the zoom follows the new bounds
    page.mouse.move(track["x"] + track["width"] * 0.5, y)
    page.mouse.down()
    page.mouse.move(track["x"] + track["width"] - 2, y, steps=6)
    page.mouse.up()
    page.wait_for_function(f"Math.abs(Editor.state().time - {new_end}) < 0.3")


def test_text_loads_when_an_edge_is_dragged_past_it(page, studio, project):
    """Dragging a yellow edge far beyond the loaded text brings in the words there, with no switching of videos."""
    open_editor(page, studio)
    page.wait_for_function("document.querySelectorAll('#edTrack .w').length > 0")
    before = page.evaluate("Editor.state().lastWord")
    assert before < 100  # clip 30-50 s: text is loaded to about 95 s
    handle = page.locator("#edTrack .hd[data-h='end']").bounding_box()
    track = page.locator("#edTrack").bounding_box()
    hy = handle["y"] + handle["height"] / 2
    page.mouse.move(handle["x"] + handle["width"] / 2, hy)
    page.mouse.down()
    page.mouse.move(track["x"] + track["width"] - 2, hy, steps=8)  # the track scrolls on while the pointer waits at its edge
    page.wait_for_function("Editor.state().end > 72", timeout=20000)
    page.wait_for_function(f"Editor.state().lastWord > {before} + 5", timeout=10000)
    page.mouse.up()


def test_drag_handle(page, studio, project):
    open_editor(page, studio)

    handle = page.locator("#edTrack .hd[data-h='start']")
    box = handle.bounding_box()
    zoom = page.locator("#edTrack").bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] / 2, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + zoom["width"] * 0.1, y, steps=5)
    page.mouse.up()
    assert wait_for(page, lambda: clip(2)["start_sec"] > 31.0)
    assert clip(2)["end_sec"] - clip(2)["start_sec"] >= 3


def test_track_navigation(page, studio, project):
    open_editor(page, studio)
    first_label = lambda: page.evaluate("document.querySelector('#edTrack .phr').style.left")
    span = lambda: page.evaluate("(() => { const w = document.querySelector('#edMap .win'); return w.getBoundingClientRect().width / w.parentElement.getBoundingClientRect().width; })()")
    s0 = span()
    assert 0.3 < s0 < 0.95 and page.locator("#edZoomAll").is_disabled()  # the clip with a little room: the scrollbar shows there is more
    page.click("#edZoomIn"); page.click("#edZoomIn"); page.click("#edZoomIn")
    assert span() < s0 * 0.5 and page.locator("#edZoomAll").is_enabled()
    # the plain wheel scrolls sideways, it does not zoom
    before, w0 = first_label(), span()
    box = page.locator("#edTrack").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20)
    for _ in range(3):
        page.mouse.wheel(0, 200)
    page.wait_for_timeout(200)
    assert first_label() != before and abs(span() - w0) < 0.02
    # Ctrl + wheel zooms
    page.keyboard.down("Control"); page.mouse.wheel(0, 200); page.keyboard.up("Control")
    assert span() > w0 + 0.02
    # dragging the frame on the map moves the track
    before = first_label()
    win = page.locator("#edMap .win").bounding_box()
    page.mouse.move(win["x"] + win["width"] / 2, win["y"] + win["height"] / 2)
    page.mouse.down(); page.mouse.move(win["x"] + win["width"] / 2 - 120, win["y"] + 5, steps=4); page.mouse.up()
    assert first_label() != before
    page.click("#edZoomAll")
    assert abs(span() - s0) < 0.02
    assert not page.errors


def test_word_menu_sets_end(page, studio, project):
    open_editor(page, studio)
    page.wait_for_function("document.querySelectorAll('#edTrack .w').length > 0")
    chips = page.locator("#edTrack .w")
    # pick a visible word chip after the clip end (50 s); its number n sits at n * 0.5 s
    target = None
    for k in range(chips.count()):
        n = int(chips.nth(k).inner_text().lower().replace("слово", ""))
        if 51 <= n * 0.5 <= 54:
            target, t = chips.nth(k), n * 0.5
            break
    assert target is not None
    target.locator("xpath=..").hover()  # a phrase opens up under the mouse, so every word in it can be clicked
    target.click()
    page.locator("#edPop").wait_for(state="visible")
    # regression: the menu once shared a class with the Темп/Мат pop-ups and shrank to one scrollable row
    box = page.evaluate("""() => { const p = document.getElementById('edPop'); const r = p.getBoundingClientRect();
      return {sh: p.scrollHeight, ch: p.clientHeight, w: r.width, n: p.querySelectorAll('button').length,
              ok: [...p.querySelectorAll('button')].every(b => { const q = b.getBoundingClientRect(); return q.bottom <= r.bottom + 1 && q.height > 20; })}; }""")
    assert box["n"] >= 2 and box["ok"] and box["sh"] <= box["ch"] + 1 and box["w"] < 400, box
    page.click("#edPop [data-p='end']")
    assert wait_for(page, lambda: abs(clip(2)["end_sec"] - (t + 0.5)) < 0.05)
    assert page.locator("#edPop").count() == 0


# ─── Post text & downloads ───────────────────────────────────────────────────

def test_edit_post_texts(page, studio, project):
    """The post lives on step 2, folded in the tab «Перевірка»; step 1 keeps only the clip's text."""
    keep_first_clip()
    open_editor(page, studio)
    assert page.locator("#edTabText").is_visible() and page.locator("#edCaption").is_hidden()
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    idx = page.evaluate("Editor.state().clipIndex")
    page.click("#vxTabs button[data-t='post']")
    assert page.locator("#edCaption").is_hidden() and page.locator("#vxNets").is_visible()
    page.click("#vxPostFold")
    page.fill("#edCaption", "Новий опис")
    page.press("#edCaption", "Tab")
    page.fill("#edTags", "шорти, подкаст")
    page.press("#edTags", "Tab")
    assert wait_for(page, lambda: clip(idx)["caption"] == "Новий опис" and clip(idx)["hashtags"] == ["#шорти", "#подкаст"])
    # every app takes its own part: Shorts has only a name, the others the description with hashtags
    page.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { window.copied = t; } } })")
    for app, want in (("tiktok", "Новий опис\n\n#шорти #подкаст"), ("facebook", "Новий опис\n\n#шорти #подкаст"),
                      ("youtube", "Новий опис\n\n#шорти #подкаст"), ("shorts", f"{clip(idx)['title']} #shorts")):
        page.click(f"#vxNets button[data-n='{app}']")
        page.wait_for_function("(t) => window.copied === t", arg=want)
    assert not page.errors


def test_first_download_of_the_day_asks_where_to_save(page, studio, project):
    from config_loader import app_config
    app_config.studio.download_ask_daily, app_config.studio.download_asked_on = True, ""
    try:
        open_editor(page, studio)
        page.click("#edSrt")
        page.wait_for_selector("#dlAskTitle")
        assert "Куди зберігати?" in page.text_content("#dlAskTitle")
        with expect_saved(page) as dl:
            page.click("[data-a='keep']")
        assert dl.value.suggested_filename.endswith(".srt")
        assert page.locator(".dl-toast button").is_visible()  # «Відкрити папку»
        assert app_config.studio.download_asked_on  # remembered: the next download is silent
        with expect_saved(page):
            page.click("#edSrt")
        assert page.locator("#dlAskTitle").count() == 0
        assert not page.errors
    finally:
        app_config.studio.download_ask_daily, app_config.studio.download_asked_on = False, ""


def test_download_single_clip_and_zip(page, studio, project):
    open_editor(page, studio)
    with expect_saved(page) as dl:
        page.click("#edMp4")
    assert dl.value.suggested_filename.endswith(".mp4")

    with expect_saved(page) as dl:
        page.click("#edSrt")
    assert dl.value.suggested_filename.endswith(".srt")

    page.keyboard.press("y")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("y")
    assert wait_for(page, lambda: sum(c["review_status"] == "keep" for c in db.get_candidate_clips(PROJECT_ID)) == 2)
    page.click("#edMode button[data-m='vx']")  # the ZIP of kept clean clips lives on «Вертикальні кліпи» → «Ще»
    with expect_saved(page, timeout=30000) as dl:
        vx_more(page, "#vxZipClean")
        page.click("#vxDlSubs")
    path = dl.value.path()
    names = zipfile.ZipFile(io.BytesIO(open(path, "rb").read())).namelist()
    assert sum(n.endswith(".mp4") for n in names) == 2
    assert "posts.txt" in names
    assert not page.errors


def test_back_returns_home(page, studio, project):
    open_editor(page, studio)
    page.click("#edBack")
    page.locator("#editor").wait_for(state="hidden")
    assert page.locator(".history-item-left", has_text="Тестовий подкаст").is_visible()
    # The home page must come back intact: top of the page, centred hero layout.
    page.wait_for_timeout(300)
    assert page.evaluate("window.scrollY") == 0
    assert page.evaluate("getComputedStyle(document.getElementById('step1Card')).display") == "flex"


def test_editor_fits_phone_and_dark_theme(browser, studio, project):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark")
    p = ctx.new_page()
    open_editor(p, studio)
    assert p.evaluate("document.getElementById('editor').scrollWidth <= window.innerWidth")
    bg = p.evaluate("getComputedStyle(document.getElementById('editor')).backgroundColor")
    assert bg == "rgb(12, 12, 12)"
    ctx.close()


# ─── Vertical 9:16 export ────────────────────────────────────────────────────

def vx_tab(page, t):
    """«Вертикальні кліпи» shows one settings tab at a time: Кадр, Субтитри (Вигляд / Слова), Заголовок, Ефекти (Ефекти / Музика), Перевірка."""
    top = {"text": "style", "music": "fx"}.get(t, t)
    page.click(f"#vxTabs button[data-t='{top}']")
    if top != t:
        page.click(f"#vxSubs button[data-t='{t}']")


def vx_group(page, tab, g):
    """Subtitles and title tabs are split into groups (look / text, the title also set): open one of them."""
    page.click(f"#vxTabs button[data-t='{tab}']")
    page.click(f"#vxSubs button[data-t='{tab}'][data-g='{g}']")


def vx_more(page, item):
    """Rarer downloads live under «Ще ▾» next to the big download button."""
    page.click("#vxMoreBtn")
    page.click(item)


def test_vertical_preview_settings_and_download(page, studio, project):
    keep_first_clip()  # step 2 works on clips «В роботі»
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    # The test video has no faces, so «Авто» shows the whole frame on a blurred background.
    page.wait_for_function("Vertical.state().layout === 'blur'", timeout=20000)
    page.wait_for_function("Vertical.state().words > 0")
    page.click("#vxHelpBtn")
    assert page.locator("#vxNote").is_visible()

    # Pick a caption style and framing: saved per clip.
    assert page.locator("#vxStyle button[data-v='one'] .vx-tile").is_visible()  # «Стиль» is the first tab, styles as pictures
    page.click("#vxStyle button[data-v='one']")
    vx_tab(page, "frame")
    page.click("#vxFrame button[data-v='blur']")
    idx = page.evaluate("Editor.state().clipIndex")
    assert wait_for(page, lambda: clip(idx).get("vertical_opts", {}).get("style") == "one"
                    and clip(idx)["vertical_opts"].get("frame") == "blur")

    # Fix a word in the captions.
    vx_tab(page, "text")
    page.locator("#vxWords button").first.click()
    page.fill("#vxWinput", "ВИПРАВЛЕНО")
    page.click("#vxWsave")
    assert wait_for(page, lambda: any(e.get("w") == "ВИПРАВЛЕНО" for e in clip(idx)["vertical_opts"].get("edits", {}).values()))
    assert "dot" in page.get_attribute("#vxTabText", "class")  # the «Текст» tab shows there are fixes
    page.click("#vxPhone")  # click on the preview plays it
    page.wait_for_function("Vertical.state().cap.length > 0", timeout=8000)
    page.wait_for_function("!document.getElementById('edVideo').paused")
    page.click("#vxPlay")
    page.wait_for_function("document.getElementById('edVideo').paused")
    # «Скачати» is wide: the player column is out of the way, and comes back on «Текст»
    assert page.evaluate("document.querySelector('.ed-cols').classList.contains('vx-mode')")
    assert not page.locator("#edTabs").is_visible()  # its own screen, the table's tabs are out of the way
    assert page.locator("#vxPhone").bounding_box()["width"] >= 200

    with expect_saved(page, timeout=120000) as dl:
        page.click("#vxDlSubs")
    import re
    assert re.search(r" 9x16( \(\d+\))?\.mp4$", dl.value.suggested_filename)  # «(2)» when an earlier test saved the same name
    import subprocess
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", dl.value.path()], capture_output=True, text=True).stdout.strip()
    assert info == "1080,1920"

    # Choosing a format in «▾» only makes it the big button: nothing starts until that button is clicked.
    started = []
    page.on("download", started.append)
    for item, name in (("#vxMp4", "чисте 16:9"), ("#vxSrt", "субтитри SRT"), ("#vxDlClean", "чисте 9:16")):
        vx_more(page, item)
        page.wait_for_timeout(700)
        assert name in page.locator("#vxDlSubs").inner_text()
        assert not started and "busy" not in page.get_attribute("#vxDlSubs", "class")
    # …remembered also after a reload; the big button downloads it
    vx_more(page, "#vxMp4")
    assert page.evaluate("localStorage.getItem('studio-vx-dl')") == "mp4"
    with expect_saved(page) as dl:
        page.click("#vxDlSubs")
    assert "9x16" not in dl.value.suggested_filename
    # Back to the table: Текст / Допис / Скачати are where they were.
    page.click("#edMode button[data-m='table']")
    assert page.locator("#edPlay").is_visible()
    assert page.locator("#edMp4").is_visible() and page.locator("#edGoVx").is_visible()
    page.click("#edGoVx")
    assert page.locator("#vxPhone").is_visible()
    assert not page.errors


def test_vertical_title_size_colour_and_scrub(page, studio, project):
    keep_first_clip()  # step 2 works on clips «В роботі»
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    idx = page.evaluate("Editor.state().clipIndex")
    vx_tab(page, "hook")
    page.check("#vxHookOn")
    page.fill("#vxHookText", "МІЙ ЗАГОЛОВОК")
    page.keyboard.press("Enter")
    vx_group(page, "hook", "look")
    page.click("#vxHookPreset button[data-v='blk']")
    vx_group(page, "hook", "set")
    page.click("#vxHookColors .vx-cf[data-key='hook_fg'] .vx-cfh")
    page.click("#vxHookColors .vx-cf[data-key='hook_fg'] .vx-q[data-c='FF4D4D']")
    assert page.locator("#vxHookColors .vx-cf[data-key='hook_color']").is_hidden()  # the first-line colour exists only for «Два кольори»
    vx_group(page, "hook", "look")
    page.click("#vxHookPreset button[data-v='duo']")
    vx_group(page, "hook", "set")
    page.click("#vxHookColors .vx-cf[data-key='hook_color'] .vx-cfh")
    page.click("#vxHookColors .vx-cf[data-key='hook_color'] .vx-q[data-c='3FA0FF']")
    vx_group(page, "hook", "look")
    page.click("#vxHookPreset button[data-v='blk']")
    vx_group(page, "hook", "set")
    page.click("#vxHookDur button[data-v='all']")
    vx_group(page, "style", "text")  # every subtitle setting is on «Субтитри» now (no «Тонко»)
    page.click("#vxSubColors .vx-cf[data-key='color'] .vx-cfh")
    page.click("#vxSubColors .vx-cf[data-key='color'] .vx-q[data-c='FF4D4D']")
    page.locator("#vxSize").fill("130")
    page.locator("#vxSize").dispatch_event("change")
    assert wait_for(page, lambda: (lambda o: o.get("hook_text") == "МІЙ ЗАГОЛОВОК" and o.get("hook_preset") == "blk"
                                   and o.get("hook_fg") == "FF4D4D" and o.get("hook_color") == "3FA0FF" and o.get("hook_full") is True and o.get("color") == "FF4D4D" and o.get("size") == 1.3)(clip(idx).get("vertical_opts", {})))
    assert page.locator("#vxHook").inner_text() == "МІЙ ЗАГОЛОВОК"
    # Scrub to the middle of the clip
    box = page.locator("#vxStrip").bounding_box()
    dur = page.evaluate("(() => { const s = Editor.state(); return s.end - s.start; })()")
    page.mouse.click(box["x"] + box["width"] * 8 / dur, box["y"] + 20)
    t = page.evaluate("Editor.state().time - Editor.state().start")
    assert abs(t - 8) < 0.3
    # «Беру» right here, and the clip stays open
    page.click("#vxStatus")
    page.click("#edStatusMenu button[data-s='keep']")
    assert wait_for(page, lambda: clip(idx)["review_status"] == "keep")
    assert page.evaluate("Editor.state().clipIndex") == idx
    assert page.locator("#vxStatus").inner_text().startswith("В роботі")
    # Rounded plates, for captions and for the title
    page.click("#vxRound button[data-v='1']")
    vx_group(page, "hook", "set")
    page.click("#vxHookRound button[data-v='1']")
    assert wait_for(page, lambda: (lambda o: o.get("round") is True and o.get("hook_round") is True)(clip(idx).get("vertical_opts", {})))
    assert not page.errors


def test_vertical_title_ideas_pick_and_shorts(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    idx = page.evaluate("Editor.state().clipIndex")
    vx_tab(page, "hook")
    ideas = page.locator("#vxIdeaList .vx-idea")
    ideas.first.wait_for(timeout=6000)
    assert ideas.count() == 3
    assert "питання" in ideas.nth(1).inner_text()
    ideas.nth(1).click()
    assert wait_for(page, lambda: (lambda o: o.get("hook") is True and o.get("hook_text") == "Чи можна стати мільйонером чесно?")(clip(idx).get("vertical_opts", {})))
    assert ideas.nth(1).get_attribute("aria-checked") == "true"
    assert "мільйонером" in page.locator("#vxHook").inner_text().lower()
    assert wait_for(page, lambda: db.title_choices()["recent"][:1] == [{"kind": "питання", "text": "Чи можна стати мільйонером чесно?"}])
    assert clip(idx)["title_variants"][0]["kind"] == "шок"
    assert not page.errors


def test_vertical_title_wishes(page, studio, project, monkeypatch):
    """«Який заголовок ти хочеш?»: a wish gives three new titles, the wishes stay above them and lead back."""
    keep_first_clip()
    prompts = []

    def suggest(text, title, lang, taste=None, client=None, why="", chat=()):
        prompts.append([s["wish"] for s in chat])
        if chat and chat[-1]["wish"] == "зламайся":
            raise title_ideas.TitleIdeasError(title_ideas.QUOTA_MESSAGE)
        return [{"kind": k, "text": f"{k} {len(prompts)}"} for k in title_ideas.KINDS]
    monkeypatch.setattr(title_ideas, "suggest_titles", suggest)
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    idx = page.evaluate("Editor.state().clipIndex")
    vx_tab(page, "hook")
    first, steps, line = page.locator("#vxIdeaList .vx-idea").first, page.locator("#vxWishSteps button"), page.locator("#vxWishText")
    pw_expect(first).to_contain_text("шок 1")
    assert page.locator("#vxWishSteps").is_hidden() and page.locator("#vxWishGo").is_disabled()
    line.fill("Акцент на зраді")
    line.press("Enter")
    pw_expect(first).to_contain_text("шок 2")
    pw_expect(steps).to_have_text(["Перші", "Акцент на зраді"])
    assert line.input_value() == ""
    page.click("#vxWishQuick button:has-text('Коротше')")
    pw_expect(first).to_contain_text("шок 3")
    assert prompts[-1] == ["", "Акцент на зраді", "Коротше"]
    # A failed wish stays in the line, the titles stay on the screen
    line.fill("зламайся")
    page.click("#vxWishGo")
    pw_expect(page.locator("#vxIdeaNote")).to_have_text(title_ideas.QUOTA_MESSAGE)
    assert line.input_value() == "зламайся" and steps.count() == 3
    # Back to an earlier wish: its titles are there and can be picked
    steps.nth(1).click()
    pw_expect(first).to_contain_text("шок 2")
    first.click()
    assert wait_for(page, lambda: clip(idx).get("vertical_opts", {}).get("hook_text") == "шок 2")
    assert [s["wish"] for s in clip(idx)["title_chat"]] == ["", "Акцент на зраді", "Коротше"]
    assert not page.errors


def test_template_is_saved_and_put_on_several_clips(page, studio, project):
    for c in sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])[:2]:
        db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="keep")
    for t in db.list_vertical_templates():
        db.delete_vertical_template(t["name"])
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    # Save the current look as «Подкаст» from the «Стиль» tab
    vx_tab(page, "style")
    page.click("#vxStyle button[data-v='one']")
    page.click("#vxTplBtn")
    page.click("#vxTplNew")
    page.fill("#vxTplName", "Подкаст")
    page.click("#vxTplOk")
    assert wait_for(page, lambda: [t["name"] for t in db.list_vertical_templates()] == ["Подкаст"])
    page.click("#vxTmClose")
    assert page.locator("#vxTplCur").inner_text() == "Подкаст"
    # «Вибрати кілька» puts it on both clips «В роботі»
    page.click("#vxPickBtn")
    page.click("#vxPickAll")
    page.click("#vxPickMore")
    page.hover("#vxPickTpl")
    page.click("#vxPickTpl button[data-tpl='Подкаст']")
    page.click(".ask-dialog button[data-a=yes]")
    assert wait_for(page, lambda: all(c["vertical_opts"].get("style") == "one" for c in db.get_candidate_clips(PROJECT_ID) if c["review_status"] == "keep"))
    assert not page.errors


def test_templates_are_offered_only_for_their_framing(page, studio, project):
    for c in sorted(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])[:1]:
        db.update_clip_fields(PROJECT_ID, c["clip_index"], review_status="keep")
    for t in db.list_vertical_templates():
        db.delete_vertical_template(t["name"])
    db.save_vertical_template("Лише стрім", {"style": "one", "mode": "stream"})
    db.save_vertical_template("Для Авто", {"style": "one", "mode": "auto", "frame": "auto"})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.click("#vxTplBtn")
    page.locator("#vxTplModal").wait_for(state="visible")
    names = page.locator("#vxTmMine .vx-tcard b").all_inner_texts()
    assert [n.replace(" ✓", "") for n in names] == ["Для Авто"]
    assert "ще 1 для інших режимів" in page.locator("#vxTplCount").inner_text()
    page.click("#vxTmClose")
    for t in db.list_vertical_templates():
        db.delete_vertical_template(t["name"])
    assert not page.errors


def test_vertical_zip_of_kept_clips(page, studio, project):
    open_editor(page, studio)
    page.keyboard.press("y")
    assert wait_for(page, lambda: sum(c["review_status"] == "keep" for c in db.get_candidate_clips(PROJECT_ID)) == 1)
    page.click("#edMode button[data-m='vx']")
    with expect_saved(page, timeout=180000) as dl:
        vx_more(page, "#vxZip")
        page.click("#vxDlSubs")
    names = zipfile.ZipFile(io.BytesIO(open(dl.value.path(), "rb").read())).namelist()
    assert len(names) == 1 and names[0].endswith(" 9x16.mp4")
    assert not page.errors


# ─── Step rail, header menu, clip strip (2026-11 layout) ────────────────────

def test_title_is_edited_in_place(page, studio, project):
    open_editor(page, studio)
    t = page.locator("#edClipTitle")
    t.click()
    page.keyboard.press("Control+A")
    page.keyboard.type("Заголовок з місця")
    page.keyboard.press("y")  # typing in the title never marks the clip
    page.keyboard.press("Enter")
    assert wait_for(page, lambda: clip(2)["title"] == "Заголовок з місцяy")
    assert clip(2)["review_status"] == ""
    assert "Заголовок з місцяy" in page.locator("#edList .ed-row").nth(0).inner_text()
    t.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    page.keyboard.press("Enter")  # an empty title is refused and the old one comes back
    assert t.text_content() == "Заголовок з місцяy"
    assert not page.errors


def test_rail_folds_and_remembers(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edMode button[data-m='table'] b").is_visible()
    page.click("#edFold")
    assert page.evaluate("document.getElementById('editor').classList.contains('rail-mini')")
    assert not page.locator("#edMode button[data-m='table'] b").is_visible()
    assert page.locator("#edStep1").inner_text() == "0/4"
    page.reload()  # F5 opens the same video again
    page.locator("#editor").wait_for(state="visible")
    assert page.evaluate("document.getElementById('editor').classList.contains('rail-mini')")
    page.click("#edFold")
    assert page.locator("#edMode button[data-m='table'] b").is_visible()
    assert not page.errors


def test_reanalyze_visible_and_next_button(page, studio, project):
    open_editor(page, studio)
    assert page.locator("#edReanalyze").is_visible()
    assert "Шукати кліпи заново" in page.locator("#edReanalyze").inner_text()
    page.keyboard.press("y")
    assert wait_for(page, lambda: clip(2)["review_status"] == "keep")
    assert "1 з 4" in page.locator("#edStep1").inner_text()
    assert page.locator("#edCnt_keep").inner_text() == "1"
    page.wait_for_function("Editor.state().num === 4")  # the kept clip left «Вірусні»: the next one opened by itself
    page.click("#edGoNext")  # «Наступний»: on to the next clip in the strip
    page.wait_for_function("Editor.state().num !== 4")
    assert not page.errors


def test_step_two_strip_lists_kept_clips(page, studio, project):
    open_editor(page, studio)
    page.keyboard.press("y")
    assert wait_for(page, lambda: clip(2)["review_status"] == "keep")
    page.click("#edMode button[data-m='vx']")
    assert page.locator("#edList .ed-row").count() == 1
    # step 2: the shelves a clip can come back from (В роботі · Виконані · Не беру), «Вірусні» and «Запас» stay on step 1
    assert page.locator("#edShelves [data-f='keep'][aria-pressed='true']").is_visible()
    assert page.locator("#edShelves [data-f='new']").is_hidden() and page.locator("#edShelves [data-f='reserve']").is_hidden()
    page.click("#edMode button[data-m='table']")
    assert page.locator("#edList .ed-row").count() == 3  # the «Вірусні» shelf
    assert not page.errors


def test_clip_thumbnail(studio, project):
    import urllib.request
    with urllib.request.urlopen(f"{studio['url']}/api/projects/{PROJECT_ID}/clips/2/thumbnail", timeout=20) as r:
        assert r.headers["Content-Type"] == "image/jpeg"
        assert len(r.read()) > 500


def test_strip_drags_with_mouse(page, studio, project):
    page.set_viewport_size({"width": 900, "height": 800})
    open_editor(page, studio)
    lst = page.locator("#edList")
    page.evaluate("document.getElementById('edList').style.width = '300px'")
    before = page.evaluate("document.getElementById('edList').scrollLeft")
    cur = page.evaluate("Editor.state().cur")
    lst.scroll_into_view_if_needed()
    box = lst.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 250, y)
    page.mouse.down()
    page.mouse.move(box["x"] + 150, y, steps=5)
    page.mouse.move(box["x"] + 60, y, steps=5)
    page.mouse.up()
    page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('edList').scrollLeft") > before + 50
    assert page.evaluate("Editor.state().cur") == cur  # a drag does not open the clip under the mouse
    assert not page.errors


def test_favicon(studio):
    import urllib.request
    with urllib.request.urlopen(studio["url"] + "/favicon.svg") as r:
        assert r.headers["Content-Type"].startswith("image/svg")
        assert b"<svg" in r.read()


def test_vertical_tabs_more_menu_and_prev_next(page, studio, project):
    open_editor(page, studio)
    page.keyboard.press("y")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("y")
    assert wait_for(page, lambda: sum(c["review_status"] == "keep" for c in db.get_candidate_clips(PROJECT_ID)) == 2)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    # The header speaks about step 2
    assert page.locator(".ed-stat-vx").is_visible() and page.locator("#edShelves [data-f='new']").is_hidden()
    # One tab at a time, remembered
    vx_tab(page, "hook")
    assert page.locator("#vxHookOn").is_visible() and not page.locator("#vxStyle").is_visible()
    page.click("#edMode button[data-m='table']")
    page.click("#edMode button[data-m='vx']")
    assert page.locator("#vxHookOn").is_visible()
    # Height of the captions stays a slider on «Налаштування»
    vx_group(page, "style", "text")
    assert page.locator("#vxPos").is_visible()
    # «Ще ▾» opens and closes
    assert page.locator("#vxZip").is_hidden()
    assert page.locator("#vxDlClean").is_hidden()  # one main download; the other formats wait in the menu
    page.click("#vxMoreBtn")
    assert page.locator("#vxZip").is_visible() and page.locator("#vxDlClean").is_visible() and page.locator("#vxCopyPost").count() == 0
    page.keyboard.press("Escape")
    assert page.locator("#vxZip").is_hidden()
    # Previous / next kept clip
    # (the current clip may be first or last by time, so go whichever way moves)
    first = page.evaluate("Editor.state().clipIndex")
    page.click("#vxNext")
    page.wait_for_timeout(300)
    go, back = ("#vxNext", "#vxPrev")
    if page.evaluate("Editor.state().clipIndex") == first:
        go, back = ("#vxPrev", "#vxNext")
        page.click(go)
    page.wait_for_function(f"Editor.state().clipIndex !== {first}")
    page.click(back)
    page.wait_for_function(f"Editor.state().clipIndex === {first}")
    assert not page.errors


def test_reload_and_back_keep_the_place(page, studio, project):
    """F5 comes back to the same video, step and clip; the browser «Назад» goes to the videos, not out of the studio."""
    open_editor(page, studio)
    page.keyboard.press("ArrowDown")
    page.wait_for_function("location.hash.includes('c=')")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("location.hash.includes('s=2')")
    before = page.evaluate("Editor.state().clipIndex")
    assert f"c={before}" in page.evaluate("location.hash")

    page.reload()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function(f"Editor.state().clipIndex === {before}")
    assert page.evaluate("document.getElementById('editor').classList.contains('is-vx')")

    page.go_back()
    page.locator("#editor").wait_for(state="hidden")
    assert page.url.startswith(studio["url"]) and page.evaluate("location.hash") == ""
    page.go_forward()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function(f"Editor.state().clipIndex === {before}")

    page.click("#edBack")
    page.locator("#editor").wait_for(state="hidden")
    assert page.evaluate("location.hash") == ""

    # an address of a video that is gone: the home screen and a clear note, no error
    page.goto(studio["url"] + "/#v=no_such_video&s=1")
    page.wait_for_function("location.hash === ''")
    assert "немає" in page.locator("#toast").text_content()
    assert not page.locator("#editor").is_visible()


def test_step2_without_clips_in_work_explains_what_to_do(page, studio, project):
    """Nothing «В роботі» yet: step 2 shows an explanation and a way back, not a random clip."""
    db.update_clip_fields(PROJECT_ID, 2, review_status="drop")
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.locator("#vxEmpty").wait_for(state="visible")
    assert page.locator("#vxPhone").is_hidden()
    assert page.locator("#edList .ed-row.dropped").count() == 0  # «Не беру» stays out of the strip
    page.click("#vxEmptyBack")
    page.wait_for_function("!document.getElementById('editor').classList.contains('is-vx')")

    page.keyboard.press("y")  # take the open clip in work → step 2 shows the phone
    assert wait_for(page, lambda: any(c["review_status"] == "keep" for c in db.get_candidate_clips(PROJECT_ID)))
    page.click("#edMode button[data-m='vx']")
    page.locator("#vxPhone").wait_for(state="visible")
    assert page.locator("#vxEmpty").is_hidden()
    assert not page.errors


def test_keyboard_stays_in_the_open_window(page, studio, project):
    """With the editor open, Tab never lands on the home page under it; closing gives the page back."""
    open_editor(page, studio)
    page.wait_for_function("document.querySelector('main.studio-container').inert")
    for _ in range(12):
        page.keyboard.press("Tab")
        assert page.evaluate("document.getElementById('editor').contains(document.activeElement)")
    page.click("#edBack")
    page.locator("#editor").wait_for(state="hidden")
    page.wait_for_function("!document.querySelector('main.studio-container').inert")
    assert not page.errors


def test_phone_editor_opens_at_the_top(page, studio, project):
    """On a narrow screen the editor starts at the video, not scrolled down to the clip strip."""
    page.set_viewport_size({"width": 390, "height": 844})
    open_editor(page, studio)
    page.wait_for_timeout(300)
    top = page.evaluate("document.getElementById('edVideo').getBoundingClientRect().top")
    assert 0 <= top < 844
    assert not page.errors


def test_search_again_keeps_marks_and_asks_what_to_look_for(page, studio, project):
    open_editor(page, studio)
    page.keyboard.press("y")
    assert wait_for(page, lambda: clip(2)["review_status"] == "keep")
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/queue") and r.method == "POST" else None)
    page.click("#edReanalyze")
    page.locator(".ask-dialog").wait_for(state="visible")
    assert page.locator(".ask-search").count() == 0  # no experimental search mode any more
    # «Що шукати»: the same seven choices as on the home page, preset to the one picked there
    assert page.locator("#askFilter option").count() == 7
    assert page.locator("#askFilter").input_value() == page.locator("#heroFilter").input_value()
    page.select_option("#askFilter", "Storytelling")
    assert "Позначені кліпи (1) залишаться" in page.locator(".ask-dialog").inner_text()
    page.click(".ask-dialog [data-a='yes']")
    assert wait_for(page, lambda: sent)
    assert "search_mode" not in sent[0] and sent[0]["project_ids"] == [PROJECT_ID]
    assert sent[0]["filter_mode"] == "Storytelling"
    assert not page.errors


def test_preview_speed_buttons_set_the_playback_rate(page, studio, project):
    open_editor(page, studio)
    rate = lambda: page.evaluate("document.getElementById('edVideo').playbackRate")
    assert rate() == 1
    page.click("#edSpeed [data-r='2']")
    assert rate() == 2 and page.locator("#edSpeed [data-r='2']").get_attribute("aria-pressed") == "true"
    page.click("#edSpeed [data-r='3']")
    assert rate() == 3 and page.locator("#edSpeed [data-r='2']").get_attribute("aria-pressed") == "false"
    assert page.evaluate("document.getElementById('edVideo').defaultPlaybackRate") == 3  # next clip keeps it
    page.click("#edSpeed [data-r='1']")
    assert rate() == 1
    assert not page.errors
