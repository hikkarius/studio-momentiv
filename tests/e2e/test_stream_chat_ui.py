"""
tests/e2e/test_stream_chat_ui.py — «Чат» on a stream clip: tiles, the link, ticking replies, and the finished 9:16 shows
the chat where the phone does. The site itself is faked (tests/test_stream_chat.py checks the reading).
"""
import io
import json
import os
import subprocess
from pathlib import Path

import pytest

import picture_chat
import stream_chat
import streamer
from backend import db, server
from tests.e2e.conftest import PROJECT_ID, drop_stream_file
from tests.e2e.test_ui import keep_first_clip, open_editor

Image = pytest.importorskip("PIL.Image")
EYE = "#vxWinEye"
LINK = "https://www.twitch.tv/videos/123456789"
BOX, HIDDEN = [0.5, 0.2, 0.3, 0.5], (8.0, 11.0)
TEXTS = ["++++", "плюс, я б пішов", "та він її не слухає 😂", "ПЛЮС", "а що це взагалі за гра така?", "ого, оце поворот!", "дай їй уже спокій, вона втомилась"]


def _clean():
    drop_stream_file()
    server._chat_path(PROJECT_ID).unlink(missing_ok=True)
    server._pic_chat_path(PROJECT_ID).unlink(missing_ok=True)


@pytest.fixture
def stream_clip(page, studio, project, monkeypatch):
    _clean()
    monkeypatch.setattr(streamer, "detect_webcam", lambda source, **k: {"cam": [0.02, 0.05, 0.3, 0.34], "face": [0.17, 0.2], "w": 320, "h": 180, "note": ""})
    monkeypatch.setattr(stream_chat, "source_info", lambda link, **k: {"duration": db.get_project(PROJECT_ID)["duration"], "url": "", "headers": {}})
    monkeypatch.setattr(stream_chat, "read_window", lambda link, a, b: (
        [stream_chat._message(f"m{i}", i * 1.7, f"viewer{i % 9}", None, TEXTS[i % len(TEXTS)]) for i in range(300) if a <= i * 1.7 < b], [a, b]))
    asked = []
    monkeypatch.setattr(picture_chat, "find_box", lambda source, spans, **k: asked.append("find") or BOX)
    monkeypatch.setattr(picture_chat, "read", lambda source, box, spans, **k: asked.append("read") or [
        {"id": f"p{i}", "t": spans[0][0] - 1 + i * 1.7, "nick": "", "color": "5CB8FF", "text": TEXTS[1:][i % 6]} for i in range(12)])
    monkeypatch.setattr(picture_chat, "watch", lambda source, box, a, b: asked.append("watch") or [
        [a + i / 2, 0.0 if HIDDEN[0] <= a + i / 2 - clip["start_sec"] < HIDDEN[1] else 6.0] for i in range(int((b - a) * 2))])
    keep_first_clip()
    clip = db.get_candidate_clips(PROJECT_ID)[0]
    db.update_clip_fields(PROJECT_ID, clip["clip_index"], vertical_opts={"frame": "stream", "style": "one"})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("typeof Vertical !== 'undefined' && Vertical.state().opts && Vertical.state().opts.frame === 'stream' && Vertical.state().stream", timeout=30000)
    if page.locator("#vxStreamModal").is_visible():
        page.click("#vxSmOk")
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxWinTabs [data-w='chat']")
    page.asked = asked
    yield clip
    _clean()


def _find(page, mode):
    page.click(f"#vxChat button[data-v='{mode}']")
    page.click("#vxChatSrc button[data-v='link']")
    page.fill("#vxChatUrl", LINK)
    page.click("#vxChatFind")
    page.wait_for_function("document.getElementById('vxChatSt').textContent.includes('у кліпі')")


