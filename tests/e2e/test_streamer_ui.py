"""
tests/e2e/test_streamer_ui.py — «Стрім: вебка + гра» in the vertical screen: the card, layouts,
the «Рамки на кадрі» view and dragging the webcam frame (the webcam search itself is faked here;
tests/test_streamer.py checks it on real frames).
"""
import json

import pytest

import streamer
from backend import db, server
from tests.e2e.conftest import PROJECT_ID, drop_stream_file
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab


def back(page):
    if page.locator("#vxWinBack").is_visible():
        page.click("#vxWinBack")


def lay(page, layout):
    back(page)
    page.click(f"#vxLay button[data-v='{layout}']")


def row(page, win, part="wname"):
    """A window at the right: wname opens its settings (from all the windows), weye then hides or shows it."""
    back(page)
    page.click(f"#vxWinTabs [data-w='{win}']")
    if part == "weye":
        page.click("#vxWinEye")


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
    assert "Знайдено" in page.locator("#vxCamSt").text_content()
    assert page.evaluate("Vertical.state().stream.layout") == "top"
    assert page.locator("#vxLay button[data-v='top']").get_attribute("aria-pressed") == "true"

    # the other layouts
    lay(page, "pip")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    lay(page, "full")
    page.wait_for_function("Vertical.state().stream.layout === 'full'")
    lay(page, "top")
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
    page.wait_for_function("document.getElementById('vxCamSt').textContent.includes('Своя рамка')")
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

    # the eye hides the webcam: the game takes its place, and gives it back
    row(page, "cam", "weye")
    page.wait_for_function("Vertical.state().stream.layout === 'free' && Vertical.state().stream.parts.length === 1")
    assert page.evaluate("Vertical.state().stream.parts[0].dst") == [0, 0, 1080, 1920]
    row(page, "cam", "weye")
    page.wait_for_function("Vertical.state().stream.parts.length === 2 && Vertical.state().stream.parts[0].dst[1] > 300")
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

    # a click on the webcam selects it (a box with handles) and opens its row; it does not start the video
    page.mouse.click(*at(540, 300))
    assert page.locator("#vxSel").is_visible() and "Вебка" in page.locator("#vxSelName").inner_text()
    assert page.locator("#vxWinSize").is_visible() and page.locator("#vxWinName").inner_text() == "Вебка" and page.locator("#vxLayCard").is_hidden()
    assert page.evaluate("document.getElementById('vxPhone').classList.contains('playing')") is False
    # the wheel zooms inside, the layout stays; «↺» on the box: as at first
    page.mouse.wheel(0, -100)
    page.mouse.wheel(0, -100)
    page.wait_for_function("Vertical.state().look.cam_zoom >= 1.2")
    page.wait_for_timeout(800)
    assert saved()["cam_zoom"] >= 1.2 and "зум 120%" in page.locator("#vxSelPct").inner_text() and not saved().get("free")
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
               {"free": True, "divider": True, "nick": "lebiga", "wins": {"cam": {"d": [0, 0, 1, 0.3], "c": [0.4, 0.6], "z": 1.2}, "game": {"d": [0, 0.3, 1, 0.7]},
                                                                         "extra": [{"d": [0.2, 0.7, 0.4, 0.1], "b": [0.1, 0.1, 0.4, 0.2], "f": "gold", "r": True}]}},
               {"layout": "full", "divider": True, "nick": "lebiga", "full_win": {"cam_w": 0.55, "cam_x": 1, "cam_y": 0.7, "game_w": 1.4, "game_cy": 0.3}}):
        full = {**streamer.LOOK_DEFAULT, **lk}
        js = page.evaluate("(lk) => Vertical.twin(lk)", full)
        _same_plan(js, streamer.plan(CAM, [0.17, 0.78], 320, 180, full))

    # «Гра на весь екран»: drag the window anywhere, pull its corner to the full width: that is «Моя» now
    lay(page, "pip")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    page.mouse.click(*at(c[0] + c[2] / 2, c[1] + c[3] / 2))
    page.mouse.move(*at(c[0] + c[2] / 2, c[1] + c[3] / 2))
    page.mouse.down()
    page.mouse.move(*at(c[0] + c[2] / 2, c[1] + c[3] / 2 + 600), steps=5)
    page.mouse.up()
    page.wait_for_function(f"Vertical.state().stream.parts[1].dst[1] > {c[1] + 500}")
    assert page.locator("#vxLay button[data-v='free']").get_attribute("aria-pressed") == "true"
    assert abs(page.evaluate("Vertical.state().stream.parts[1].dst[2]") - c[2]) <= 2  # moving does not resize
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    page.mouse.move(*at(c[0] + c[2] - 2, c[1] + c[3] - 2))
    page.mouse.down()
    page.mouse.move(*at(1300, c[1] + c[3] + 200), steps=6)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.parts[1].dst[2] >= 1070")

    # the game is a window too: a corner in (blurred game behind), «Усе видно» = the whole 16:9 game
    page.evaluate("document.getElementById('edVideo').pause()")
    page.mouse.click(*at(540, 150))
    page.wait_for_function("!document.getElementById('vxSel').hidden && document.getElementById('vxSelName').textContent === 'Гра'")
    assert page.locator("#vxSelPct").inner_text().startswith("на весь екран")
    h = page.locator("#vxSel i[data-h='ne']").bounding_box()
    page.mouse.move(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2)
    page.mouse.down()
    page.mouse.move(*at(600, 800), steps=6)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.bg && Vertical.state().stream.parts.find((p) => p.id === 'game').dst[2] < 800")
    game = lambda: page.evaluate("Vertical.state().stream.parts.find((p) => p.id === 'game')")  # noqa: E731
    page.click("#vxWinMore")
    page.click("#vxWinWhole")
    page.wait_for_function("Vertical.state().stream.parts.find((p) => p.id === 'game').src[2] > 0.98")
    assert abs(game()["dst"][2] / game()["dst"][3] - 16 / 9) < 0.03
    page.click("#vxWinFill")
    page.wait_for_function("!Vertical.state().stream.bg")
    # «Моя» waits while another layout is on
    mine = page.evaluate("Vertical.state().stream.parts.map((p) => p.dst)")
    lay(page, "top")
    page.wait_for_function("Vertical.state().stream.layout === 'top'")
    lay(page, "free")
    page.wait_for_function("Vertical.state().stream.layout === 'free'")
    assert page.evaluate("Vertical.state().stream.parts.map((p) => p.dst)") == mine
    lay(page, "pip")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    row(page, "cam")

    # styling and the nick: pick a style, drag the nick
    page.click("#vxCamRound button[data-v='1']")
    page.click("#vxCamFrame button[data-v='gold']")
    row(page, "nick")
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
    assert not s.get("free")  # «Гра на весь екран» has corners and a frame of its own
    assert s["nick_style"] == "tape" and abs(s["nick_y"] * 1920 + nk["h"] / 2 - to_y) < 30

    # an edit belongs to this clip only: the video's look stays; «Застосувати до всіх кліпів» shares it
    video = lambda: json.loads(server._stream_path(PROJECT_ID).read_text(encoding="utf-8"))["look"]  # noqa: E731
    assert video()["layout"] != "pip" and saved()["layout"] == "pip"
    back(page)
    page.click("#vxEndMore")
    assert page.locator("#vxLookDrop").is_visible() and page.locator("#vxEndCrop").is_visible()
    page.keyboard.press("Escape")
    assert page.locator("#vxEndPop").is_hidden()
    page.click("#vxLookAll")
    page.wait_for_function("Vertical.state().opts.stream_look === null && Vertical.state().stream.layout === 'pip'")
    assert video()["layout"] == "pip" and video()["nick"] == "lebiga"
    lay(page, "full")  # a new edit is this clip's own again
    page.wait_for_function("Vertical.state().opts.stream_look && Vertical.state().stream.layout === 'full'")
    page.wait_for_timeout(700)
    assert video()["layout"] == "pip"
    page.click("#vxEndMore")
    page.click("#vxLookDrop")
    page.wait_for_function("Vertical.state().opts.stream_look === null && Vertical.state().stream.layout === 'pip'")

    # the same layout once more: sizes back, styling kept
    lay(page, "pip")
    page.wait_for_function("Vertical.state().look.game_zoom === 1 && Vertical.state().look.pip_w === 0.48")
    assert look()["nick"] == "lebiga" and look()["layout"] == "pip"
    assert page.errors == []


