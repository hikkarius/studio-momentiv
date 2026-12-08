"""Step 2, tab «Унікалізація»: switches, live look on the phone, settings kept on the clip."""
from .test_step2_layout import open_step2


def test_fx_tab_controls_and_live_phone(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='fx']")
    pane = page.locator("#edVx .vx-pane[data-t='fx']")
    assert pane.is_visible()
    assert page.is_checked("#fxMirror")  # mirror is on by default
    assert not page.is_checked("#fxHdrOn") and not page.is_checked("#fxVigOn")
    assert page.locator("#fxHdrSl input[type=range]").count() == 1
    assert page.input_value("#fxHdrSl input[data-k='hdr.sharp']") == "30"
    assert "scaleX(-1)" in page.evaluate("document.getElementById('vxCanvas').style.transform")
    page.check("#fxVigOn")
    assert page.locator("#vxVig").is_visible()
    page.click("#vxSubs button[data-t='fx'][data-g='plate']")  # Ефекти: Вигляд / Колір / Плашка
    page.check("#fxPlateOn")
    page.fill("#fxPlateText", "Одна пісня в США")
    plate = page.locator("#vxPlate")
    assert plate.is_visible() and "одна пісня" in plate.inner_text().lower()
    page.click("#fxPlateWhen button[data-v='part']")
    assert page.locator("#fxPlateRange").is_visible()
    page.click("#vxSubs button[data-t='fx'][data-g='look']")
    page.uncheck("#fxMirror")
    assert page.evaluate("document.getElementById('vxCanvas').style.transform") == ""