def test_link_then_replies_with_ticks(page, stream_clip):
    assert page.locator("#vxChatMore").is_hidden()
    page.click("#vxChat button[data-v='replies']")
    page.click("#vxChatSrc button[data-v='link']")
    page.fill("#vxChatUrl", "https://www.twitch.tv/someone")
    page.click("#vxChatFind")
    page.wait_for_function("document.getElementById('vxChatErr').textContent.includes('посилання на запис')")
    _find(page, "replies")
    assert page.locator("#vxChatErr").is_hidden() and page.locator("#vxChatAsk").is_hidden()
    ticked = page.locator("#vxChatList input:checked")
    n = ticked.count()
    assert n >= 2 and page.evaluate("Vertical.state().opts.chat") == {"mode": "replies"}
    if os.environ.get("GOLDEN_SAVE"):
        page.locator("#vxChatMore").scroll_into_view_if_needed()
        page.screenshot(path=str(Path(os.environ["GOLDEN_SAVE"]) / "ui.png"))
    ticked.first.uncheck()
    assert len(page.evaluate("Vertical.state().opts.chat.picks")) == n - 1
    page.click("#vxChatAuto")
    assert page.locator("#vxChatList input:checked").count() == n
    page.click(EYE)
    assert page.evaluate("Vertical.state().opts.chat") == {"mode": "replies", "off": True} and page.locator("#vxChatMore").is_hidden()
    page.keyboard.press("Control+z")
    page.wait_for_function("!Vertical.state().opts.chat.off && !document.getElementById('vxChatMore').hidden")
    assert not page.errors


@pytest.mark.parametrize("layout", ["top", "full", "pip"])
@pytest.mark.parametrize("mode", ["strip", "replies", "pic", "pic-strip", "pic-replies"])
def test_the_clip_shows_the_chat_as_the_phone_does(page, studio, stream_clip, mode, layout, tmp_path):
    page.click("#vxWinBack")
    page.click(f"#vxLay button[data-v='{layout}']")
    page.click("#vxWinTabs [data-w='chat']")
    moved = False
    source, mode = ("picture-chat" if mode.startswith("pic") else "stream-chat"), mode.split("-")[-1]
    if source == "stream-chat":
        _find(page, mode)
    else:
        page.click(f"#vxChat button[data-v='{mode}']")
        page.wait_for_function("document.getElementById('vxChatPicSt').textContent.startsWith('✓') && !document.getElementById('vxChatSizeRow').hidden")
    moved = layout == "pip"  # the author's own place and size, on the phone and in the clip
    if moved:
        page.evaluate("document.getElementById('edVideo').pause()")
        b = page.locator("#vxCanvas").bounding_box()
        k = b["height"] / 1920
        page.wait_for_function("!document.getElementById('vxBusy') || document.getElementById('vxBusy').hidden")
        s = page.locator("#vxSel").bounding_box()
        page.mouse.move(s["x"] + s["width"] - 4, s["y"] + s["height"] - 4)
        page.mouse.down()
        page.mouse.move(s["x"] + s["width"] * 0.7, s["y"] + s["height"] * 0.7, steps=5)
        page.mouse.up()
        s = page.locator("#vxSel").bounding_box()
        page.mouse.move(s["x"] + s["width"] / 2, s["y"] + s["height"] / 2)
        page.mouse.down()
        page.mouse.move(s["x"] + s["width"] / 2 + 120 * k, s["y"] + s["height"] / 2 - 230 * k, steps=5)
        page.mouse.up()
        o = page.evaluate("Vertical.state().opts.chat")
        assert 45 <= o["size"] <= 80 and o["x"] > 5, o
    page.wait_for_function("document.getElementById('vxBusy').hidden")
    at = 6.0
    if mode == "replies":
        at = page.evaluate("fetch(`/api/projects/%s/clips/%s/%s`).then(r => r.json()).then(d => d.messages.find(m => m.id === d.picks[1]).at)" % (PROJECT_ID, stream_clip["clip_index"], source)) + 0.6
    page.wait_for_timeout(900)  # the save

    def shot():
        page.evaluate("""(t) => new Promise((ok) => { const v = document.getElementById('edVideo'); const c = Vertical.state();
          v.pause(); v.addEventListener('seeked', () => setTimeout(ok, 500), { once: true }); v.currentTime = t; })""", stream_clip["start_sec"] + at)
        url = page.evaluate("document.getElementById('vxCanvas').toDataURL('image/png')")
        import base64
        return Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).convert("RGB").resize((540, 960))
    with_chat = shot()

    def render():
        c = next(c for c in db.get_candidate_clips(PROJECT_ID) if c["clip_index"] == stream_clip["clip_index"])
        path, _ = server._ensure_vertical(PROJECT_ID, db.get_project(PROJECT_ID), c, subs=False)
        png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at:.3f}", "-i", path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"],
                             capture_output=True, check=True, timeout=60).stdout
        return Image.open(io.BytesIO(png)).convert("RGB").resize((540, 960)), path
    clip_chat, first = render()
    page.click(EYE)
    page.wait_for_timeout(900)
    no_chat, (clip_plain, second) = shot(), render()
    assert Path(first).name != Path(second).name
    if os.environ.get("GOLDEN_SAVE"):
        out = Path(os.environ["GOLDEN_SAVE"])
        both = Image.new("RGB", (1080, 960))
        both.paste(with_chat, (0, 0)); both.paste(clip_chat, (540, 0)); both.save(out / f"{source}-{mode}-{layout}.png")

    from PIL import ImageChops, ImageFilter

    def drawn(a, b, level=60):
        r, g, b = ImageChops.difference(a, b).split()
        return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > level else 0)
    # the browser and ffmpeg draw the sharp edges of the test picture a little differently: these places say nothing about the chat
    same = ImageChops.invert(drawn(no_chat, clip_plain, 25).filter(ImageFilter.MaxFilter(7)))
    phone, clip = (ImageChops.multiply(d, same) for d in (drawn(with_chat, no_chat), drawn(clip_chat, clip_plain)))
    box_p, box_c = (d.filter(ImageFilter.MinFilter(3)).getbbox() for d in (phone, clip))  # not a sliver left beside such an edge
    assert box_p and box_c, "the chat is not drawn"
    sides = 2 if mode == "strip" and not moved else 4 if mode != "strip" else 3  # the shade of the rows runs to the edges and melts away below
    assert all(abs(a - b) <= 6 for a, b in list(zip(box_p, box_c))[:sides]), (box_p, box_c)
    apart = ImageChops.difference(phone, clip).histogram()[255]
    assert apart < 0.12 * phone.histogram()[255], (apart, phone.histogram()[255])
    assert not page.errors


