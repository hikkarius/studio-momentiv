"""tests/e2e/test_clip_check.py — the tab «Перевірка»: words with sound, app buttons, silent start, length, the folded post."""
from pathlib import Path

import pytest

import backend.server as server
from backend import db

from .conftest import PROJECT_ID, expect_saved
from .test_step2_layout import open_step2
from .test_ui import clip, open_editor, pop_click, wait_for


@pytest.fixture
def transcript(monkeypatch):
    """Puts words into the video: transcript([(start, end, word)…], lang)."""
    def put(words, lang="uk"):
        rows = [{"start": a, "end": b, "word": w} for a, b, w in words]
        monkeypatch.setattr(server, "load_transcript_cache", lambda p, **kw: ([], rows, lang))
    return put


def open_check(page, studio):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='post']")
    page.wait_for_function("!document.querySelector('#vxChecks').textContent.includes('Шукаю')")
    return page.evaluate("Editor.state().clipIndex")


def row(page, i):
    return page.locator("#vxChecks .vx-ck").nth(i)


def kept_start():
    """The start of the clip that step 2 opens (keep_first_clip keeps the earliest one)."""
    return min(c["start_sec"] for c in db.get_candidate_clips(PROJECT_ID))


def test_dangerous_words_are_found_and_silenced(page, studio, project, transcript):
    a = kept_start()
    transcript([(a + 0.2, a + 0.6, "Добре"), (a + 3, a + 3.5, "Cocaína,"), (a + 5, a + 5.4, "matar"), (a + 7, a + 7.4, "materia")], "es")
    idx = open_check(page, studio)
    text = row(page, 0).inner_text()
    assert "2 небезпечні слова зі звуком" in text and "«Cocaína» на 0:03" in text and "«matar» на 0:05" in text
    row(page, 0).locator("button").click()
    assert wait_for(page, lambda: len(clip(idx)["mutes"]) == 2 and {m[2] for m in clip(idx)["mutes"]} == {"risky"})
    page.wait_for_function("document.querySelector('#vxChecks .vx-ck').classList.contains('ok')")
    assert "Без звуку: 2" in row(page, 0).inner_text()
    page.keyboard.press("Control+z")  # the tooltip promises it
    assert wait_for(page, lambda: clip(idx)["mutes"] == [])
    page.wait_for_function("document.querySelector('#vxChecks .vx-ck').classList.contains('bad')")
    page.keyboard.press("Control+Shift+z")
    assert wait_for(page, lambda: len(clip(idx)["mutes"]) == 2)
    page.wait_for_function("document.querySelector('#vxChecks .vx-ck').classList.contains('ok')")
    assert "Починається одразу" in row(page, 2).inner_text() and "Довжина" in row(page, 3).inner_text()
    assert not page.errors


def test_silent_start_and_a_language_the_list_does_not_know(page, studio, project, transcript):
    a = kept_start()
    transcript([(a + 4, a + 4.5, "Goede"), (a + 5, a + 5.5, "dag")], "nl")
    open_check(page, studio)
    assert "Слова цією мовою не перевіряю" in row(page, 0).inner_text() and "ok" not in row(page, 0).get_attribute("class")
    assert "Тиша на початку 4,0 с" in row(page, 2).inner_text()
    row(page, 2).locator("button").click()
    assert page.locator("#edTrack").is_visible()
    assert not page.errors


def test_the_title_on_the_video_is_starred_out_by_a_button(page, studio, project, transcript):
    a = kept_start()
    transcript([(a + 0.2, a + 0.6, "Dobrze")], "pl")
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], vertical_opts={"frame": "auto", "hook": True, "hook_text": "Kurwa, co za dzień"})
    idx = open_check(page, studio)
    page.wait_for_function("document.querySelector('#vxChecks').textContent.includes('Небезпечне в заголовку')")
    page.click("#vxChecks button[data-a='star']")
    assert wait_for(page, lambda: clip(idx)["vertical_opts"].get("hook_text") == "K***a, co za dzień")
    page.wait_for_function("!document.querySelector('#vxChecks').textContent.includes('Небезпечне в заголовку')")
    page.keyboard.press("Control+z")
    assert wait_for(page, lambda: clip(idx)["vertical_opts"].get("hook_text") == "Kurwa, co za dzień")
    assert not page.errors


