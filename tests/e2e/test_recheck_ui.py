"""Step 3 «Доперевірка» in the browser: start screen, search, finds, edges, answers, «Повернути»."""
import pytest

from backend import db, recheck, recheck_routes

from .conftest import PROJECT_ID, VIDEO_SEC, _words
from .test_ui import open_editor

SPANS = [(105.0, 117.0), (51.0, 59.5)]  # between the clips of conftest.CLIPS


@pytest.fixture
def gemini(project, monkeypatch):
    """Gemini «finds» two moments; answer["raise"] makes it fail."""
    segs = [{"start": float(t), "end": float(t + 5), "text": "Розмова про те, що було насправді, і чому саме так. " * 2} for t in range(0, int(VIDEO_SEC) - 5, 5)]
    monkeypatch.setattr(recheck, "load_transcript_cache", lambda *a, **k: (segs, _words(), "uk"))
    monkeypatch.setattr(recheck_routes, "load_transcript_cache", lambda *a, **k: (segs, _words(), "uk"))
    monkeypatch.setattr(recheck, "MIN_FREE_SEC", 5.0)
    answer = {"raise": None}

    def fake(**kw):
        if answer["raise"]:
            raise answer["raise"]
        return [{"start": a, "end": b, "score": s, "title": t, "reason": "Сильний початок."} for (a, b), (t, s) in
                zip(SPANS, (("Найсильніше", 91), ("Слабше", 74)))]

    monkeypatch.setattr(recheck, "analyze_and_find_clips", fake)
    monkeypatch.setattr(recheck, "refine_clips", lambda clips, *a, **k: clips)  # the refiner has its own tests
    return answer


def _step3(page, studio):
    open_editor(page, studio)
    page.click("#edMode [data-m=rc]")
    page.locator("#edRc").wait_for()


def _found(page, studio):
    _step3(page, studio)
    page.click("#rcGo")
    page.wait_for_function("Recheck.state().n === 2")
    page.wait_for_function("document.querySelectorAll('#rcWords .in span').length > 0")


def test_start_screen_then_finds(page, studio, gemini):
    _step3(page, studio)
    assert page.inner_text("#rcStartT") == "Перевірити, чи нічого не пропустив?"
    assert page.inner_text("#edStep3") == "ще не шукав"
    assert page.locator("#rcBar i").count() == 4 and page.locator(".ed-strip").is_hidden()
    assert page.evaluate("location.hash").find("s=3") > 0
    page.click("#rcGo")
    page.wait_for_function("Recheck.state().n === 2")
    assert page.inner_text("#edStep3") == "2 знахідки" and page.inner_text("#rcCount") == "2"
    assert page.inner_text("#rcTitle") == "Найсильніше"
    assert sorted(page.locator("#rcPins button").all_inner_texts()) == ["1", "2"]
    page.click('#rcPins [data-i="1"]')
    assert page.inner_text("#rcTitle") == "Слабше" and page.locator('.rc-card[aria-current="true"] em').inner_text() == "2"
    page.reload()  # F5 comes back to step 3 with the same finds
    page.wait_for_function("Recheck.state().shown && Recheck.state().n === 2")
    assert page.errors == []


def test_take_goes_to_work_and_undo_brings_it_back(page, studio, gemini):
    _found(page, studio)
    page.keyboard.press("y")
    page.wait_for_function("Recheck.state().n === 1")
    page.wait_for_function("document.getElementById('edStep2').textContent === 'в роботі 1'")
    assert len(db.get_candidate_clips(PROJECT_ID)) == 5
    page.keyboard.press("Control+z")
    page.wait_for_function("Recheck.state().n === 2")
    assert len(db.get_candidate_clips(PROJECT_ID)) == 4 and page.inner_text("#rcTitle") == "Найсильніше"
    page.click("#rcTake")
    page.wait_for_function("Recheck.state().n === 1")
    page.click("#rcDrop")
    page.wait_for_function("Recheck.state().n === 0")
    page.wait_for_function("document.getElementById('rcStartT').textContent === 'Усе розібрано'")
    page.click("#edMode [data-m=table]")
    page.click('#edShelves [data-f="keep"]')
    assert "Найсильніше" in page.inner_text("#edList")
    page.locator("#edList .ed-row").first.click()
    assert page.inner_text("#edClipTitle") == "Найсильніше"
    assert page.errors == []


