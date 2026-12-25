"""Step 2, tab «Ефекти»: tiles with the clip's own frame, sliders under their row, the plate, live look on the phone."""
from .test_step2_layout import open_step2


def _on(page, sel):
    return page.get_attribute(sel, "aria-pressed") == "true"


def test_fx_tab_controls_and_live_phone(page, studio, project):
    page.set_viewport_size({"width": 1920, "height": 1032})
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    assert page.locator("#edVx .vx-pane[data-t='fx']").is_visible()
    assert page.locator("#vxSubs button").all_inner_texts() == ["Ефекти", "Плашка", "Музика"]
    assert _on(page, "#fxMirror")  # mirror is on by default
    assert not _on(page, "#fxHdrOn") and not _on(page, "#fxVigOn")
    assert "scaleX(-1)" in page.evaluate("document.getElementById('vxCanvas').style.transform")
    page.wait_for_function("document.querySelector('.vx-fx').style.getPropertyValue('--fx-im').startsWith('url(')")  # the clip's own frame
    assert page.locator("#fxPicSet").is_hidden() and page.locator("#fxColorSet").is_hidden()  # nothing on, no sliders

    page.click("#fxVigOn")
    assert page.locator("#vxVig").is_visible() and page.locator("[data-r='vig.strength']").is_visible()
    assert page.locator("[data-r='hdr.sharp']").is_hidden()
    page.click("#fxHdrOn")
    assert page.input_value("[data-r='hdr.sharp'] .vx-num") == "30" and page.locator("#fxPicReset").is_disabled()
    page.fill("[data-r='hdr.sharp'] .vx-num", "250")  # typed: held to the slider's limits
    page.press("[data-r='hdr.sharp'] .vx-num", "Enter")
    assert page.input_value("[data-r='hdr.sharp'] .vx-num") == "100"
    page.click("#fxPicReset")
    assert page.input_value("[data-r='hdr.sharp'] input[type=range]") == "30"
    page.click("#fxGrainOn")
    assert page.locator("#vxGrain").is_visible()

    page.click("#fxColorPreset button[data-v='cinema']")
    assert page.locator("[data-r='color.power'] span").inner_text() == "Кіно"
    page.locator("[data-r='color.power'] input[type=range]").evaluate("(e) => { e.value = 90; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    assert "sepia" in page.evaluate("document.getElementById('vxCanvas').style.filter")
    page.click("#fxColorPreset button[data-v='vivid']")  # every colour keeps its own strength
    assert page.input_value("[data-r='color.power'] .vx-num") == "60"
    # everything on still fits one screen
    assert page.evaluate("(() => { const p = document.querySelector('.vx-tp'); return p.scrollHeight <= p.clientHeight; })()")
    fx = page.evaluate("Vertical.state().opts.fx")
    assert fx["color"]["on"] and fx["color"]["preset"] == "vivid" and fx["color"]["powers"]["cinema"] == 90
    page.click("#fxColorPreset button[data-v='vivid']")  # the chosen one again = off
    assert page.locator("#fxColorSet").is_hidden() and page.evaluate("Vertical.state().opts.fx.color.on") is False
    page.click("#fxMirror")
    assert page.evaluate("document.getElementById('vxCanvas').style.transform") == ""
    assert not page.errors


def test_plate_settings_appear_only_when_on(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='fx'][data-g='plate']")
    assert page.locator("#fxPlateSet").is_hidden() and page.locator("#fxPic").is_hidden()
    page.check("#fxPlateOn")
    page.fill("#fxPlateText", "Одна пісня в США")
    plate = page.locator("#vxPlate")
    assert plate.is_visible() and "одна пісня" in plate.inner_text().lower()
    page.click("#fxPlateColor button[data-v='DD3333']")
    assert page.evaluate("Vertical.state().opts.fx.plate.color") == "DD3333"
    assert page.locator("#fxPlateRange").is_hidden() and page.locator("#fxKeyRow").is_hidden()
    page.click("#fxPlateWhen button[data-v='part']")
    assert page.locator("#fxPlateRange").is_visible()
    page.uncheck("#fxPlateOn")
    assert plate.is_hidden() and page.locator("#fxPlateSet").is_hidden()
    assert not page.errors
