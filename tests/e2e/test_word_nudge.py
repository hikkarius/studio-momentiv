"""Alt + ← / →: the edge of the clip nearer to the playhead moves by one word."""
from .conftest import PROJECT_ID  # noqa: F401
from .test_ui import clip, open_editor, wait_for


def _at(page, t):
    page.evaluate("t => { document.getElementById('edVideo').currentTime = t }", t)
    page.wait_for_timeout(150)


def _edges():
    c = clip(2)
    return c["start_sec"], c["end_sec"]


def test_alt_arrows_move_the_nearer_edge_by_a_word(page, studio, project):
    open_editor(page, studio)  # clip №2: 30–50 s, a word every 0.5 s
    page.wait_for_function("document.querySelectorAll('#edWords .ed-w').length > 0")
    url = page.url
    _at(page, 31)
    page.keyboard.press("Alt+ArrowLeft")
    assert wait_for(page, lambda: 29.3 <= _edges()[0] <= 29.6) and _edges()[1] == 50.0
    page.keyboard.press("Alt+ArrowLeft")  # the playhead went along: the same edge again
    assert wait_for(page, lambda: 28.8 <= _edges()[0] <= 29.1)
    page.keyboard.press("Alt+ArrowRight")
    assert wait_for(page, lambda: 29.3 <= _edges()[0] <= 29.6)
    start = _edges()[0]

    _at(page, 48)
    page.keyboard.press("Alt+ArrowRight")
    page.keyboard.press("Alt+ArrowRight")
    assert wait_for(page, lambda: 50.8 <= _edges()[1] <= 51.1) and _edges()[0] == start
    assert page.evaluate("document.getElementById('edVideo').currentTime") > 48.5  # Space now plays the last words
    page.keyboard.press("Control+KeyZ")
    assert wait_for(page, lambda: 50.3 <= _edges()[1] <= 50.6)
    assert page.url == url and page.locator("#editor").is_visible()  # Alt + ← is not «back» here


def test_alt_arrows_step_over_a_deleted_piece_and_leave_typing_alone(page, studio, project):
    open_editor(page, studio)
    page.wait_for_function("document.querySelectorAll('#edWords .ed-w').length > 0")
    before = _edges()
    page.click("#edClipTitle")
    page.keyboard.press("Alt+ArrowRight")
    page.keyboard.press("Escape")
    page.wait_for_timeout(700)
    assert _edges() == before
    page.evaluate("document.activeElement.blur()")
    _at(page, 47)
    page.keyboard.press("s")
    assert wait_for(page, lambda: len(clip(2)["splits"]) == 1)
    cut = clip(2)["splits"][0]
    page.evaluate("""t => { const T = document.getElementById('edTrack').getBoundingClientRect(), s = Editor.state();
        const p = h => document.querySelector(`#edTrack .hd[data-h=${h}]`).offsetLeft + (h === 'start' ? 2 : 12);
        window.__x = T.x + p('start') + (t - s.start) / (s.end - s.start) * (p('end') - p('start')); window.__y = T.y + 118; }""", 48.5)
    page.mouse.click(page.evaluate("window.__x"), page.evaluate("window.__y"))
    page.keyboard.press("Delete")
    assert wait_for(page, lambda: clip(2)["removed"] == [[cut, 50.0]] or clip(2)["end_sec"] < 48)
    page.wait_for_timeout(300)
    _at(page, 46)
    end = _edges()[1]
    page.keyboard.press("Alt+ArrowLeft")
    assert wait_for(page, lambda: _edges()[1] < min(end, cut) - 0.1)
