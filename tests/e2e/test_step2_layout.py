"""
tests/e2e/test_step2_layout.py — step 2 as drawn in the 2026-11-25 mockups: five tabs (Кадр, Субтитри, Заголовок,
Ефекти, Перевірка) with no «Тонко», the subtitles and the title dragged right on the phone (the sliders follow),
the «Шаблони» explainer, and the logo that leads home.
"""
from .test_ui import clip, keep_first_clip, open_editor, vx_group, wait_for


def open_step2(page, studio):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.wait_for_function("Vertical.state().words > 0")


def test_five_tabs_and_every_subtitle_setting_on_one_tab(page, studio, project):
    open_step2(page, studio)
    # «Слова» (Субтитри) and «Музика» (Ефекти) are sub-tabs: their old tab buttons stay hidden for the code that clicks them
    names = ["Кадр", "Субтитри", "Заголовок", "Ефекти", "Перевірка"]
    btns = page.locator("#vxTabs button:not([hidden])")
    assert [t.strip() for t in btns.evaluate_all("els => els.map(e => e.textContent)")] == names
    assert btns.evaluate_all("els => els.map(e => e.title)") == names
    # every tab keeps its label, also when the panel is dragged to its narrowest
    page.evaluate("document.querySelector('.vx-studio').style.setProperty('--vx-side', '360px')")
    for b in btns.locator("b").all():
        assert b.is_visible() and b.evaluate("e => e.scrollWidth <= e.parentElement.clientWidth"), b.text_content()
    page.evaluate("document.querySelector('.vx-studio').style.removeProperty('--vx-side')")
    # a label is only text: it once took the box of the «Кадр по секундах» lane, whose class had the same name
    assert set(page.locator("#vxTabs b").evaluate_all("els => els.map(e => getComputedStyle(e).borderTopWidth)")) == {"0px"}
    pane = page.locator("#edVx .vx-pane[data-t='style']")
    # Субтитри: Вигляд / Налаштування / Слова: every setting sits in exactly one of them
    assert page.locator("#vxSubs button").all_inner_texts() == ["Вигляд", "Налаштування", "Слова"]
    for g, sels in (("look", ("#vxStyle", "#vxPreset", "#vxRndGo", "#vxSubReset")), ("text", ("#vxFont", "#vxSize", "#vxPos", "#vxSubColors", "#vxDeco", "#vxRound"))):
        vx_group(page, "style", g)
        for sel in sels:
            assert pane.locator(sel).is_visible(), sel
        other = {"look": "#vxPos", "text": "#vxStyle"}[g]
        assert not pane.locator(other).is_visible(), other
    page.click("#vxTabs button[data-t='hook']")
    pane = page.locator("#edVx .vx-pane[data-t='hook']")
    for sel in ("#vxHookOn", "#vxHookSize", "#vxHookPos", "#vxHookLh"):
        assert pane.locator(sel).count() == 1, sel
    # the template bar is shared by every tab
    page.click("#vxTabs button[data-t='style']")
    page.click("#vxSubs button[data-t='text']")
    assert page.locator("#edVx .vx-pane[data-t='text']").is_visible() and page.locator("#vxTabs button[data-t='style']").get_attribute("aria-selected") == "true"
    assert page.locator("#vxTplBtn").is_visible()
    page.click("#vxTabs button[data-t='fx']")
    page.click("#vxSubs button[data-t='music']")
    assert page.locator("#edVx .vx-pane[data-t='music']").is_visible() and page.locator("#vxTabs button[data-t='fx']").get_attribute("aria-selected") == "true"
    assert not page.errors


def test_typed_size_and_height_of_the_subtitles(page, studio, project):
    open_step2(page, studio)
    idx = page.evaluate("Editor.state().clipIndex")
    vx_group(page, "style", "text")
    for num, slider, typed, shown, key, saved in (("#vxSizeV", "#vxSize", "123", "123%", "size", 1.23), ("#vxPosV", "#vxPos", "60 %", "60%", "pos", 60),
                                                  ("#vxPosV", "#vxPos", "5", "30%", "pos", 30)):  # below the slider's own limit
        page.fill(num, typed)
        page.press(num, "Enter")
        assert page.input_value(num) == shown and page.input_value(slider) == shown[:-1]
        assert wait_for(page, lambda: clip(idx).get("vertical_opts", {}).get(key) == saved), key
    page.fill("#vxSizeV", "abc")  # not a number: the old value comes back
    page.press("#vxSizeV", "Enter")
    assert page.input_value("#vxSizeV") == "123%"
    # the picked letter case is what the phone shows, also in a style that writes in capitals
    page.wait_for_function("document.getElementById('vxCap').textContent.trim().length > 0")
    page.click("#vxCaps button[data-v='low']")
    assert page.evaluate("getComputedStyle(document.getElementById('vxCap')).textTransform") == "none"
    page.wait_for_function("(t => t.trim() && t === t.toLowerCase())(document.getElementById('vxCap').innerText)")  # repainted on the next frame
    assert not page.errors