@pytest.mark.parametrize("layout", ["top", "full", "pip"])
def test_every_layout_moves_and_resizes(page, studio, project, monkeypatch, layout):
    """In any layout the webcam gets smaller by a corner, and the first touch moves nothing else."""
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("document.getElementById('vxSmTitle').textContent.includes('Схоже')", timeout=20000)
    page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    lay(page, layout)
    page.wait_for_function(f"Vertical.state().stream.layout === '{layout}'")
    page.evaluate("document.getElementById('edVideo').pause()")
    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    at = lambda x, y: (box["x"] + x * k, box["y"] + y * k)  # noqa: E731
    parts = lambda: {p["id"]: p for p in page.evaluate("Vertical.state().stream.parts")}  # noqa: E731

    def drag(a, b, key=None):
        page.mouse.move(*at(*a))
        page.mouse.down()
        if key:
            page.keyboard.down(key)
        page.mouse.move(*at(*b), steps=6)
        page.mouse.up()
        if key:
            page.keyboard.up(key)
        page.wait_for_timeout(150)
    was = parts()
    c = was["cam"]["dst"]
    page.mouse.click(*at(c[0] + c[2] / 2, c[1] + c[3] / 2))
    h = page.locator("#vxSel i[data-h='se']").bounding_box()
    x, y = (h["x"] + h["width"] / 2 - box["x"]) / k, (h["y"] + h["height"] / 2 - box["y"]) / k
    drag((x, y), (c[0] + c[2] * 0.6, c[1] + c[3] * 0.6))
    now = parts()
    assert page.evaluate("Vertical.state().stream.layout") == "free"
    assert now["cam"]["dst"][2] < 0.75 * c[2] and abs(now["cam"]["dst"][2] / now["cam"]["dst"][3] - c[2] / c[3]) < 0.03
    assert all(abs(a - b) <= 2 for a, b in zip(now["game"]["dst"], was["game"]["dst"]))
    assert all(abs(a - b) <= 0.004 for a, b in zip(now["game"]["src"], was["game"]["src"]))
    assert all(abs(a - b) <= 0.012 for a, b in zip(now["cam"]["src"], was["cam"]["src"]))  # the same picture, smaller (the frame keeps its px)
    # it moves both ways; a side changes the shape only
    c = now["cam"]["dst"]
    drag((c[0] + c[2] / 2, c[1] + c[3] / 2), (c[0] + c[2] / 2 + 130, c[1] + c[3] / 2 + 500))
    m = parts()["cam"]["dst"]
    assert abs(m[0] - c[0] - 130) < 30 and abs(m[1] - c[1] - 500) < 30 and m[2:] == c[2:]
    drag((m[0] + m[2] - 2, m[1] + m[3] / 2), (m[0] + m[2] - 150, m[1] + m[3] / 2))
    s = parts()["cam"]["dst"]
    assert abs(s[2] - m[2] + 148) < 30 and s[1] == m[1] and s[3] == m[3]
    # Shift moves the picture inside the window
    page.evaluate("(z) => { const e = document.getElementById('vxWinZoom'); e.value = z; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); }", "200")
    page.wait_for_function("Vertical.state().stream.parts.find((p) => p.id === 'cam').src[2] < 0.16")
    a = parts()["cam"]
    drag((s[0] + s[2] / 2, s[1] + s[3] / 2), (s[0] + s[2] / 2 + 60, s[1] + s[3] / 2), "Shift")
    assert parts()["cam"]["dst"] == a["dst"] and parts()["cam"]["src"][0] < a["src"][0]
    page.keyboard.press("Control+z")
    page.wait_for_function(f"Math.abs(Vertical.state().stream.parts.find((p) => p.id === 'cam').src[0] - {a['src'][0]}) < 0.0005")
    # the server renders the same
    page.wait_for_timeout(700)
    lk = page.evaluate("Vertical.state().opts.stream_look")
    assert streamer.clean_look(lk) == {**streamer.LOOK_DEFAULT, **lk}
    _same_plan(page.evaluate("(l) => Vertical.twin(l)", lk), streamer.plan(CAM, [0.17, 0.78], 320, 180, lk))
    assert page.errors == []


