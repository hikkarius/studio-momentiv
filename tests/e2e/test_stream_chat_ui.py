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

import stream_chat
import streamer
from backend import db, server
from tests.e2e.conftest import PROJECT_ID, drop_stream_file
from tests.e2e.test_ui import keep_first_clip, open_editor

Image = pytest.importorskip("PIL.Image")
LINK = "https://www.twitch.tv/videos/123456789"
TEXTS = ["++++", "плюс, я б пішов", "та він її не слухає 😂", "ПЛЮС", "а що це взагалі за гра така?", "ого, оце поворот!", "дай їй уже спокій, вона втомилась"]


def _clean():
    drop_stream_file()
    server._chat_path(PROJECT_ID).unlink(missing_ok=True)


@pytest.fixture
def stream_clip(page, studio, project, monkeypatch):
    _clean()
    monkeypatch.setattr(streamer, "detect_webcam", lambda source, **k: {"cam": [0.02, 0.05, 0.3, 0.34], "face": [0.17, 0.2], "w": 320, "h": 180, "note": ""})
    monkeypatch.setattr(stream_chat, "source_info", lambda link, **k: {"duration": db.get_project(PROJECT_ID)["duration"], "url": "", "headers": {}})
    monkeypatch.setattr(stream_chat, "read_window", lambda link, a, b: (
        [stream_chat._message(f"m{i}", i * 1.7, f"viewer{i % 9}", None, TEXTS[i % len(TEXTS)]) for i in range(300) if a <= i * 1.7 < b], [a, b]))
    keep_first_clip()
    clip = db.get_candidate_clips(PROJECT_ID)[0]
    db.update_clip_fields(PROJECT_ID, clip["clip_index"], vertical_opts={"frame": "stream", "style": "one"})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("typeof Vertical !== 'undefined' && Vertical.state().opts && Vertical.state().opts.frame === 'stream' && Vertical.state().stream", timeout=30000)
    if page.locator("#vxStreamModal").is_visible():
        page.click("#vxSmOk")
    page.click("#vxTabs button[data-t='frame']")
    yield clip
    _clean()


def _find(page, mode):
    page.click(f"#vxChat button[data-v='{mode}']")
    page.fill("#vxChatUrl", LINK)
    page.click("#vxChatFind")
    page.wait_for_function("document.getElementById('vxChatSt').textContent.includes('у кліпі')")


def test_link_then_replies_with_ticks(page, stream_clip):
    assert page.locator("#vxChatMore").is_hidden()
    page.click("#vxChat button[data-v='replies']")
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
    page.click("#vxChat button[data-v='']")
    assert page.evaluate("'chat' in Vertical.state().opts") is False
    page.keyboard.press("Control+z")
    page.wait_for_function("(Vertical.state().opts.chat || {}).mode === 'replies'")
    assert not page.errors


@pytest.mark.parametrize("layout", ["top", "full", "pip"])
@pytest.mark.parametrize("mode", ["strip", "replies"])
def test_the_clip_shows_the_chat_as_the_phone_does(page, studio, stream_clip, mode, layout, tmp_path):
    page.click(f"#vxLay button[data-v='{layout}']")
    _find(page, mode)
    page.wait_for_function("document.getElementById('vxBusy').hidden")
    at = 6.0
    if mode == "replies":
        at = page.evaluate("fetch(`/api/projects/%s/clips/%s/stream-chat`).then(r => r.json()).then(d => d.messages.find(m => m.id === d.picks[1]).at)" % (PROJECT_ID, stream_clip["clip_index"])) + 0.6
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
    page.click("#vxChat button[data-v='']")
    page.wait_for_timeout(900)
    no_chat, (clip_plain, second) = shot(), render()
    assert Path(first).name != Path(second).name
    if os.environ.get("GOLDEN_SAVE"):
        out = Path(os.environ["GOLDEN_SAVE"])
        both = Image.new("RGB", (1080, 960))
        both.paste(with_chat, (0, 0)); both.paste(clip_chat, (540, 0)); both.save(out / f"chat-{mode}-{layout}.png")

    from PIL import ImageChops, ImageFilter

    def drawn(a, b, level=60):
        r, g, b = ImageChops.difference(a, b).split()
        return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > level else 0)
    # the browser and ffmpeg draw the sharp edges of the test picture a little differently: these places say nothing about the chat
    same = ImageChops.invert(drawn(no_chat, clip_plain, 25).filter(ImageFilter.MaxFilter(7)))
    phone, clip = (ImageChops.multiply(d, same) for d in (drawn(with_chat, no_chat), drawn(clip_chat, clip_plain)))
    box_p, box_c = (d.filter(ImageFilter.MinFilter(3)).getbbox() for d in (phone, clip))  # not a sliver left beside such an edge
    assert box_p and box_c, "the chat is not drawn"
    sides = 4 if mode == "replies" else 2  # the shade of the rows runs to the edges and melts away below
    assert all(abs(a - b) <= 6 for a, b in list(zip(box_p, box_c))[:sides]), (box_p, box_c)
    apart = ImageChops.difference(phone, clip).histogram()[255]
    assert apart < 0.12 * phone.histogram()[255], (apart, phone.histogram()[255])
    assert not page.errors
