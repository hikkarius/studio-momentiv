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