def test_edges_are_dragged_and_go_into_the_clip(page, studio, gemini):
    _found(page, studio)
    before = page.evaluate("Recheck.state().find.end_sec")
    b = page.locator('.rc-sel [data-h="end"]').bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + 20
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 60, y, steps=6)
    page.mouse.up()
    now = page.evaluate("Recheck.state().find.end_sec")
    assert now < before - 0.5
    page.click("#rcTake")  # at once: the clip still gets the new edge
    page.wait_for_function("Recheck.state().n === 1")
    clip = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["title"] == "Найсильніше")
    assert abs(clip["end_sec"] - now) < 0.02


def test_player_stays_inside_the_find(page, studio, gemini):
    _found(page, studio)
    f = page.evaluate("Recheck.state().find")
    page.wait_for_function("t => Math.abs(document.getElementById('rcVideo').currentTime - t) < 0.3", arg=f["start_sec"])
    page.keyboard.press("ArrowRight")
    page.wait_for_function("t => Math.abs(document.getElementById('rcVideo').currentTime - t) < 0.3", arg=f["start_sec"] + 2)
    page.keyboard.press(" ")
    page.wait_for_function("!document.getElementById('rcVideo').paused")
    page.click("#edMode [data-m=table]")
    assert page.evaluate("document.getElementById('rcVideo').paused")  # never plays behind another step


def test_limit_is_shown_in_words_and_can_be_retried(page, studio, gemini):
    from ai_selector import GeminiQuotaError
    gemini["raise"] = GeminiQuotaError("Безкоштовний ліміт Gemini на сьогодні вичерпано.", daily=True)
    _step3(page, studio)
    page.click("#rcGo")
    page.wait_for_function("document.getElementById('rcStartT').textContent === 'Не вийшло перевірити'")
    assert "ліміт" in page.inner_text("#rcStartP")
    gemini["raise"] = None
    page.click("#rcGo")
    page.wait_for_function("Recheck.state().n === 2")


@pytest.mark.parametrize("w,h", [(1920, 1080), (1440, 900), (1280, 760), (1180, 760), (1110, 700), (1366, 640), (1000, 760), (390, 844)])
def test_nothing_is_cut_off(page, studio, spanish, w, h):
    page.set_viewport_size({"width": w, "height": h})
    _found(page, studio)
    page.wait_for_function("document.getElementById('rcTr').textContent.includes('Укр')")
    d = page.evaluate("""() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
      const main = document.querySelector('.ed-main'), st = r('.rc-stage'), tr = r('#rcTrack'), take = r('#rcTake'), open = r('#rcOpen'), title = r('#rcTitle'), v = r('#rcScreen');
      const rail = document.querySelector('.ed-rail'), sp = document.querySelector('#rcSpeed'), last = r('#edMode [data-m=rc]');
      return { rail: rail.scrollHeight - rail.clientHeight, speed: sp.scrollWidth - sp.clientWidth, tab: innerWidth - last.right, wide: document.documentElement.scrollWidth - innerWidth, mainWide: main.scrollWidth - main.clientWidth,
        track: st.bottom - tr.bottom, take: st.right - take.right, open: st.right - open.right, title: title.width, video: v.height, overlap: r('.rc-cols').top - r('.rc-line').bottom,
        over: ['.rc-stage'].map((s) => { const e = document.querySelector(s); return e.scrollHeight - e.clientHeight; }) }; }""")
    assert d["rail"] <= 0 and d["speed"] <= 0 and d["tab"] >= 0, d  # three steps fit
    assert d["wide"] <= 0 and d["mainWide"] <= 0, d
    assert d["open"] >= 0 and d["title"] >= 80, d
    assert d["track"] >= 0 and d["take"] >= 0 and d["video"] >= 130 and d["overlap"] >= 0 and max(d["over"]) <= 0, d


