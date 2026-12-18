"""
tests/e2e/test_loading_hints.py — step 1 shows when the studio is waiting: a chip in the corner of the video while
the browser waits for the file (or the light 4K copy is being made), and a thin line on the timeline while text loads.
"""
from .test_ui import open_editor


def test_chip_shows_while_video_waits_and_hides_after(page, studio, project):
    open_editor(page, studio)
    chip = page.locator("#edChip")
    page.wait_for_timeout(1500)  # the real video finishes its own loading events first
    page.evaluate("document.getElementById('edVideo').dispatchEvent(new Event('waiting'))")
    page.wait_for_function("!document.getElementById('edChip').hidden", timeout=3000)
    assert "вантажиться" in chip.inner_text()
    page.evaluate("document.getElementById('edVideo').dispatchEvent(new Event('playing'))")
    page.wait_for_function("document.getElementById('edChip').hidden", timeout=3000)


def test_short_wait_does_not_flash(page, studio, project):
    open_editor(page, studio)
    page.evaluate("(() => { const v = document.getElementById('edVideo'); v.dispatchEvent(new Event('seeking')); v.dispatchEvent(new Event('seeked')); })()")
    page.wait_for_timeout(600)
    assert page.locator("#edChip").is_hidden()


def test_timeline_line_while_text_loads(page, studio, project):
    page.add_init_script("""
      window.__sawLoading = false;
      new MutationObserver(() => {
        const t = document.getElementById('edTrack');
        if (t && t.classList.contains('loading')) window.__sawLoading = true;
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ['class'] });
    """)
    page.reload()
    open_editor(page, studio)
    page.wait_for_function("!document.getElementById('edTrack').classList.contains('loading')", timeout=8000)
    assert page.evaluate("window.__sawLoading")


def test_step2_search_shows_spinner_class_while_busy(page, studio, project):
    page.add_init_script("""
      window.__sawRun = false;
      new MutationObserver(() => {
        const b = document.getElementById('vxBusy');
        if (b && b.classList.contains('run')) window.__sawRun = true;
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ['class'] });
    """)
    page.reload()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("window.__sawRun", timeout=20000)
    page.wait_for_function("!document.getElementById('vxBusy').classList.contains('run')", timeout=60000)
