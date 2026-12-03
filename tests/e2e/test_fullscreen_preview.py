"""
tests/e2e/test_fullscreen_preview.py — «на повну» for the vertical clip: ⛶ on the phone or the F key opens the frame
alone on black; Esc, F, ✕ or a click on the backdrop leaves; Space plays; the track seeks.
"""
import streamer
from tests.e2e.conftest import drop_stream_file
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab

from .test_step2_layout import open_step2


def fs_on(page):
    return page.evaluate("document.querySelector('.vx-screen').classList.contains('fs')")


def test_fullscreen_opens_and_closes(page, studio, project):
    open_step2(page, studio)
    assert not fs_on(page)
    page.hover("#vxPhone")
    page.click("#vxFsBtn")
    assert fs_on(page)
    box = page.locator("#vxPhone").bounding_box()
    vp = page.viewport_size
    assert vp["height"] * 0.8 <= box["height"] <= vp["height"] * 0.9, (box, vp)  # the frame keeps a margin
    # the track seeks inside the clip
    trk = page.locator("#vxFsTrk").bounding_box()
    page.mouse.click(trk["x"] + trk["width"] * 0.5, trk["y"] + trk["height"] / 2)
    page.wait_for_function("parseFloat(document.getElementById('vxFsFill').style.width) > 30")
    # Space plays / pauses, Esc leaves
    page.keyboard.press("Space")
    page.keyboard.press("Space")
    page.keyboard.press("Escape")
    assert not fs_on(page)
    page.keyboard.press("f")
    assert fs_on(page)
    page.click("#vxFsClose")
    assert not fs_on(page)
    assert not page.errors


def test_fullscreen_keeps_9x16_on_any_window(page, studio, project):
    open_step2(page, studio)
    for w, h in [(1920, 1080), (2560, 1080), (2560, 1440), (1366, 768), (800, 1200), (500, 900), (2000, 1086)]:
        page.set_viewport_size({"width": w, "height": h})
        if not fs_on(page):
            page.hover("#vxPhone")
            page.click("#vxFsBtn")
        assert fs_on(page)
        page.wait_for_timeout(100)
        box = page.locator("#vxPhone").bounding_box()
        ctl = page.locator(".vx-screen.fs .vx-fsctl").bounding_box()
        assert abs(box["width"] / box["height"] - 9 / 16) < 0.01 * 9 / 16, (w, h, box)
        assert box["x"] >= -1 and box["y"] >= -1, (w, h, box)
        assert box["x"] + box["width"] <= w + 1 and box["y"] + box["height"] <= h + 1, (w, h, box)
        assert ctl["y"] >= box["y"] + box["height"] - 1, (w, h, box, ctl)  # the bar is under the picture, never over it
        assert ctl["y"] + ctl["height"] <= h + 1 and ctl["x"] >= -1 and ctl["x"] + ctl["width"] <= w + 1, (w, h, ctl)
        assert h * 0.78 <= box["height"] <= h * 0.9, (w, h, box)
        if (w, h) == (2000, 1086):
            page.screenshot(path="backups/fs-margins.png")
        page.keyboard.press("Escape")
        assert not fs_on(page)
    assert not page.errors


def test_fullscreen_in_stream_mode(page, studio, project, monkeypatch):
    drop_stream_file()
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": [0.02, 0.62, 0.3, 0.34], "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    try:
        keep_first_clip()
        open_editor(page, studio)
        page.click("#edMode button[data-m='vx']")
        page.locator("#vxStreamModal").wait_for(state="visible")
        page.click("#vxSmOk")
        page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
        for view in ("phone", "frame"):
            page.click(f"#vxView button[data-v='{view}']")
            for w, h in [(2560, 1440), (1366, 768)]:
                page.set_viewport_size({"width": w, "height": h})
                page.keyboard.press("f")
                assert fs_on(page)
                page.wait_for_timeout(300)
                assert page.evaluate("Vertical.state().view") == "phone"
                box = page.locator("#vxPhone").bounding_box()
                assert abs(box["width"] / box["height"] - 9 / 16) < 0.01 * 9 / 16, (view, w, h, box)
                assert box["x"] >= -1 and box["x"] + box["width"] <= w + 1 and box["y"] + box["height"] <= h + 1
                assert page.locator("#vxFed").is_hidden()
                assert page.evaluate("""() => { const c = document.getElementById('vxCanvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                    for (let i = 0; i < d.length; i += 40) if (d[i] || d[i + 1] || d[i + 2]) return true; return false; }""")
                if (view, w) == ("phone", 2560):
                    page.screenshot(path="backups/fs-stream.png")
                page.keyboard.press("Escape")
                assert not fs_on(page)
                assert page.evaluate("Vertical.state().view") == view
        assert not page.errors
    finally:
        drop_stream_file()