def test_a_very_long_word_does_not_widen_the_text(page, studio, gemini):
    _found(page, studio)
    wide = page.evaluate("""() => { const box = document.querySelector('.rc-words'); box.textContent = 'Є' + 'с'.repeat(80);
      return box.scrollWidth - box.clientWidth; }""")
    assert wide <= 0


@pytest.fixture
def spanish(gemini, monkeypatch):
    """The video is in Spanish; `calls` = requests for a translation, calls.fail makes them fail."""
    import translation
    from backend import server

    class Calls(list):
        fail = False
    calls = Calls()
    segs = [{"start": float(t), "end": float(t + 5), "text": f"Frase {t}"} for t in range(0, int(VIDEO_SEC) - 5, 5)]
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: (segs, _words(), "es"))

    def fake(items, lang, what, client=None):
        if calls.fail:
            raise translation.TranslationError("Ліміт безкоштовного ключа вичерпано.")
        calls.append(list(items))
        return [f"Укр {t}" for t in items]
    monkeypatch.setattr(translation, "translate_texts", fake)
    server._translation_path(PROJECT_ID).unlink(missing_ok=True)
    yield calls
    server._translation_path(PROJECT_ID).unlink(missing_ok=True)


def test_foreign_titles_come_by_themselves_and_the_text_by_a_button(page, studio, spanish):
    _found(page, studio)
    page.wait_for_function("document.getElementById('rcTr').textContent.includes('Укр Найсильніше')")
    assert page.locator(".rc-card i").all_inner_texts() == ["Укр Найсильніше", "Укр Слабше"]
    assert page.locator("#rcWords em").count() == 0 and page.inner_text("#rcTrText") == "🌐 Переклад тексту українською"
    n = len(spanish)
    page.click('#rcPins [data-i="1"]')
    assert "Укр Слабше" in page.inner_text("#rcTr") and len(spanish) == n
    page.click("#rcTrText")
    page.wait_for_function("document.querySelector('#rcWords .in').textContent.includes('Укр Frase 55')")
    assert len(spanish) == n + 1
    page.click("#rcTrText")  # the same button hides it and brings it back without a new request
    assert page.locator("#rcWords em").count() == 0
    page.click("#rcTrText")
    assert page.locator("#rcWords em").count() > 0 and len(spanish) == n + 1
    page.click("#rcOpen")  # the hint goes along to step 1
    page.wait_for_function("document.getElementById('edTr').textContent.includes('Укр Слабше')")
    assert page.locator("#edTrText .ed-tru").count() > 0
    assert page.errors == []


def test_the_text_panel_is_dragged_and_remembered(page, studio, spanish):
    page.set_viewport_size({"width": 1600, "height": 900})
    _found(page, studio)
    page.wait_for_function("document.getElementById('rcTr').textContent.includes('Укр')")
    page.click("#rcTrText")
    page.wait_for_function("document.querySelectorAll('#rcWords em').length > 0")
    width = lambda: page.locator(".rc-text").bounding_box()["width"]  # noqa: E731

    def drag(dx):
        b = page.locator("#rcResize").bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y, steps=6)
        page.mouse.up()
    w0 = width()
    gap = page.evaluate("[...['.rc-stage', '.rc-text', '#rcResize']].map(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.right]; })")
    assert gap[0][1] <= (gap[2][0] + gap[2][1]) / 2 <= gap[1][0]
    drag(-160)
    assert abs(width() - w0 - 160) < 4
    page.wait_for_function("(() => { const c = document.querySelector('#rcTrack canvas'); return Math.abs(c.width - c.clientWidth * devicePixelRatio) < 2; })()")  # the wave is drawn anew, not stretched
    side = page.evaluate("(() => { const l = document.querySelector('#rcWords .in .ln'), a = l.children[0].getBoundingClientRect(), b = l.children[1].getBoundingClientRect(); return b.left >= a.right; })()")
    assert side  # wide enough: Ukrainian stands beside the line
    page.reload()
    page.wait_for_function("Recheck.state().shown && Recheck.state().n === 2")
    assert abs(width() - w0 - 160) < 4
    for dx in (-20, -20, -20, -2000, 2000):  # step by step and to the extremes: nothing spills out
        drag(dx)
        over = page.evaluate("[...document.querySelectorAll('.rc-stage button, .rc-text button')].filter(e => e.offsetParent && e.getBoundingClientRect().right > e.closest('.ed-panel').getBoundingClientRect().right + 1).map(e => e.id)")
        assert over == [] and page.locator(".rc-stage").bounding_box()["width"] >= 448, dx
    page.locator("#rcResize").dblclick()
    assert abs(width() - w0) < 2
    assert page.errors == []


