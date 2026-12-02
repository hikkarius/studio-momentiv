"""
tests/e2e/test_fullscreen_preview.py — «на повну» for the vertical clip: ⛶ on the phone or the F key opens the frame
alone on black; Esc, F, ✕ or a click on the backdrop leaves; Space plays; the track seeks.
"""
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
    assert box["height"] >= vp["height"] - 2, (box, vp)  # the frame takes the full height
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
    for w, h in [(1920, 1080), (2560, 1080), (1366, 768), (800, 1200), (500, 900), (2000, 1086)]:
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
        assert ctl["x"] >= box["x"] - 1 and ctl["x"] + ctl["width"] <= box["x"] + box["width"] + 1, (w, h, box, ctl)
        if (w, h) == (2000, 1086):
            page.screenshot(path="backups/fs-check2.png")
        page.keyboard.press("Escape")
        assert not fs_on(page)
    assert not page.errors