def test_a_window_with_any_piece_of_a_video_without_a_webcam(page, studio, project, monkeypatch):
    monkeypatch.setattr(streamer, "detect_webcam", lambda source, **k: {"cam": None, "face": None, "w": 320, "h": 180, "note": "Вебку не знайдено."})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    vx_tab(page, "frame")
    page.click("#vxFrame button[data-v='stream']")
    page.wait_for_function("Vertical.state().layout === 'stream'", timeout=20000)
    assert page.locator("#vxLay").is_hidden() and page.locator("#vxWinTabs [data-w='game'] b").inner_text() == "Відео"
    back(page)
    page.click("#vxWinAdd")
    b = page.locator(".vx-xb").bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2 - 90, b["y"] + b["height"] / 2, steps=4)
    page.mouse.up()
    page.wait_for_function("Vertical.state().opts.stream_look.wins.extra[0].b[0] < 0.33")
    page.click("#vxView button[data-v='phone']")
    assert page.locator("#vxSelName").inner_text() == "Вікно 1"
    page.wait_for_timeout(600)
    lk = page.evaluate("Vertical.state().opts.stream_look")
    _same_plan(page.evaluate("(l) => Vertical.twin(l)", lk), streamer.plan(None, None, 320, 180, lk))
    assert [p["role"] for p in streamer.plan(None, None, 320, 180, lk)["parts"]] == ["game", "extra"]
    row(page, "x0", "weye")
    page.wait_for_function("Vertical.state().stream.parts.length === 1")
    page.click("#vxWinDel")  # the bin is there for a hidden window too
    assert page.locator("#vxWinTabs [data-w='x0']").count() == 0 and page.locator("#vxWinDel").is_hidden()
    page.keyboard.press("Control+z")
    page.wait_for_selector("#vxWinTabs [data-w='x0']")
    row(page, "x0")
    page.keyboard.press("Delete")  # a hidden one
    page.wait_for_function("!document.querySelector(\"#vxWinTabs [data-w='x0']\")")
    page.keyboard.press("Control+z")
    page.wait_for_selector("#vxWinTabs [data-w='x0']")
    row(page, "x0", "weye")
    page.wait_for_function("Vertical.state().stream.parts.length === 2")
    row(page, "x0")
    page.keyboard.press("Delete")
    page.wait_for_function("Vertical.state().stream.parts.length === 1 && !document.querySelector(\"#vxWinTabs [data-w='x0']\")")
    row(page, "game")
    page.keyboard.press("Delete")  # only an added window can be deleted
    assert len(page.evaluate("Vertical.state().stream.parts")) == 1
    assert page.errors == []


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
    lay(page, "pip")
    page.wait_for_function("Vertical.state().stream.layout === 'pip'")
    page.wait_for_function("!document.getElementById('vxUndo').disabled")  # switching the layout is one step back already (noted right after the click)
    page.evaluate("document.getElementById('edVideo').pause()")
    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    at = lambda x, y: (box["x"] + x * k, box["y"] + y * k)  # noqa: E731
    c = page.evaluate("Vertical.state().stream.parts[1].dst")
    before = c[0]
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
    page.wait_for_function(f"Math.abs(Vertical.state().stream.parts[1].dst[0] - {before}) <= 1")
    page.keyboard.press("Control+Shift+z")
    page.wait_for_function(f"Math.abs(Vertical.state().stream.parts[1].dst[0] - {before}) > 50")
    assert page.locator("#vxRedo").is_disabled()
    back(page)
    page.click("#vxUndo")
    page.wait_for_function(f"Math.abs(Vertical.state().stream.parts[1].dst[0] - {before}) <= 1")