def test_chat_on_the_picture_costs_one_question_a_video_and_one_a_clip(page, stream_clip):
    page.click("#vxChat button[data-v='pic']")
    page.wait_for_function("document.getElementById('vxChatHidden').textContent === 'сховано 3 с'")
    assert page.asked == ["find", "watch"] and page.locator("#vxChatSrc button[data-v='pic']").get_attribute("aria-pressed") == "true"
    page.locator("#vxChatHide").evaluate("e => e.click()")
    assert page.evaluate("Vertical.state().opts.chat") == {"mode": "pic", "src": "pic", "all": True}
    page.locator("#vxChatHide").evaluate("e => e.click()")
    page.click("#vxChat button[data-v='replies']")
    page.wait_for_function("document.querySelectorAll('#vxChatList input:checked').length >= 2")
    assert page.evaluate("Vertical.state().opts.chat") == {"mode": "replies", "src": "pic"}
    assert page.locator("#vxChatList b").count() == 0  # no nicks
    page.click("#vxChat button[data-v='strip']")
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('у кліпі')")
    assert page.asked == ["find", "watch", "read"]
    page.click("#vxChatRead")
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('✓')")
    assert page.asked[-1] == "read" and len(page.asked) == 4
    assert not page.errors


def test_frame_of_the_chat_is_dragged_and_measured_again(page, stream_clip):
    page.click("#vxChat button[data-v='pic']")
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('Знайдено')")
    page.click("#vxChatFrame")
    b = page.locator("#vxChatB").bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2 - 60, b["y"] + b["height"] / 2 + 20, steps=4)
    page.mouse.up()
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('Знайдено')")
    page.wait_for_timeout(500)
    box = json.loads(server._pic_chat_path(PROJECT_ID).read_text(encoding="utf-8"))["box"]
    assert box[0] < BOX[0] - 0.02 and box[1] > BOX[1] and abs(box[2] - BOX[2]) < 0.002
    assert page.asked == ["find", "watch", "watch"] and page.evaluate("Vertical.state().opts.stream_cam == null")
    assert not page.errors


def test_no_chat_on_the_picture_is_said_and_the_author_may_frame_it(page, stream_clip, monkeypatch):
    monkeypatch.setattr(picture_chat, "find_box", lambda source, spans, **k: None)
    page.click("#vxChat button[data-v='pic']")
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('не видно')")
    page.click("#vxChatFrame")
    page.locator("#vxChatB").wait_for(state="visible")
    page.wait_for_function("document.getElementById('vxChatPicSt').textContent.includes('Знайдено')")
    assert not page.errors
