"""
tests/e2e/test_tab_isolation.py — each tab of «Вертикальні кліпи» changes only its own settings (Vertical.tabKeys):
Субтитри never touch the title, Заголовок never touches the subtitles, Ефекти and Кадр stay in their lane.
"""
from .test_step2_layout import open_step2
from .test_ui import vx_group

SNAP = "() => JSON.parse(JSON.stringify(Vertical.state().opts))"


def changed(page, before):
    """Keys of the clip settings that differ from the snapshot."""
    return page.evaluate("(b) => { const a = Vertical.state().opts, ks = new Set([...Object.keys(a), ...Object.keys(b)]);"
                         " return [...ks].filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k])); }", before)


def owned(page, tab, keys):
    """Keys that the tab does not own."""
    own = set(page.evaluate("(t) => Vertical.tabKeys[t]", tab))
    return sorted(set(keys) - own)


def test_each_tab_changes_only_its_own_settings(page, studio, project):
    open_step2(page, studio)

    # Субтитри: a style tile, bold, capitals, size
    before = page.evaluate(SNAP)
    vx_group(page, "style", "look")
    page.locator("#vxStyle button").nth(1).click()
    vx_group(page, "style", "text")
    page.click("#vxDeco button[data-k='bold']")
    page.click("#vxCaps button[data-v='up']")
    page.locator("#vxSize").evaluate("(e) => { e.value = 120; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }")
    keys = changed(page, before)
    assert keys, "the subtitle controls changed nothing"
    assert not owned(page, "style", keys), keys

    # Заголовок: on, size
    before = page.evaluate(SNAP)
    page.click("#vxTabs button[data-t='hook']")
    if not page.locator("#vxHookOn").is_checked():
        page.locator("#vxHookOn").check()
    vx_group(page, "hook", "look")
    page.locator("#vxHookSize").evaluate("(e) => { e.value = 150; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }")
    keys = changed(page, before)
    assert keys, "the title controls changed nothing"
    assert not owned(page, "hook", keys), keys

    # Ефекти: vignette
    before = page.evaluate(SNAP)
    vx_group(page, "fx", "look")
    page.locator("#fxVigOn").click()
    keys = changed(page, before)
    assert keys, "the vignette changed nothing"
    assert not owned(page, "fx", keys), keys

    # Кадр: whole frame
    before = page.evaluate(SNAP)
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='blur']")
    keys = changed(page, before)
    assert keys, "the framing changed nothing"
    assert not owned(page, "frame", keys), keys
    assert not page.errors