def test_title_tab_text_look_settings(page, studio, project):
    open_step2(page, studio)
    idx = page.evaluate("Editor.state().clipIndex")
    page.click("#vxTabs button[data-t='hook']")
    assert page.locator("#vxSubs button").all_inner_texts() == ["Текст", "Вигляд", "Налаштування"]
    # switched off: every sub-tab says why it is empty instead of a blank panel
    for g in ("look", "set", "text"):
        vx_group(page, "hook", g)
        assert page.locator("#vxHookOff").is_visible() and not page.locator("#vxHookSet").is_visible()
    page.check("#vxHookOn")
    assert not page.locator("#vxHookOff").is_visible()
    pane = page.locator("#edVx .vx-pane[data-t='hook']")
    groups = {"text": ("#vxHookText", "#vxEmoBtn", "#vxIdeas"), "look": ("#vxHookReady", "#vxHookPreset", "#vxHRndGo", "#vxHookReset"),
              "set": ("#vxHookFont", "#vxHookDeco", "#vxHookCaps", "#vxHookSize", "#vxHookPos", "#vxHookLh", "#vxHookColors", "#vxHookRound", "#vxHookDur")}
    for g, sels in groups.items():
        vx_group(page, "hook", g)
        for other, others in groups.items():
            for sel in others:
                assert pane.locator(sel).is_visible() == (other == g), (g, sel)
    for num, typed, shown, key, saved in (("#vxHookSizeV", "143", "143%", "hook_size", 1.43), ("#vxHookPosV", "25", "25%", "hook_pos", 25),
                                          ("#vxHookLhV", "20", "60%", "hook_lh", 0.6)):  # below the slider's own limit
        page.fill(num, typed)
        page.press(num, "Enter")
        assert page.input_value(num) == shown
        assert wait_for(page, lambda: clip(idx).get("vertical_opts", {}).get(key) == saved), key
    # a ready-made title stays marked until something of it (not the size) is changed
    mark = page.locator("#vxHookReady button[aria-pressed='true']")
    vx_group(page, "hook", "look")
    page.click("#vxHookReady button[data-v='yellow']")
    assert mark.get_attribute("data-v") == "yellow"
    vx_group(page, "hook", "set")
    page.click("#vxHookDeco button[data-k='ital']")
    assert mark.count() == 0
    assert not page.errors


def test_the_panel_keeps_its_width_and_the_colours_one_row(page, studio, project):
    open_step2(page, studio)
    width = "Math.round(document.querySelector('#edVx .vx-tp').getBoundingClientRect().width)"
    for w in (420, 360):
        page.evaluate("w => localStorage.setItem('studio-vx-side', w)", str(w))
        page.reload()
        open_editor(page, studio)
        page.click("#edMode button[data-m='vx']")
        page.wait_for_function("Vertical.state().layout", timeout=20000)
        assert abs(page.evaluate(width) - w) <= 2, w
        vx_group(page, "style", "text")
        tops = page.locator("#vxSubColors .vx-cfh").evaluate_all("els => els.map(e => Math.round(e.getBoundingClientRect().top))")
        assert len(tops) == 3 and len(set(tops)) == 1, (w, tops)