def test_undo_and_redo_go_through_silence_and_title_in_order(page, studio, project, transcript):
    """«Заглушити», then «Зірочками»: Ctrl+Z twice and Ctrl+Shift+Z twice bring back both, whichever came first."""
    a = kept_start()
    transcript([(a + 0.2, a + 0.6, "Добре"), (a + 3, a + 3.5, "сука")])
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    was, starred = "Сука, що це", "С**а, що це"
    db.update_clip_fields(PROJECT_ID, first["clip_index"], vertical_opts={"frame": "auto", "hook": True, "hook_text": was})
    idx = open_check(page, studio)

    def is_now(mutes, title):
        assert wait_for(page, lambda: (len(clip(idx)["mutes"] or []), clip(idx)["vertical_opts"].get("hook_text")) == (mutes, title)), (mutes, title)
        page.wait_for_timeout(500)  # the clip that comes back from the server is on the screen
    mute, star = "#vxChecks button[data-a='mute']", "#vxChecks button[data-a='star']"
    for one, other, half in ((mute, star, (1, was)), (star, mute, (0, starred))):
        page.wait_for_selector(star)
        page.click(one)
        is_now(*half)
        page.click(other)
        is_now(1, starred)
        page.keyboard.press("Control+z")
        is_now(*half)
        page.keyboard.press("Control+z")
        is_now(0, was)
        page.keyboard.press("Control+Shift+z")
        is_now(*half)
        page.keyboard.press("Control+Shift+z")
        is_now(1, starred)
        page.keyboard.press("Control+z")
        is_now(*half)
        page.keyboard.press("Control+z")
        is_now(0, was)
    assert not page.errors


def test_undo_after_the_search_for_swearing_on_step_1(page, studio, project, transcript):
    """One mark taken off after «Заглушити мат»: Ctrl+Z brings back that mark, not the time before the search."""
    a = min(c["start_sec"] for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == 2)
    transcript([(a + 1, a + 1.5, "сука"), (a + 3, a + 3.5, "блять"), (a + 5, a + 5.5, "нахуй")])
    open_editor(page, studio)
    pop_click(page, "#edMuteBar button[data-a='mdetect']")
    assert wait_for(page, lambda: len(clip(2)["mutes"]) == 3)
    page.keyboard.press("Escape")
    page.locator("#edTrack .mu[data-k='1']").click(force=True)
    assert wait_for(page, lambda: len(clip(2)["mutes"]) == 2)
    for keys, left in (("Control+z", 3), ("Control+z", 0), ("Control+Shift+z", 3), ("Control+Shift+z", 2)):
        page.keyboard.press(keys)
        assert wait_for(page, lambda: len(clip(2)["mutes"] or []) == left), (keys, left)
    assert not page.errors


def test_topics_are_chosen_on_step_1_and_count_on_step_2(page, studio, project, transcript):
    """The chips under «Делікатні теми»: a topic switched off is neither silenced on step 1 nor reported in «Перевірка»."""
    a = min(c["start_sec"] for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == 2)
    transcript([(a + 1, a + 1.5, "Mierda"), (a + 3, a + 3.5, "cocaína"), (a + 5, a + 5.5, "pistola")], "es")
    open_editor(page, studio)
    pop_click(page, "#edMuteBar button[data-t='weapons']")
    assert page.get_attribute("#edMuteBar button[data-t='weapons']", "aria-pressed") == "false"
    assert page.get_attribute("#edMuteBar button[data-t='war']", "aria-pressed") == "false"
    pop_click(page, "#edMuteBar button[data-a='mdetect']")
    assert wait_for(page, lambda: [m[2] for m in clip(2)["mutes"]] == ["swear", "risky"])
    pop_click(page, "#edMuteBar button[data-a='mrisky']")
    assert page.locator("#edMuteBar .edp-tags").count() == 0  # no topics to choose while they are off
    assert not page.errors


