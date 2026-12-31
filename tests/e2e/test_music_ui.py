"""Step 2, tab «Музика»: built-in tracks, «Без музики», sliders, settings kept on the clip."""
from .test_step2_layout import open_step2


def test_music_tab_controls_and_save(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='music']")
    assert page.locator("#edVx .vx-pane[data-t='music']").is_visible()
    page.wait_for_selector("#mzTracks .mz-t")
    assert page.locator("#mzTracks .mz-t").count() >= 4
    none = page.locator("#mzTracks .mz-t[data-id='']")
    assert none.get_attribute("aria-checked") == "true" and page.locator("#mzSet").is_hidden()
    assert page.locator("#vxMusicBadge").is_hidden()
    # the moods narrow the list down, «Без музики» stays
    moods = page.locator("#mzMoods button")
    assert moods.all_inner_texts() == ["Усі", "Бадьорі", "Спокійні", "Зворушливі", "Напружені"]
    every = page.locator("#mzTracks .mz-t").count()
    seen = 0
    for i in range(1, 5):
        moods.nth(i).click()
        assert moods.nth(i).get_attribute("aria-pressed") == "true" and none.is_visible()
        seen += page.locator("#mzTracks .mz-t").count() - 1
    assert seen == every - 1
    moods.nth(0).click()
    assert page.locator("#mzTracks .mz-t").count() == every
    # picking a track switches the music on and shows the badge on the phone
    page.click("#mzTracks .mz-t >> nth=2")
    assert none.get_attribute("aria-checked") == "false" and page.locator("#mzSet").is_visible()
    assert page.locator("#mzTracks .mz-t[aria-checked='true']").count() == 1
    badge = page.locator("#vxMusicBadge")
    assert badge.is_visible() and "♪" in badge.inner_text() and "25%" in badge.inner_text()
    # a track far down the list stays in the list's window after a redraw, and the volume is still in sight
    last = page.locator("#mzTracks .mz-t").last
    last.click()
    seen = "() => { const b = document.querySelector('#mzTracks').getBoundingClientRect(), t = document.querySelector('#mzTracks [aria-checked=\"true\"]').getBoundingClientRect(); return t.top >= b.top - 1 && t.bottom <= b.bottom + 1; }"
    assert page.evaluate(seen) and page.locator("#mzVol").is_visible()
    page.evaluate("document.querySelector('#mzTracks').scrollTop = 0")
    moods.nth(4).click()
    moods.nth(0).click()
    assert page.evaluate(seen)
    page.fill("#mzVol", "40")
    page.dispatch_event("#mzVol", "input")
    assert "40%" in page.locator("#vxMusicBadge").inner_text()
    page.fill("#mzSpeed", "85")
    page.dispatch_event("#mzSpeed", "input")
    assert page.input_value("#mzSpeedV") == "0,85×"
    for typed, shown in (("1:20", "1:20"), ("999", "2:00"), ("5", "0:05")):
        page.fill("#mzStartV", typed)
        page.press("#mzStartV", "Enter")
        assert page.input_value("#mzStartV") == shown
    page.uncheck("#mzDuck")
    page.wait_for_timeout(700)
    opts = page.evaluate("Vertical.state().opts.music")
    assert opts["on"] and opts["vol"] == 40 and opts["speed"] == 85 and opts["start"] == 5 and opts["duck"] is False and opts["track"].startswith("lib:")
    none.click()
    assert page.evaluate("Vertical.state().opts.music.on") is False
    assert page.locator("#vxMusicBadge").is_hidden()
    # a big window shows every track at once, no scrolling and no cut names
    page.set_viewport_size({"width": 2560, "height": 1369})
    page.wait_for_timeout(200)
    assert page.evaluate("(() => { const l = document.querySelector('#mzTracks'); return l.scrollHeight <= l.clientHeight && [...l.querySelectorAll('b')].every((b) => b.scrollWidth <= b.clientWidth); })()")