def test_drag_subtitles_and_title_on_the_phone(page, studio, project):
    open_step2(page, studio)
    idx = page.evaluate("Editor.state().clipIndex")
    page.click("#vxTabs button[data-t='hook']")
    page.check("#vxHookOn")
    vx_group(page, "hook", "set")
    page.click("#vxHookDur button[data-v='all']")
    page.click("#vxTabs button[data-t='frame']")
    page.wait_for_function("document.getElementById('vxCap').textContent.trim().length > 0")

    # subtitles: press on them, drag up; the «Субтитри» tab opens and its height slider follows
    pos0 = int(page.input_value("#vxPos"))
    box = page.evaluate("(() => { const r = document.createRange(); r.selectNodeContents(document.getElementById('vxCap'));"
                        " const b = r.getBoundingClientRect(); return {x: b.x + b.width / 2, y: b.y + b.height / 2}; })()")
    ph = page.locator("#vxPhone").bounding_box()
    page.mouse.move(box["x"], box["y"])
    page.mouse.down()
    page.mouse.move(box["x"], box["y"] - ph["height"] * 0.15, steps=6)
    page.mouse.up()
    assert page.locator("#vxTabs button[data-t='style']").get_attribute("aria-selected") == "true"
    assert page.locator("#vxTSel").is_visible()
    pos1 = int(page.input_value("#vxPos"))
    assert pos1 <= pos0 - 10, (pos0, pos1)
    assert wait_for(page, lambda: clip(idx).get("vertical_opts", {}).get("pos") == pos1)
    assert page.evaluate("document.getElementById('edVideo').paused")  # a press on the text doesn't play the clip

    # the title: a corner of its frame changes the size
    hb = page.locator("#vxHook span").bounding_box()
    page.mouse.click(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
    assert page.locator("#vxTabs button[data-t='hook']").get_attribute("aria-selected") == "true"
    size0 = int(page.input_value("#vxHookSize"))
    hb = page.locator("#vxHook span").bounding_box()
    page.mouse.move(hb["x"] + hb["width"] - 2, hb["y"] + hb["height"] - 2)
    page.mouse.down()
    page.mouse.move(hb["x"] + hb["width"] + 60, hb["y"] + hb["height"] + 10, steps=6)
    page.mouse.up()
    size1 = int(page.input_value("#vxHookSize"))
    assert size1 > size0, (size0, size1)
    assert wait_for(page, lambda: abs(clip(idx).get("vertical_opts", {}).get("hook_size", 0) - size1 / 100) < 0.001)

    # a click on an empty spot drops the frame; Esc too
    page.keyboard.press("Escape")
    assert page.locator("#vxTSel").is_hidden()
    assert not page.errors


def test_templates_gallery(page, studio, project):
    open_step2(page, studio)
    # the window opens with the real phone inside; Esc closes it and the phone goes back
    page.click("#vxTplBtn")
    page.locator("#vxTplModal").wait_for(state="visible")
    assert page.evaluate("!!document.querySelector('#vxTplScreen #vxPhone')")
    assert "0 для «Авто»" in page.locator("#vxTplCount").inner_text()
    page.keyboard.press("Escape")
    assert page.locator("#vxTplModal").is_hidden()
    assert page.evaluate("!!document.querySelector('.vx-screen #vxPhone')")
    # save one without typing a name: it gets a readable one, and the card shows the style, not a code
    page.click("#vxTplBtn")
    page.click("#vxTplNew")
    page.click("#vxTplOk")
    card = page.locator("#vxTmMine .vx-tcard")
    card.first.wait_for()
    assert card.count() == 1 and "Хайлайт" in card.inner_text()
    assert card.locator(".vx-tprev .vx-tile.vx-t-hl").count() == 1
    # hovering a card previews it on the phone without saving anything
    card.locator("button[data-use]").hover()
    card.locator("button[data-del]").click(force=True)
    page.click(".ask-dialog button[data-a=yes]")
    page.wait_for_function("document.querySelectorAll('#vxTmMine .vx-tcard').length === 0")
    page.click("#vxTmClose")
    assert page.locator("#vxTplModal").is_hidden()
    assert not page.errors


def test_logo_leads_home(page, studio, project):
    open_editor(page, studio)
    page.click("#edHome")
    page.locator("#editor").wait_for(state="hidden")
    assert page.locator(".history-item-left", has_text="Тестовий подкаст").is_visible()


def test_safe_zone_and_quick_stand_evenly_around_the_phone(page, studio, project):
    for w, h in ((1920, 1032), (1366, 768)):
        page.set_viewport_size({"width": w, "height": h})
        if w == 1920:
            open_step2(page, studio)
        page.wait_for_timeout(300)
        box = {k: page.locator(s).bounding_box() for k, s in (("safe", "#vxSafeBar"), ("prev", "#vxPrev"), ("phone", "#vxPhone"), ("next", "#vxNext"), ("quick", "#vxQuick"), ("play", ".vx-playrow"))}
        end = lambda b: b["x"] + b["width"]
        left, right = box["phone"]["x"] - end(box["safe"]), box["quick"]["x"] - end(box["phone"])
        assert abs(left - right) <= 1.5 and abs((box["phone"]["x"] - end(box["prev"])) - (box["next"]["x"] - end(box["phone"]))) <= 1.5, (w, box)
        assert end(box["safe"]) < box["prev"]["x"] and end(box["next"]) < box["quick"]["x"]
        assert box["safe"]["y"] + box["safe"]["height"] <= box["play"]["y"]
        hs = page.evaluate("[...document.querySelectorAll('.vx-frameacts .ed-btn.sm, #vxTplBtn')].map((b) => Math.round(b.getBoundingClientRect().height))")
        assert set(hs) == {36}, hs
    page.click("#vxSafeBar button[data-n='tiktok']")
    assert page.locator("#vxSafe").is_visible() and page.get_attribute("#vxSafeBar button[data-n='tiktok']", "aria-pressed") == "true"
    assert not page.errors


def test_phone_stays_beside_the_settings_on_a_small_laptop(page, studio, project):
    """1366×768 at 125 % is 1093×614: the settings stood under the phone, and it scrolled away while a style was being picked."""
    page.set_viewport_size({"width": 1093, "height": 614})
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='style']")
    box = lambda sel: page.locator(sel).bounding_box()  # noqa: E731
    phone, pane, dl = box("#vxPhone"), box(".vx-tp"), box("#vxDlSubs")
    assert phone["x"] + phone["width"] < pane["x"] and phone["y"] >= 0 and phone["height"] > 250
    assert dl["y"] + dl["height"] <= 614  # the big button is on the screen too
    assert box(".vx-arrow.prev")["x"] >= box("#vxSafeBar")["x"] + box("#vxSafeBar")["width"] - 1
    assert not page.errors