def test_the_edge_moves_with_the_authors_own_game_frame(page, studio, project, monkeypatch):
    """An own game frame sets the heights by itself: the edge must still move the webcam and the game, not only a number."""
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    keep_first_clip()
    look = {**streamer.LOOK_DEFAULT, "layout": "top", "game_box": [0.3, 0.1, 0.5, 0.7]}
    for c in db.get_candidate_clips(PROJECT_ID):
        db.update_clip_fields(PROJECT_ID, c["clip_index"], vertical_opts={"frame": "stream", "stream_look": look, "stream_cam": CAM})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_timeout(1000)
    if page.locator("#vxSmOk").is_visible():
        page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam && !!Vertical.state().look.game_box", timeout=20000)
    page.evaluate("document.getElementById('edVideo').pause()")
    box = page.locator("#vxCanvas").bounding_box()
    k = box["height"] / 1920
    dst = lambda: {p["id"]: p["dst"] for p in page.evaluate("Vertical.state().stream.parts")}  # noqa: E731
    was = dst()["cam"][3]
    page.mouse.move(box["x"] + 540 * k, box["y"] + was * k)
    page.mouse.down()
    page.mouse.move(box["x"] + 540 * k, box["y"] + (was - 200) * k, steps=5)
    page.mouse.up()
    page.wait_for_function("Vertical.state().stream.layout === 'free'")
    now = dst()
    assert abs(now["cam"][3] - (was - 200)) < 20, (was, now)
    assert now["game"][1] == now["cam"][3] and now["game"][1] + now["game"][3] == 1920
    assert page.errors == []


