"""Helper translation of a foreign video: titles come by themselves, the spoken line is marked, the file stays clean."""
import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

import translation  # noqa: E402
from backend import server  # noqa: E402
from tests.e2e.test_ui import open_editor  # noqa: E402

SEGS = [{"start": 30.0 + i * 2, "end": 32.0 + i * 2, "text": f"Spoken line number {i} of this clip"} for i in range(10)]


@pytest.fixture
def foreign(studio, project, monkeypatch):
    _, words, _ = server.load_transcript_cache("x")
    monkeypatch.setattr(server, "load_transcript_cache", lambda p, **kw: (SEGS, words, "en"))
    server._translation_path(project).unlink(missing_ok=True)
    asked = []

    def fake(items, lang, what, client=None):
        asked.append(list(items))
        return [f"Українською: {t}" for t in items]

    monkeypatch.setattr(translation, "translate_texts", fake)
    yield asked
    server._translation_path(project).unlink(missing_ok=True)


def test_titles_are_translated_once_by_themselves(page, studio, foreign):
    open_editor(page, studio)
    expect(page.locator("#edTr")).to_contain_text("Українською: Найкращий момент")
    expect(page.locator(".ed-rtu")).to_have_count(4)
    open_editor(page, studio)
    expect(page.locator("#edTr")).to_contain_text("Українською: Найкращий момент")
    assert len(foreign) == 1 and len(foreign[0]) == 4  # one request for all, none on the second opening
    assert page.errors == []


def test_limit_is_a_calm_line_next_to_the_button(page, studio, foreign, monkeypatch):
    def limit(*a, **k):
        raise translation.TranslationError(translation.QUOTA_MESSAGE)
    monkeypatch.setattr(translation, "translate_texts", limit)
    open_editor(page, studio)
    expect(page.locator("#edTr")).to_contain_text("Ліміт безкоштовного ключа")
    expect(page.locator("#edTrTitles")).to_be_enabled()
    expect(page.locator("#toast.show")).to_have_count(0)


def test_line_is_marked_kept_in_sight_and_shown_over_the_video(page, studio, foreign):
    page.set_viewport_size({"width": 1280, "height": 620})
    open_editor(page, studio)
    expect(page.locator("#edTr")).to_contain_text("Українською")
    page.click("#edTrLines")
    rows = page.locator(".ed-trl")
    expect(rows).to_have_count(10)
    a, b = rows.nth(0).locator(".ed-tro").bounding_box(), rows.nth(0).locator(".ed-tru").bounding_box()
    assert b["x"] >= a["x"] + a["width"] and abs(a["y"] - b["y"]) < 4  # side by side
    over = page.locator("#edTrOver")
    expect(over).to_be_hidden()
    page.check("#edTrShow")
    page.evaluate("document.getElementById('edTabText').scrollTop = 0")
    page.evaluate("() => { const v = document.getElementById('edVideo'); v.muted = true; v.currentTime = 46.2; return v.play(); }")
    expect(rows.nth(8)).to_have_class("ed-trl now")
    expect(over).to_contain_text("Українською: Spoken line number 8")
    assert page.evaluate("""() => { const p = document.getElementById('edTabText').getBoundingClientRect();
        const r = document.querySelector('.ed-trl.now').getBoundingClientRect(); return r.top >= p.top - 1 && r.bottom <= p.bottom + 1; }""")
    page.evaluate("document.getElementById('edVideo').pause()")
    before = len(foreign)
    page.click("#edTrLines")  # «↻ Перекласти ще раз» asks again although a translation is saved
    expect(page.locator("#edTrLines")).to_have_text("↻ Перекласти ще раз")
    assert len(foreign) == before + 1
    page.uncheck("#edTrShow")
    expect(over).to_be_hidden()
    assert page.errors == []