def test_arrows_stay_clear_of_the_buttons_beside_the_phone(page, studio, project):
    """With the left menu unfolded there is no room beside the phone: «‹» went under «Reels» (seen in the studio window)."""
    page.set_viewport_size({"width": 1093, "height": 614})
    open_step2(page, studio)
    hits = """() => { const r = (s) => document.querySelector(s).getBoundingClientRect(), out = [];
        for (const a of ['.vx-arrow.prev', '.vx-arrow.next']) for (const b of ['#vxSafeBar', '.vx-quick', '#vxPhone']) {
          const x = r(a), y = r(b);
          if (x.left < y.right && y.left < x.right && x.top < y.bottom && y.top < x.bottom) out.push(a + b);
        }
        if (r('#vxPhone').left < r('#vxSafeBar').right) out.push('the buttons cover the phone');
        if (r('.vx-arrow.next').right > r('.vx-screen').right) out.push('the arrow is cut off');
        const stage = document.querySelector('.vx-stage');
        if (stage.scrollWidth > stage.clientWidth) out.push('a scrollbar under the phone');
        if (r('#vxSafeBar').top < r('.vx-screen').top - 1) out.push('the buttons stand on the clip number');
        return out; }"""
    for width, height in ((1086, 614), (1093, 614), (1101, 700), (1105, 614), (1105, 700), (1150, 700), (1150, 750), (1150, 800), (1150, 950), (1200, 700), (1200, 1000), (1280, 800), (1280, 1000), (1360, 1000)):
        page.set_viewport_size({"width": width, "height": height})
        for mini in (False, True):
            page.evaluate("m => document.getElementById('editor').classList.toggle('rail-mini', m)", mini)
            page.wait_for_timeout(300)
            assert page.evaluate(hits) == [], f"{width}x{height}, folded menu: {mini}"
    assert not page.errors


def test_nothing_runs_off_a_phone_wide_window(page, studio, project):
    page.set_viewport_size({"width": 390, "height": 844})
    open_step2(page, studio)
    out = """() => [...document.querySelectorAll('#edVx .vx-frameacts > *, #edVx .vx-playrow > *, #edVx .vx-risk-h > *')]
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.right > innerWidth || r.left < 0); }).map((e) => e.id || e.className)"""
    assert page.evaluate(out) == []
    page.click("#vxTabs button[data-t='post']")
    assert page.evaluate(out) == []
    assert page.locator("#vxRisk .vx-risk-h > div:not(.vx-dial)").bounding_box()["width"] > 140
    assert not page.errors
