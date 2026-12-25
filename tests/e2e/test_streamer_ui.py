"""
tests/e2e/test_streamer_ui.py — «Стрім: вебка + гра» in the vertical screen: the card, layouts,
the «Рамки на кадрі» view and dragging the webcam frame (the webcam search itself is faked here;
tests/test_streamer.py checks it on real frames).
"""
import json

import pytest

import streamer
from backend import server
from tests.e2e.conftest import PROJECT_ID, drop_stream_file
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab

CAM = [0.02, 0.62, 0.3, 0.34]


@pytest.fixture(autouse=True)
def _no_stream_frame_left():
    """The e2e project id is shared: a leftover stream.json would switch later tests' clips to «Стрім»."""
    drop_stream_file()
    yield
    drop_stream_file()


def test_undo_comes_back_to_the_stream_the_studio_switched_on(page, studio, project, monkeypatch):
    """«Стрім» was switched on by the studio, not by a click: Ctrl+Z of the first click must not go past it to «Авто»."""
    monkeypatch.setattr(streamer, "detect_webcam", lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    server._stream_path(PROJECT_ID).unlink(missing_ok=True)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже, це запис стріму')", timeout=20000)
    page.click("#vxSmOk")
    page.wait_for_function("Vertical.state().opts.frame === 'stream'")
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxFrame button[data-v='auto']")
    page.wait_for_function("Vertical.state().opts.frame === 'auto'")
    page.wait_for_timeout(300)
    page.keyboard.press("Control+z")
    page.wait_for_function("Vertical.state().opts.frame === 'stream'", timeout=5000)


def test_stream_mode_card_layouts_and_dragging(page, studio, project, monkeypatch):
    found = {"n": 0}

    def fake_detect(source, **k):
        found["n"] += 1
        return {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""}

    monkeypatch.setattr(streamer, "detect_webcam", fake_detect)
    server._stream_path(PROJECT_ID).unlink(missing_ok=True)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    # a stream recording: the webcam is found, «Стрім» switches on by itself and a window says so
    page.locator("#vxStreamModal").wait_for(state="visible")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже, це запис стріму')", timeout=20000)
    assert "зліва" in page.locator("#vxSmSteps").inner_text() and page.locator("#vxSmThumb").is_visible()
    page.click("#vxSmOk")
    assert page.locator("#vxStreamModal").is_hidden()
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    assert page.locator("#vxFrame button[data-v='stream']").get_attribute("aria-pressed") == "true"
    assert page.locator("#vxStream").is_visible()
    assert "Знайдено" in page.locator("#vxCamSt").inner_text()
    assert page.evaluate("Vertical.state().stream.layout") == "top"
    assert page.locator("#vxLay button[data-v='top']").get_attribute("aria-pressed") == "true"

    # the other layouts
    page.click("#vxLay button[data-v='pip']")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    page.click("#vxLay button[data-v='full']")
    page.wait_for_function("Vertical.state().stream.layout === 'full'")
    page.click("#vxLay button[data-v='top']")
    page.wait_for_function("Vertical.state().stream.layout === 'top'")

    # «Рамки на кадрі»: the webcam frame sits over the picture, dragging a corner saves a new frame
    page.click("#vxView button[data-v='frame']")
    assert page.locator("#vxFed").is_visible() and page.locator("#vxPhone").is_hidden()
    assert page.locator("#vxCamB").is_visible() and page.locator("#vxGameB").is_visible()
    assert page.locator("#vxSafeBar").is_hidden() and page.locator("#vxQuick").is_hidden()  # nothing lies over the frame
    h = page.locator("#vxCamB i[data-h='se']").bounding_box()
    page.mouse.move(h["x"] + 8, h["y"] + 8)
    page.mouse.down()
    page.mouse.move(h["x"] + 60, h["y"] - 30, steps=4)
    page.mouse.up()
    page.wait_for_function(f"Vertical.state().cam && Vertical.state().cam[2] > {CAM[2] + 0.02}")
    page.wait_for_function("document.getElementById('vxCamSt').innerText.includes('Своя рамка')")
    # the game area moves left-right
    g = page.locator("#vxGameB").bounding_box()
    page.mouse.move(g["x"] + g["width"] / 2, g["y"] + g["height"] / 2)
    page.mouse.down()
    page.mouse.move(g["x"] + g["width"] / 2 + 60, g["y"] + g["height"] / 2, steps=4)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.parts[1].src[0] > 0.3")
    # a corner of the game area resizes it freely (the free game frame game_box), the preview plan follows
    w0 = page.locator("#vxGameB").bounding_box()["width"]
    c = page.locator("#vxGameB i[data-h='nw']").bounding_box()
    page.mouse.move(c["x"] + 8, c["y"] + 8)
    page.mouse.down()
    page.mouse.move(c["x"] + 80, c["y"] + 50, steps=4)
    page.mouse.up()
    page.wait_for_function("Array.isArray(Vertical.state().stream.look.game_box)")
    assert page.locator("#vxGameB").bounding_box()["width"] < w0 - 20

    # «Без вебки»: the game only
    page.click("#vxCamOff")
    page.wait_for_function("Vertical.state().stream.layout === 'game'")
    page.wait_for_function("document.getElementById('vxCamSt').innerText.includes('Вимкнено')")
    assert found["n"] == 1

    # back to «Авто»: the stream controls go away and the phone comes back
    page.click("#vxFrame button[data-v='auto']")
    page.wait_for_function("Vertical.state().layout !== 'stream'", timeout=20000)
    assert page.locator("#vxStream").is_hidden() and page.locator("#vxPhone").is_visible()
    page.wait_for_function("fetch('/api/projects/%s/stream?detect=false').then((r) => r.json()).then((s) => s.use === false)" % PROJECT_ID)
    # opening the video again does not switch it back, and the window is not shown twice
    page.wait_for_timeout(700)  # the clip's own settings are saved a moment after the click
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_timeout(800)
    assert page.evaluate("Vertical.state().opts.frame") != "stream"
    assert page.locator("#vxStreamModal").is_hidden()
    assert page.errors == []


def test_stream_choice_is_remembered_per_video(page, studio, project, monkeypatch):
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": None, "face": None, "w": 320, "h": 180, "note": "Вебку не знайдено."})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.click("#vxFrame button[data-v='stream']")
    page.wait_for_function("Vertical.state().layout === 'stream'", timeout=20000)
    # the template for other videos keeps its own frame, this video remembers «Стрім»
    tpl = page.evaluate("JSON.parse(localStorage.getItem('studio-vertical-template'))")
    assert tpl["frame"] != "stream"
    assert PROJECT_ID in page.evaluate("JSON.parse(localStorage.getItem('studio-stream-videos'))")
    assert page.errors == []


def _same_plan(js, py):
    assert js["layout"] == py["layout"] and js["bg"] == py["bg"] and js["divider"] == py["divider"]
    assert js["pos"] == py["pos"] and js["hook_pos"] == py["hook_pos"]
    if py["nick"]:  # the width comes from the browser's own font metrics: a few px apart is fine
        for key in ("text", "style", "y"):
            assert js["nick"][key] == py["nick"][key]
        assert abs(js["nick"]["x"] - py["nick"]["x"]) <= 12 and abs(js["nick"]["w"] - py["nick"]["w"]) <= 12
    else:
        assert js["nick"] is None
    for a, b in zip(js["parts"], py["parts"]):
        assert a["role"] == b["role"] and a["radius"] == b["radius"] and a["color"] == b["color"]
        assert all(abs(x - y) <= 2 for x, y in zip(a["dst"], b["dst"])), (a, b)
        assert all(abs(x - y) <= 0.002 for x, y in zip(a["src"], b["src"])), (a, b)


def test_stream_sizes_zoom_phone_drag_and_styling(page, studio, project, monkeypatch):
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    server._stream_path(PROJECT_ID).unlink(missing_ok=True)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже')", timeout=20000)
    page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    page.wait_for_timeout(300)
    look = lambda: page.evaluate("Vertical.state().look")  # noqa: E731
    saved = lambda: page.evaluate("Vertical.state().opts.stream_look")  # noqa: E731  (an edit belongs to this clip)

    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    at = lambda x, y: (box["x"] + x * k, box["y"] + y * k)  # noqa: E731  phone px → screen

    # a click on the webcam selects it (a box with handles), it does not start the video
    page.mouse.click(*at(540, 300))
    assert page.locator("#vxSel").is_visible() and "Вебка" in page.locator("#vxSelName").inner_text()
    assert page.evaluate("document.getElementById('vxPhone').classList.contains('playing')") is False
    # pulling a corner away from the middle zooms the webcam in
    ch = page.evaluate("Vertical.state().stream.parts[0].dst[3]")
    hb = page.locator("#vxSel i[data-h='se']").bounding_box()
    page.mouse.move(hb["x"] + 7, hb["y"] + 7)
    page.mouse.down()
    page.mouse.move(*at(1076 + 200, ch + 200), steps=6)
    page.mouse.up()
    page.wait_for_function("Vertical.state().look.cam_zoom > 1.2")
    page.wait_for_timeout(300)
    assert saved()["cam_zoom"] > 1.2
    assert "%" in page.locator("#vxSelPct").inner_text()
    # «↺» on the box: the webcam as at first
    page.click("#vxSelReset")
    page.wait_for_function("Vertical.state().look.cam_zoom === 1")

    # the game: click selects it, the wheel zooms it
    page.mouse.click(*at(540, 1400))
    page.wait_for_function("document.getElementById('vxSel').classList.contains('game')")
    page.mouse.move(*at(540, 1400))
    page.mouse.wheel(0, -100)
    page.mouse.wheel(0, -100)
    page.wait_for_function("Vertical.state().look.game_zoom >= 1.15")
    page.wait_for_timeout(800)
    assert saved()["game_zoom"] >= 1.15

    # the edge between webcam and game sets the webcam's height
    ch = page.evaluate("Vertical.state().stream.parts[0].dst[3]")
    page.mouse.move(*at(300, ch))
    page.mouse.down()
    page.mouse.move(*at(300, ch + 250), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Math.abs(Vertical.state().look.share - {(ch + 250) / 1920:.3f}) < 0.02")

    # the preview twin draws exactly what the server will render
    page.wait_for_function("document.fonts.status === 'loaded'")
    for lk in ({"layout": "top", "divider": True, "frame": "gold", "nick": "lebiga", "cam_zoom": 1.7, "cam_fx": 0.2, "cam_fy": 0.3},
               {"layout": "full", "share": 0.3, "game_zoom": 1.3, "game_x": 0.8, "nick": "lebiga", "nick_style": "tape"},
               {"layout": "pip", "pip_w": 1.0, "pip_x": 1, "pip_y": 0.4, "round": True, "frame": "none"},
               {"layout": "pip", "pip_w": 0.6, "pip_x": 1, "pip_y": 1, "nick": "lebiga", "nick_style": "neon"},
               {"layout": "pip", "game_w": 0.8, "game_cx": 0.3, "game_cy": 0.7, "game_zoom": 1.4, "game_x": 0.7},
               {"layout": "pip", "game_w": 1.7, "game_cx": 1.6, "game_cy": -0.2},
               {"layout": "full", "divider": True, "nick": "lebiga", "full_win": {"cam_w": 0.55, "cam_x": 1, "cam_y": 0.7, "game_w": 1.4, "game_cy": 0.3}}):
        full = {**streamer.LOOK_DEFAULT, **lk}
        js = page.evaluate("(lk) => Vertical.twin(lk)", full)
        _same_plan(js, streamer.plan(CAM, [0.17, 0.78], 320, 180, full))

    # «Гра на весь екран»: drag the window anywhere, pull its corner to the full width
    page.click("#vxLay button[data-v='pip']")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    assert page.locator("#vxRoundRow").is_visible() and page.locator("#vxDivRow").is_hidden()
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    page.mouse.click(*at(c[0] + c[2] / 2, c[1] + c[3] / 2))
    page.mouse.move(*at(c[0] + c[2] / 2, c[1] + c[3] / 2))
    page.mouse.down()
    page.mouse.move(*at(c[0] + c[2] / 2, c[1] + c[3] / 2 + 600), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Vertical.state().stream.parts[1].dst[1] > {c[1] + 500}")
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    page.mouse.move(*at(c[0] + c[2] - 2, c[1] + c[3] - 2))
    page.mouse.down()
    page.mouse.move(*at(1300, c[1] + c[3] + 200), steps=6)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.parts[1].dst[2] >= 1070")
    assert "ширини" in page.locator("#vxSelPct").inner_text()

    # the game is a window too: select it, pull a corner in (blurred game behind), drag it up
    page.evaluate("document.getElementById('edVideo').pause()")
    page.mouse.click(*at(540, 150))
    page.wait_for_function("!document.getElementById('vxSel').hidden && document.getElementById('vxSelName').textContent === 'Гра'")
    assert page.locator("#vxSelPct").inner_text().startswith("на весь екран")
    h = page.locator("#vxSel i[data-h='ne']").bounding_box()
    page.mouse.move(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2)
    page.mouse.down()
    page.mouse.move(*at(600, 800), steps=6)
    page.mouse.up()
    page.wait_for_timeout(400)
    page.wait_for_function("Vertical.state().look.game_w !== null && Vertical.state().stream.bg")
    g = page.evaluate("Vertical.state().stream.parts[0]")
    assert g["dst"][1] > 600 and int(page.locator("#vxSelPct").inner_text().split("%")[0]) < 200
    cy = page.evaluate("Vertical.state().look.game_cy")
    cam_d = page.evaluate("Vertical.state().stream.parts[1].dst")
    mid = (g["dst"][0] + g["dst"][2] / 2, max(g["dst"][1] + 80, cam_d[1] + cam_d[3] + 60))  # on the game, under the webcam
    assert mid[1] < g["dst"][1] + g["dst"][3] - 20
    page.mouse.move(*at(*mid))
    page.mouse.down()
    page.mouse.move(*at(mid[0], mid[1] - 300), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Vertical.state().look.game_cy < {cy - 0.1}")
    page.click("#vxSelReset")
    page.wait_for_function("Vertical.state().look.game_w === null && !Vertical.state().stream.bg")

    # styling and the nick: pick a style, drag the nick
    page.click("#vxCamRound button[data-v='1']")
    page.click("#vxCamFrame button[data-v='gold']")
    assert page.locator("#vxNickStyle").is_hidden()  # looks of the nick appear with the nick
    page.fill("#vxNick", "lebiga")
    page.press("#vxNick", "Enter")
    page.click("#vxNickStyle button[data-v='tape']")
    page.wait_for_function("Vertical.state().stream.nick && Vertical.state().stream.nick.style === 'tape'")
    nk = page.evaluate("Vertical.state().stream.nick")
    page.mouse.move(*at(nk["x"] + nk["w"] / 2, nk["y"] + nk["h"] / 2))
    page.mouse.down()
    to_y = 300 if nk["y"] > 900 else 1500  # wherever there is room
    page.mouse.move(*at(nk["x"] + nk["w"] / 2 + 100, to_y), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Math.abs(Vertical.state().stream.nick.y + Vertical.state().stream.nick.h / 2 - {to_y}) < 30")
    page.wait_for_timeout(300)
    s = saved()
    assert s["round"] is True and s["frame"] == "gold" and s["nick"] == "lebiga" and s["layout"] == "pip"
    assert s["nick_style"] == "tape" and abs(s["nick_y"] * 1920 + nk["h"] / 2 - to_y) < 30

    # an edit belongs to this clip only: the video's look stays; «Застосувати до всіх кліпів» shares it
    video = lambda: json.loads(server._stream_path(PROJECT_ID).read_text(encoding="utf-8"))["look"]  # noqa: E731
    assert video()["layout"] != "pip" and saved()["layout"] == "pip"
    assert page.locator("#vxLookDrop").is_visible()
    page.click("#vxLookAll")
    page.wait_for_function("Vertical.state().opts.stream_look === null && Vertical.state().stream.layout === 'pip'")
    assert video()["layout"] == "pip" and video()["nick"] == "lebiga"
    page.click("#vxLay button[data-v='full']")  # a new edit is this clip's own again
    page.wait_for_function("Vertical.state().opts.stream_look && Vertical.state().stream.layout === 'full'")
    page.wait_for_timeout(700)
    assert video()["layout"] == "pip"
    page.click("#vxLookDrop")
    page.wait_for_function("Vertical.state().opts.stream_look === null && Vertical.state().stream.layout === 'pip'")

    # «↺ Як було»: sizes back, styling kept
    page.click("#vxLookReset")
    page.wait_for_function("Vertical.state().look.game_zoom === 1 && Vertical.state().look.pip_w === 0.48")
    assert look()["nick"] == "lebiga" and look()["layout"] == "pip"
    assert page.errors == []


def test_webcam_and_whole_game_are_windows(page, studio, project, monkeypatch):
    """«Вебка + вся гра»: webcam full width on top, the game under it; both move and resize like in «Гра на весь екран»."""
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже')", timeout=20000)
    page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    page.click("#vxLay button[data-v='full']")
    page.wait_for_function("Vertical.state().stream.layout === 'full'")
    page.evaluate("document.getElementById('edVideo').pause()")
    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    at = lambda x, y: (box["x"] + x * k, box["y"] + y * k)  # noqa: E731
    g, c = page.evaluate("Vertical.state().stream.parts.map(p => p.dst)")
    assert c[:3] == [0, 0, 1080] and abs(g[1] - c[3]) <= 1

    # the game: select, drag it down; the webcam stays
    mid = (540, g[1] + g[3] / 2)
    page.mouse.click(*at(*mid))
    page.wait_for_function("document.getElementById('vxSelName').textContent === 'Гра'")
    assert "ширини" in page.locator("#vxSelPct").inner_text()
    page.mouse.move(*at(*mid))
    page.mouse.down()
    page.mouse.move(*at(mid[0], mid[1] + 250), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Vertical.state().stream.parts[0].dst[1] > {g[1] + 200}")
    assert page.evaluate("Vertical.state().stream.parts[1].dst") == c
    page.wait_for_timeout(300)
    fw = page.evaluate("Vertical.state().opts.stream_look.full_win")
    assert fw["game_cy"] > 0.5 and fw["cam_w"] == 1.0

    # the webcam: select, pull its bottom-right corner in → a smaller window
    page.mouse.click(*at(540, c[3] / 2))
    page.wait_for_function("document.getElementById('vxSelName').textContent.startsWith('Вебка')")
    hb = page.locator("#vxSel i[data-h='se']").bounding_box()
    page.mouse.move(hb["x"] + 7, hb["y"] + 7)
    page.mouse.down()
    page.mouse.move(*at(600, c[3] / 2), steps=6)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.parts[1].dst[2] < 700")
    # «↺» puts the webcam back; the game keeps its place
    gy = page.evaluate("Vertical.state().stream.parts[0].dst[1]")
    page.click("#vxSelReset")
    page.wait_for_function("Vertical.state().stream.parts[1].dst[2] === 1080")
    assert page.evaluate("Vertical.state().stream.parts[0].dst[1]") == gy


def test_snapping_and_undo(page, studio, project, monkeypatch):
    """Moving a window snaps it to the middle (a guide line shows); Ctrl+Z / Ctrl+Shift+Z undo and redo."""
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже')", timeout=20000)
    page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    page.click("#vxLay button[data-v='pip']")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    page.wait_for_function("!document.getElementById('vxUndo').disabled")  # switching the layout is one step back already (noted right after the click)
    page.evaluate("document.getElementById('edVideo').pause()")
    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    at = lambda x, y: (box["x"] + x * k, box["y"] + y * k)  # noqa: E731
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    before = page.evaluate("Vertical.state().look.pip_x")
    mid = (c[0] + c[2] / 2, c[1] + c[3] / 2)
    page.mouse.click(*at(*mid))
    page.mouse.move(*at(*mid))
    page.mouse.down()
    # near the middle of the phone (a few px off): it snaps exactly onto it, with a vertical guide line
    page.mouse.move(*at(540 + 10, mid[1] + 300), steps=8)
    assert page.locator("#vxGuides i.v").count() >= 1
    page.mouse.up()
    assert page.locator("#vxGuides i").count() == 0
    page.wait_for_function("(() => { const d = Vertical.state().stream.parts[1].dst; return Math.abs(d[0] + d[2] / 2 - 540) <= 1; })()")

    page.locator("#vxCanvas").focus()
    page.keyboard.press("Control+z")
    page.wait_for_function(f"Math.abs(Vertical.state().look.pip_x - {before}) < 0.001")
    page.keyboard.press("Control+Shift+z")
    page.wait_for_function(f"Math.abs(Vertical.state().look.pip_x - {before}) > 0.05")
    assert page.locator("#vxRedo").is_disabled()
    page.click("#vxUndo")
    page.wait_for_function(f"Math.abs(Vertical.state().look.pip_x - {before}) < 0.001")