def test_ukrainian_video_has_no_translation(page, studio, gemini):
    _found(page, studio)
    assert page.locator("#rcTrBar").is_hidden() and page.locator("#rcTr").is_hidden()


def test_no_translation_is_a_calm_line_with_a_button(page, studio, spanish):
    spanish.fail = True
    _found(page, studio)
    page.wait_for_function("document.getElementById('rcTr').textContent.includes('Ліміт')")
    assert page.locator("#edToast.err.on").count() == 0
    spanish.fail = False
    page.click("#rcTr button")
    page.wait_for_function("document.getElementById('rcTr').textContent.includes('Укр Найсильніше')")


def test_status_menu_is_the_one_of_step_1(page, studio, gemini):
    _found(page, studio)
    page.click("#rcStatus")
    menu = page.locator("#edStatusMenu")
    assert menu.locator("button:visible b").all_inner_texts() == ["Нове", "В роботі", "Виконано", "Не беру"]
    page.keyboard.press("Escape")
    assert menu.is_hidden()
    page.locator('.rc-card[data-i="1"]').click(button="right")  # another card: it opens and the menu is about it
    assert page.inner_text("#rcTitle") == "Слабше"
    menu.locator('[data-s="done"]').first.click()
    page.wait_for_function("Recheck.state().n === 1")
    assert next(c for c in db.get_candidate_clips(PROJECT_ID) if c["title"] == "Слабше")["review_status"] == "done"
    page.click("#rcStatus")
    menu.locator('button[data-s="drop"]').click()
    page.wait_for_function("Recheck.state().n === 0")
    assert len(db.get_candidate_clips(PROJECT_ID)) == 5
    page.click("#edMode [data-m=table]")  # on step 1 the menu is about the clip again
    page.click("#edStatusT")
    menu.locator('button[data-s="keep"]').click()
    page.wait_for_function("document.getElementById('edStep2').textContent === 'в роботі 1'")
    assert page.errors == []


def test_a_find_opens_on_the_table_and_comes_back(page, studio, gemini):
    _found(page, studio)
    page.click("#rcOpen")
    page.wait_for_function("document.getElementById('edClipTitle').textContent === 'Найсильніше'")
    assert page.locator("#edRc").is_hidden() and page.locator("#edStatusT .ed-sbtn-l").inner_text() == "Нове"
    page.click("#edToast .ed-toast-undo")
    page.wait_for_function("Recheck.state().shown && Recheck.state().n === 2")
    assert len(db.get_candidate_clips(PROJECT_ID)) == 4
    page.click("#rcTake")
    page.wait_for_function("Recheck.state().n === 1")
    page.click("#edToast >> text=Відкрити")
    page.wait_for_function("document.getElementById('edClipTitle').textContent === 'Найсильніше'")
    assert page.locator("#edStatusT .ed-sbtn-l").inner_text() == "В роботі"
    assert page.errors == []
