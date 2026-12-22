"""
tests/e2e/test_loading_hints.py — step 1 shows when the studio is waiting: a chip in the corner of the video while
the browser waits for the file (or the light 4K copy is being made), and a thin line on the timeline while text loads.
"""
import re

from .test_ui import PROJECT_ID, keep_first_clip, open_editor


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


def test_clip_pictures_do_not_hold_up_the_video(page, studio, project):
    """A long 4K video: dozens of slow clip pictures took all six connections, the video waited for them ~50 s."""
    held, asked = [], []

    def many_clips(route):
        res = route.fetch()
        data = res.json()
        base = data["clips"][0]
        data["clips"] = [{**base, "clip_index": 100 + i if i else base["clip_index"], "title": f"Кліп {i}"} for i in range(40)]
        route.fulfill(response=res, json=data)

    def slow_picture(route):
        asked.append(route.request.url)
        held.append(route)

    page.route(re.compile(rf"/api/projects/{PROJECT_ID}$"), many_clips)
    page.route(re.compile(r"/clips/\d+/thumbnail"), slow_picture)
    open_editor(page, studio)
    page.wait_for_timeout(1500)
    assert page.locator("#edList .ed-row").count() == 40
    assert len(asked) == 2, f"{len(asked)} pictures were asked for at once"
    for r in held[:2]:
        r.fulfill(status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>')
    page.wait_for_timeout(500)
    assert len(asked) == 4, "the next two pictures start when the first two are ready"
    assert page.locator("#edList img[src]").count() == 2


def shown(page, selector, pseudo=""):
    return page.evaluate("([s, p]) => { const c = getComputedStyle(document.querySelector(s), p || null); return { opacity: c.opacity, font: c.fontSize, spin: c.animationName }; }",
                         [selector, pseudo])


def test_spinner_stands_in_place_of_play_while_the_video_loads(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.wait_for_timeout(1500)
    for button, big in (("#edPlay", ".ed-bigplay"), ("#vxPlay", "#vxBigPlay")):
        if button == "#vxPlay":
            page.click("#edMode button[data-m='vx']")
            page.wait_for_function("document.getElementById('vxBusy').hidden && !document.querySelector('#editor.vx-loading')", timeout=60000)
            page.wait_for_timeout(500)
        assert shown(page, button)["font"] != "0px"
        page.evaluate("document.getElementById('edVideo').dispatchEvent(new Event('waiting'))")
        page.wait_for_selector("#editor.vid-loading")
        for s in (button, big):
            assert shown(page, s)["font"] == "0px", f"▶ is still seen in {s}"
            assert shown(page, s, "::before")["spin"] == "ed-spin"
        page.evaluate("document.getElementById('edVideo').dispatchEvent(new Event('error'))")  # a broken file must not spin forever
        page.wait_for_selector("#editor:not(.vid-loading)")


def test_no_play_under_the_face_search(page, studio, project):
    held = []
    page.route(re.compile(r"/vertical-plan"), lambda r: held.append(r))
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_selector("#editor.vx-loading")
    page.wait_for_function("getComputedStyle(document.getElementById('vxBigPlay')).opacity === '0'")
    assert shown(page, "#vxPlay")["font"] == "0px"
    assert "щоб людина завжди була в кадрі" in page.locator("#vxBusy").inner_text()
    assert shown(page, "#vxBusy", "::after")["spin"] == "q-busy"  # the line at the bottom stays: Artur likes it
    for r in held:
        r.continue_()
    page.unroute(re.compile(r"/vertical-plan"))
    page.wait_for_function("document.getElementById('vxBusy').hidden && !document.querySelector('#editor.vx-loading')", timeout=60000)
    assert shown(page, "#vxPlay")["font"] != "0px"
    assert page.errors == []
