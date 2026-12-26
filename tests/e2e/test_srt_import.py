"""tests/e2e/test_srt_import.py — step 2, «Слова»: own SRT replaces the clip text through the dialog, Ctrl+Z brings it back."""
import json
import time
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab

SRT = b"1\n00:00:00,000 --> 00:00:03,000\nPrivet, ce moi tekst!\n\n2\n00:00:03,000 --> 00:00:06,000\nDruhyi ryadok tut\n"


def test_srt_upload_dialog_replaces_text(page, studio, project, tmp_path):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    before = page.locator("#vxWords").inner_text()
    f = tmp_path / "my.srt"
    f.write_bytes(SRT)
    page.set_input_files("#vxSrtFile", str(f))
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert "my.srt" in page.inner_text("#vxSrtTitle")
    assert "Знайдено 2" in page.inner_text("#vxSrtSum")
    page.click("#vxSrtOk")
    page.wait_for_selector("#vxSrtModal", state="hidden")
    after = page.locator("#vxWords").inner_text()
    assert "Privet," in after and after != before


def test_srt_upload_garbage_file_cannot_be_applied(page, studio, project, tmp_path):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    f = tmp_path / "bad.srt"
    f.write_text("hello", encoding="utf-8")
    page.set_input_files("#vxSrtFile", str(f))
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert page.locator("#vxSrtOk").is_disabled()


def _open_words(page, studio):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")


def test_clean_subtitles_shows_dialog_applies_and_ctrl_z_undoes(page, studio, project):
    """«Почистити субтитри»: Gemini's answer (mocked) goes through «Було → Буде»; one Ctrl+Z brings the text back.
    Words come with `raw` (as on clips with starred swear words), the case where undo once left the new text on screen."""
    def with_raw(route):
        r = route.fetch()
        data = r.json()
        for w in data.get("words", []):
            w.setdefault("raw", w["word"])
        route.fulfill(response=r, body=json.dumps(data))
    page.route("**/vertical-plan**", with_raw)
    _open_words(page, studio)
    seen = {}

    def handle(route):
        body = route.request.post_data_json
        seen["words"] = body["words"]
        w0 = body["words"][0]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "next": {w0["id"]: "Чистозвук"}, "rows": [{"t": w0["start"], "was": w0["word"], "now": "Чистозвук"}],
            "changed": 1, "model": "fake", "words": len(body["words"])}))
    page.route("**/clean-subtitles", handle)
    before = page.locator("#vxWords").inner_text()
    page.click("#vxClean")
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert "за звуком" in page.inner_text("#vxSrtTitle")
    assert "Чистозвук" in page.inner_text("#vxSrtRows")
    assert seen["words"] and all({"id", "start", "end", "word"} <= set(w) for w in seen["words"])
    page.click("#vxSrtOk")
    page.wait_for_selector("#vxSrtModal", state="hidden")
    assert "Чистозвук" in page.locator("#vxWords").inner_text()
    page.wait_for_timeout(700)   # the change is saved on the server, as when the author looks at it first
    page.unroute("**/vertical-plan**")

    def slow_plan(route):   # a real video: the plan takes seconds, the answer comes after the delayed save
        r = route.fetch()
        time.sleep(1.2)
        route.fulfill(response=r)
    page.route("**/vertical-plan**", slow_plan)
    # the plan reloaded after Ctrl+Z must not bring the cleaned text back (it was asked before the save went out)
    with page.expect_response("**/vertical-plan**", timeout=10000):
        page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    page.unroute("**/vertical-plan**")
    assert page.locator("#vxWords").inner_text() == before
    # Ctrl+Y brings the cleaned text back the same way
    page.keyboard.press("Control+y")
    page.wait_for_function("document.getElementById('vxWords').innerText.includes('Чистозвук')", timeout=5000)
    page.wait_for_timeout(1500)
    assert "Чистозвук" in page.locator("#vxWords").inner_text()


def test_clean_subtitles_error_is_shown_and_nothing_changes(page, studio, project):
    _open_words(page, studio)
    page.route("**/clean-subtitles", lambda r: r.fulfill(status=503, content_type="application/json",
                                                         body=json.dumps({"detail": "Ліміт безкоштовного ключа Gemini"})))
    before = page.locator("#vxWords").inner_text()
    page.click("#vxClean")
    page.wait_for_function("document.getElementById('vxCleanNote').innerText.includes('Ліміт')")
    assert page.locator("#vxSrtModal").is_hidden()
    assert page.locator("#vxWords").inner_text() == before


def test_clean_subtitles_closed_without_replace_can_be_reopened(page, studio, project):
    """Closing «Було → Буде» keeps Gemini's answer: «Правки Gemini» opens it again without a new request."""
    _open_words(page, studio)
    calls = []

    def handle(route):
        body = route.request.post_data_json
        calls.append(1)
        w0 = body["words"][0]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "next": {w0["id"]: "Чистозвук"}, "rows": [{"t": w0["start"], "was": w0["word"], "now": "Чистозвук"}],
            "changed": 1, "model": "fake", "words": len(body["words"])}))
    page.route("**/clean-subtitles", handle)
    assert page.locator("#vxCleanAgain").is_hidden()
    page.click("#vxClean")
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    page.click("#vxSrtX")
    page.wait_for_selector("#vxSrtModal", state="hidden")
    assert page.locator("#vxCleanAgain").is_visible() and "Правки Gemini (1)" in page.inner_text("#vxCleanAgain")
    page.click("#vxCleanAgain")
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert "Чистозвук" in page.inner_text("#vxSrtRows") and len(calls) == 1
    page.click("#vxSrtOk")
    page.wait_for_selector("#vxSrtModal", state="hidden")
    assert "Чистозвук" in page.locator("#vxWords").inner_text()
    assert page.locator("#vxCleanAgain").is_hidden()   # applied: nothing left to reopen


def test_clean_subtitles_slow_and_failed_answers_are_told_honestly(page, studio, project):
    """A long wait is named, a failure offers «Спробувати ще раз» on the same button, and the retry works."""
    _open_words(page, studio)
    page.evaluate("""() => {
      const real = window.fetch; window.__n = 0;
      window.fetch = (u, o) => !String(u).includes('clean-subtitles') ? real(u, o) : new Promise((ok) => {
        window.__n += 1;
        window.__answer = (status, body) => ok(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));
      });
      const now = Date.now.bind(Date); window.__skip = 0; Date.now = () => now() + window.__skip;
    }""")
    note = lambda text: page.wait_for_function("(t) => document.getElementById('vxCleanNote').innerText.includes(t)", arg=text, timeout=5000)
    page.click("#vxClean")
    note("слухає кліп")
    page.evaluate("window.__skip = 20000")
    note("Довше, ніж зазвичай")
    page.evaluate("window.__answer(503, { detail: 'Gemini не відповів вчасно.' })")
    note("не відповів вчасно")
    assert page.locator("#vxCleanNote.bad").count() == 1
    assert "Спробувати ще раз" in page.inner_text("#vxClean") and page.locator("#vxClean").is_enabled()
    page.click("#vxClean")
    note("слухає кліп")
    page.evaluate("window.__answer(200, { next: {}, rows: [], changed: 0, words: 3, model: 'fake' })")
    note("не знайшов, що виправити")
    assert "Почистити субтитри" in page.inner_text("#vxClean") and page.evaluate("window.__n") == 2