def test_a_changed_clip_asks_for_a_new_score(page, studio, project, transcript, monkeypatch):
    """The score is about the clip as it was: after silencing a word or a new title the card says so, and the new request reads the new clip."""
    import ban_risk
    asked, scores = [], [80, 20, 25]

    def assess(text, title, caption, tags, lang, found, subtitles=""):
        asked.append((text, title))
        s = scores.pop(0)
        return {"score": s, "level": "high" if s > 60 else "low", "label": "Високий" if s > 60 else "Низький", "summary": "", "reasons": [], "advice": ""}
    monkeypatch.setattr(ban_risk, "assess", assess)
    a = kept_start()
    transcript([(a + 0.2, a + 0.6, "Добре"), (a + 3, a + 3.5, "кокаїн")])
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], ban_risk={}, vertical_opts={"frame": "auto", "hook": True, "hook_text": "Було"})
    open_check(page, studio)
    risk = page.locator("#vxRisk")
    risk.locator("[data-a='risk']").click()
    page.wait_for_function("document.querySelector('#vxRisk .vx-dial.high')")
    page.wait_for_timeout(800)  # the saved clip comes back from the server: still the same clip
    assert "Кліп змінено" not in risk.inner_text()

    row(page, 0).locator("button").click()
    page.wait_for_function("document.querySelector('#vxRisk').textContent.includes('Кліп змінено')")
    risk.locator("[data-a='risk']").click()
    page.wait_for_function("document.querySelector('#vxRisk .vx-dial.low')")
    assert "було 80" in risk.inner_text()

    page.click("#vxTabs button[data-t='hook']")
    page.evaluate("Vertical.setTitle('Стало')")
    page.click("#vxTabs button[data-t='post']")
    page.wait_for_function("document.querySelector('#vxRisk').textContent.includes('Кліп змінено')")
    risk.locator("[data-a='risk']").click()  # at once: the title may still be on its way to the server
    page.wait_for_function("document.querySelector('#vxRisk').textContent.includes('було 20')")
    assert asked == [("Добре кокаїн", "Було"), ("Добре [приховано]", "Було"), ("Добре [приховано]", "Стало")]
    page.reload()
    page.wait_for_function("document.querySelector('#vxRisk .vx-dial.low')")
    page.wait_for_timeout(800)
    assert "Кліп змінено" not in risk.inner_text()
    assert not page.errors


def test_text_under_the_app_buttons(page, studio, project):
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], vertical_opts={"frame": "auto", "hook": True, "hook_text": "Заголовок", "hook_full": True, "hook_pos": 4})
    open_check(page, studio)
    page.wait_for_function("document.querySelectorAll('#vxChecks .vx-ck')[1].classList.contains('bad')")
    assert "Текст заходить під кнопки TikTok" in row(page, 1).inner_text()
    row(page, 1).locator("button").click()
    assert page.locator("#vxSafeBar button[data-n='tiktok']").get_attribute("aria-pressed") == "true"
    assert not page.errors


def test_the_post_opens_with_the_arrow_and_is_saved_as_a_file(page, studio, project):
    idx = open_check(page, studio)
    fold = page.locator("#vxPostFold")
    assert page.locator("#vxPostBody").is_hidden() and fold.get_attribute("aria-expanded") == "false"
    fold.click()
    assert page.locator("#edCaption").is_visible() and fold.get_attribute("aria-expanded") == "true"
    page.fill("#edCaption", "Опис, який щойно змінили 🥩")
    with expect_saved(page) as dl:
        page.click("#edPostTxt")  # leaves the field: the file must already have the new text
    text = Path(dl.value.path()).read_text(encoding="utf-8-sig")
    assert clip(idx)["title"] not in text and "Опис, який щойно змінили 🥩" in text
    assert dl.value.suggested_filename.endswith(".txt")
    page.reload()  # remembered open
    page.locator("#editor").wait_for(state="visible")
    assert page.locator("#vxPostFold").get_attribute("aria-expanded") == "true"
    assert not page.errors


def test_the_ai_button_stays_busy_after_leaving_the_tab(page, studio, project, transcript, monkeypatch):
    """Coming back to the tab offered the button again, and a second click spent another request of the free key."""
    import threading

    import ban_risk
    go, asked = threading.Event(), []

    def assess(*a, **k):
        asked.append(1)
        go.wait(15)
        return {"score": 20, "level": "low", "label": "Низький", "summary": "", "reasons": [], "advice": ""}
    monkeypatch.setattr(ban_risk, "assess", assess)
    transcript([(kept_start() + 0.2, kept_start() + 0.6, "Добре")])
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], ban_risk={})
    open_check(page, studio)
    button = page.locator("#vxRisk [data-a='risk']")
    try:
        button.click()
        page.click("#vxTabs button[data-t='hook']")
        page.click("#vxTabs button[data-t='post']")
        assert button.is_disabled() and "ШІ читає" in button.inner_text()
        assert wait_for(page, lambda: asked == [1])
    finally:
        go.set()
    page.wait_for_function("document.querySelector('#vxRisk .vx-dial.low')")
    assert button.is_enabled() and asked == [1] and not page.errors