def test_only_the_clicked_window_shows_at_the_right(page, studio, project, monkeypatch):
    """A click on a window shows only its settings; past every window all of them again. A ready layout survives «Видалити»."""
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": [0.02, 0.62, 0.3, 0.34], "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.click("#vxSmOk", timeout=20000)
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && Vertical.state().stream", timeout=20000)
    page.wait_for_selector("#vxWinTabs [data-w='cam']:not(.off)")
    assert page.locator("#vxLayCard").is_visible() and page.locator("#vxWinCard").is_hidden()
    lay(page, "pip")
    ph = page.locator("#vxCanvas").bounding_box()
    at = lambda x, y: page.mouse.click(ph["x"] + ph["width"] * x, ph["y"] + ph["height"] * y)
    cam = page.evaluate("Vertical.state().stream.parts.find((p) => p.role === 'cam').dst")
    at((cam[0] + cam[2] / 2) / 1080, (cam[1] + cam[3] / 2) / 1920)
    page.wait_for_function("document.getElementById('vxWinName').textContent === 'Вебка'")
    assert page.locator("#vxLayCard").is_hidden() and page.locator("#vxEnd").is_hidden() and page.locator("#vxWinTabs").is_hidden()
    at(0.5, 0.6)
    page.wait_for_function("document.getElementById('vxWinName').textContent === 'Гра'")
    back(page)
    assert page.locator("#vxLayCard").is_visible() and page.locator("#vxSel").is_hidden()
    page.click("#vxWinAdd")
    lay(page, "pip")
    row(page, "x0")
    page.click("#vxWinDel")
    page.wait_for_function("!document.querySelector(\"#vxWinTabs [data-w='x0']\")")
    assert page.locator("#vxLay button[data-v='pip']").get_attribute("aria-pressed") == "true"
    assert page.errors == []
