"""Step 2, tab «Музика»: built-in tracks, switch, sliders, settings kept on the clip."""
from .test_step2_layout import open_step2


def test_music_tab_controls_and_save(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='music']")
    assert page.locator("#edVx .vx-pane[data-t='music']").is_visible()
    page.wait_for_selector("#mzTracks .mz-t")
    assert page.locator("#mzTracks .mz-t").count() >= 4
    assert not page.is_checked("#mzOn")
    assert page.locator("#vxMusicBadge").is_hidden()
    # picking a track switches the music on and shows the badge on the phone
    page.click("#mzTracks .mz-t >> nth=1")
    assert page.is_checked("#mzOn")
    assert page.locator("#mzTracks .mz-t[aria-checked='true']").count() == 1
    badge = page.locator("#vxMusicBadge")
    assert badge.is_visible() and "♪" in badge.inner_text() and "25%" in badge.inner_text()
    page.fill("#mzVol", "40")
    page.dispatch_event("#mzVol", "input")
    assert "40%" in page.locator("#vxMusicBadge").inner_text()
    page.fill("#mzSpeed", "85")
    page.dispatch_event("#mzSpeed", "input")
    assert page.locator("#mzSpeed + output").inner_text() == "0,85×"
    page.uncheck("#mzDuck")
    page.wait_for_timeout(700)
    opts = page.evaluate("Vertical.state().opts.music")
    assert opts["on"] and opts["vol"] == 40 and opts["speed"] == 85 and opts["duck"] is False and opts["track"].startswith("lib:")
    page.uncheck("#mzOn")
    assert page.locator("#vxMusicBadge").is_hidden()
