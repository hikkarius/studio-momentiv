"""
tests/e2e/test_preview_render_golden.py — «золотий кадр»: what the phone preview shows is what the clip gets.

For a few looks (subtitle styles, a two-line title, a safe zone, a bigger title) the test screenshots the phone
preview at one moment, renders the real 9:16 clip, takes the frame at the same moment and compares where the text is:
every block of text (title lines, subtitle lines) must sit at the same height, with the same height and width,
within a small tolerance. The video is a plain grey picture, so only the text differs from the background.

This catches «у прев'ю одне, у кліпі інше» bugs: letter size, line step, line wrap, plates, glow, how low the text sits.
GOLDEN_SAVE=1 keeps every preview/clip pair in tests/visual/_failures to look at them.
Colours and font smoothing are not compared (browser and libass draw letters a little differently).
"""
import io
import json
import os
import subprocess
from pathlib import Path

import pytest

from backend import db
from tests.e2e.conftest import VIDEO_SEC

Image = pytest.importorskip("PIL.Image")

PID = "e2e_golden"
TITLE = "Золотий кадр"
CLIP_START, CLIP_END = 10.0, 28.0
AT = 2.2  # seconds into the clip: a word is on screen (one word every 0.5 s, each 0.4 s long)
GREY = 0x80

# (name, vertical options). Each look covers something that once looked different in the clip.
LOOKS = [
    ("one-default", {"style": "one", "frame": "blur"}),
    ("ylow-default", {"style": "ylow", "frame": "blur"}),                          # small yellow words, Montserrat Black
    ("ylow-big", {"style": "ylow", "frame": "blur", "size": 1.6}),
    ("hl-big-three-lines", {"style": "hl", "frame": "blur", "size": 1.5}),         # line step (the `font:` shorthand)
    ("hl-sentence-case", {"style": "hl", "frame": "blur", "caps": "cap"}),           # the picked case, not the style's capitals
    ("yellow-low", {"style": "yellow", "frame": "blur", "caps": "low"}),
    ("kar-big", {"style": "kar", "frame": "blur", "size": 1.5}),
    ("gold-big", {"style": "gold", "frame": "blur", "size": 1.5}),
    ("min-big", {"style": "min", "frame": "blur", "size": 1.6}),
    ("pod-three-lines", {"style": "pod", "frame": "blur"}),                         # line step 1.2 vs 1.56
    ("neon-glow", {"style": "neon", "frame": "blur"}),                              # glow size
    ("box-big", {"style": "box", "frame": "blur", "size": 1.4}),                    # wrap: plate padding narrowed the line
    ("box-two-plates-reels", {"style": "box", "frame": "blur", "size": 1.4, "safe": "reels", "pos": 86}),  # one plate per line
    ("one-plate-preset", {"style": "one", "frame": "blur", "preset": "blk"}),
    ("hl-low-85", {"style": "hl", "frame": "blur", "pos": 85}),                     # the slider (max 80) moved the text up
    ("pop-title-two-lines", {"style": "pop", "frame": "blur", "hook": True, "hook_full": True,
                             "hook_text": "Він сказав те, що всі приховують від нас", "hook_size": 1.3}),
    ("title-plate-emoji-word", {"style": "one", "frame": "blur", "hook": True, "hook_full": True,
                                "hook_text": "Куди можна потратити $600 тисяч за один день 😳?", "hook_size": 1.6}),
    ("title-plate-tiktok-low", {"style": "hl", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Це змінило все",
                                "hook_preset": "blk", "hook_size": 2.0, "safe": "tiktok", "pos": 88}),
    ("title-duo-big", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Два кольори заголовка тут",
                       "hook_style": "duo", "hook_size": 2.5}),
    # Artur's real title («Русалочка»): a condensed font, a big size, line gap 0.6, the text 3 words + 1 on the render's wrap
    # (the browser alone wrapped 2 + 2) and the line step of a font whose line height is not Montserrat's
    ("title-duo-one-line", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Два кольори",
                            "hook_style": "duo", "hook_size": 1.43, "hook_pos": 25}),
    ("title-fira-big-tight-lines", {"style": "one", "frame": "blur", "pos": 84, "size": 0.65, "hook": True, "hook_full": True,
                                    "hook_text": "хто така РУСАЛОЧКА XXL?👀", "hook_style": "outline", "hook_size": 2.35, "hook_round": True,
                                    "hook_pos": 38, "hook_font": "fira", "hook_preset": "oy", "hook_ital": True, "hook_color": "FF9F1C",
                                    "hook_lh": 0.6, "safe": "tiktok"}),
    ("title-oswald-wide-lines", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Він сказав те, що всі приховують від нас",
                                 "hook_style": "outline", "hook_size": 1.4, "hook_font": "oswald", "hook_lh": 1.5}),
    ("title-plate-unbounded", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Ніхто не чекав такого кінця історії",
                               "hook_preset": "blk", "hook_size": 1.2, "hook_font": "unbounded", "hook_lh": 0.8}),
    ("title-long-word-shrinks", {"style": "one", "frame": "blur", "hook": True, "hook_full": True,   # the render shrinks it to the frame: so does the preview
                                 "hook_text": "Як Буткевич ловив фальшивомонетчиків", "hook_size": 2.0}),
    # the ready looks of «Швидко» (frontend/js/vx/quick.js), on the plain grey picture
    ("quick-talk", {"style": "hl", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_preset": "wbk", "hook_round": True}),
    ("quick-standup", {"style": "yellow", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_preset": "yel", "hook_round": True}),
    ("quick-stream", {"style": "kar", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_preset": "pur", "hook_round": True}),
    # «Плашка»: the clip's plate was a third smaller than on the phone
    ("plate-one-line", {"style": "one", "frame": "blur", "fx": {"plate": {"on": True, "text": "Одна пісня", "color": "DD3333", "size": 55, "round": 70, "x": 50, "y": 40}}}),
    ("plate-three-lines", {"style": "one", "frame": "blur", "fx": {"plate": {"on": True, "text": "Одна пісня змінила все його життя назавжди", "color": "DD3333", "size": 80, "round": 100, "x": 50, "y": 35}}}),
    ("plate-emoji", {"style": "one", "frame": "blur", "fx": {"plate": {"on": True, "text": "Одна пісня 😳 змінила все його життя 🫢", "color": "111111", "size": 70, "round": 60, "x": 50, "y": 35}}}),
    ("plate-corner", {"style": "one", "frame": "blur", "fx": {"plate": {"on": True, "text": "Одна пісня", "color": "DD3333", "size": 40, "round": 70, "x": 100, "y": 0}}}),
    # fonts whose win and hhea metrics differ: the title stood up to 1 % lower in the clip
    ("title-anton", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Lo perdió todo en un día", "hook_style": "outline",
                     "hook_font": "anton", "hook_size": 1.95, "hook_pos": 17}),
    ("title-bangers", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Le dio todo su dinero a un extraño", "hook_style": "outline",
                       "hook_font": "bangers", "hook_preset": "oy", "hook_size": 1.95, "hook_pos": 17, "hook_lh": 0.75}),
    # ready plates under every kind of subtitles: one round plate per line, on the phone and in the clip
    *[(f"plate-under-{st}", {"style": st, "frame": "blur", "preset": pr, "round": True})
      for st, pr in (("hl", "yel"), ("box", "pur"), ("neon", "pur"), ("pod", "pur"), ("pop", "wbk"), ("min", "blk"))],
    ("title-plates-touch", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Перший рядок\nдругий", "hook_size": 1.4}),
    ("title-underlined", {"style": "one", "frame": "blur", "hook": True, "hook_full": True, "hook_text": "Він усе втратив", "hook_style": "outline",
                          "hook_size": 1.6, "hook_under": True}),
    ("quick-clean", {"style": "min", "frame": "blur"}),
    ("quick-low", {"style": "ylow", "frame": "blur", "size": 0.75, "pos": 82, "hook": True, "hook_text": "Він усе втратив за один день", "hook_style": "outline",
                   "hook_preset": "oy", "hook_font": "fira", "hook_size": 1.5, "hook_ital": True, "hook_round": True, "hook_pos": 46}),
    ("quick-whole-duo", {"style": "one", "frame": "blur", "size": 0.75, "pos": 78, "hook": True, "hook_text": "Він усе втратив за один день",
                         "hook_style": "duo", "hook_font": "oswald", "hook_size": 1.65, "hook_color": "FF9F1C", "hook_round": True, "hook_pos": 13}),
    ("ready-sun", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "white", "hook_preset": "yel", "hook_font": "montserrat", "hook_size": 1.1}),
    ("ready-paper", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "white", "hook_preset": "wbk", "hook_font": "oswald", "hook_size": 1.35, "hook_round": True}),
    ("ready-flame", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "white", "hook_preset": "blk", "hook_font": "russo", "hook_size": 1.15, "hook_plate": "E0261F", "hook_fg": "FFFFFF"}),
    ("ready-red", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "duo", "hook_font": "fira", "hook_size": 1.6, "hook_color": "FF3B30"}),
    ("ready-lime", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "duo", "hook_font": "montserrat", "hook_size": 1.15, "hook_color": "B6FF2E"}),
    ("ready-hand", {"style": "one", "frame": "blur", "hook": True, "hook_text": "Він усе втратив за один день", "hook_pos": 14,
                   "hook_style": "outline", "hook_preset": "ow", "hook_font": "caveat", "hook_size": 1.5}),
]
if os.environ.get("GOLDEN_LOOKS"):  # to try other looks: GOLDEN_LOOKS='[["name", {...}]]'
    LOOKS = json.loads(os.environ["GOLDEN_LOOKS"])

# Tolerances, as shares of the phone's height / width
EDGE_Y = 0.012
EDGE_X = 0.025


@pytest.fixture(scope="module")
def golden(studio):
    """A ready project on a plain grey video with one clip «В роботі»."""
    video = Path(studio["video"]).with_name("grey.mp4")
    if not video.exists():
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{GREY:02x}{GREY:02x}{GREY:02x}:size=1280x720:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=300", "-t", str(VIDEO_SEC),
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "32k", str(video)],
                       check=True, timeout=120)
    if db.get_project(PID):
        db.delete_project(PID)
    db.create_project(PID, TITLE, str(video), VIDEO_SEC)
    db.save_candidate_clips(PID, [{"start": CLIP_START, "end": CLIP_END, "score": 90, "title": "Кадр", "reason": "", "caption": "",
                                   "hashtags": []}])
    db.update_project_status(PID, "ready")
    idx = db.get_candidate_clips(PID)[0]["clip_index"]
    db.update_clip_fields(PID, idx, review_status="keep")
    yield idx
    db.delete_project(PID)


def _preview_shot(page, studio, idx, safe=None, title=TITLE):
    # the safe zone is remembered by the browser and applies to every clip opened (safe_zone.js)
    js = f"localStorage.setItem('studio-vx-safe', '{safe}')" if safe else "localStorage.removeItem('studio-vx-safe')"
    page.add_init_script(js)
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text=title).click()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.wait_for_function("Vertical.state().words > 0")
    page.keyboard.press("f")  # the big preview: more pixels to compare
    page.wait_for_function("document.querySelector('.vx-screen').classList.contains('fs')")
    # only the picture and the text: no guides, buttons or safe-zone shading (they are not in the clip)
    page.add_style_tag(content="#vxSafe,#vxSafeNote,#vxGuides,#vxFsBtn,#vxBigPlay,#vxBusy,#vxTSel,#vxPart,#vxMusicBadge"
                               ",.vx-sel,#vxFitBox{display:none!important} #vxPlate{outline:none!important} #vxPhone{outline:none!important;box-shadow:none!important;border-radius:0!important}")
    page.evaluate(f"""async () => {{
        const v = document.getElementById('edVideo');
        v.pause();
        v.currentTime = {CLIP_START + AT};
        await new Promise((r) => v.addEventListener('seeked', r, {{ once: true }}));
    }}""")
    page.wait_for_function("document.getElementById('vxCap').textContent.trim().length > 0", timeout=8000)
    page.wait_for_timeout(400)  # fonts and the canvas settle
    return Image.open(io.BytesIO(page.locator("#vxPhone").screenshot())).convert("RGB")


def _render_frame(page, studio, idx, size, pid=None):
    base = f"{studio['url']}/api/projects/{pid or PID}/clips/{idx}/vertical?subs=true"
    r = page.request.post(base, timeout=180000)
    assert r.ok, r.text()
    data = page.request.get(base, timeout=180000).body()
    png = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(AT), "-i", "pipe:0", "-frames:v", "1", "-f", "image2pipe",
                          "-vcodec", "png", "pipe:1"], input=data, capture_output=True, timeout=120).stdout
    if not png:  # some ffmpeg builds cannot seek in a pipe: go through a file
        tmp = Path(studio["video"]).with_name(f"golden_{idx}.mp4")
        tmp.write_bytes(data)
        png = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(AT), "-i", str(tmp), "-frames:v", "1", "-f", "image2pipe",
                              "-vcodec", "png", "pipe:1"], capture_output=True, timeout=120).stdout
    img = Image.open(io.BytesIO(png)).convert("RGB")
    assert img.size == (1080, 1920)
    return img.resize(size, Image.LANCZOS)


def _text_mask(img):
    """Pixels clearly unlike the grey background: letters, their outline, plates."""
    w, h = img.size
    px = img.load()
    return [[max(abs(c - GREY) for c in px[x, y]) > 60 for x in range(w)] for y in range(h)]


def text_blocks(img):
    """Blocks of text as (top, bottom, left, right), shares of the picture, top to bottom."""
    w, h = img.size
    mask = _text_mask(img)
    edge = max(2, int(w * 0.01))  # the phone's 1 px border line is no text
    rows = [sum(r[edge:w - edge]) for r in mask]
    min_row = max(2, int(w * 0.004))
    gap = max(2, int(h * 0.006))
    blocks, start, last = [], None, None
    for y, n in enumerate(rows):
        if n >= min_row:
            if start is None:
                start = y
            elif y - last > gap:
                blocks.append((start, last))
                start = y
            last = y
    if start is not None:
        blocks.append((start, last))
    out = []
    for a, b in blocks:
        if b - a < h * 0.008:
            continue  # a stray line of pixels, not text
        xs = [x for x in range(edge, w - edge) if any(mask[y][x] for y in range(a, b + 1))]
        if not xs:
            continue
        out.append((a / h, b / h, xs[0] / w, xs[-1] / w))
    return out


def _describe(blocks):
    return "; ".join(f"y {t:.3f}–{b:.3f}, x {l:.3f}–{r:.3f}" for t, b, l, r in blocks) or "немає тексту"


@pytest.mark.parametrize("name,opts", LOOKS, ids=[n for n, _ in LOOKS])
def test_preview_frame_matches_rendered_frame(page, studio, golden, name, opts):
    idx = golden
    r = page.request.patch(f"{studio['url']}/api/projects/{PID}/clips/{idx}", data={"vertical_opts": opts})
    assert r.ok, r.text()
    preview = _preview_shot(page, studio, idx, opts.get("safe"))
    page.wait_for_timeout(800)  # the page may save the clip once more after opening: render what it holds
    rendered = _render_frame(page, studio, idx, preview.size)
    pb, rb = text_blocks(preview), text_blocks(rendered)
    debug = Path(__file__).resolve().parent.parent / "visual" / "_failures"
    msg = f"{name}: preview [{_describe(pb)}] vs clip [{_describe(rb)}]"
    ok = len(pb) == len(rb) and len(pb) > 0 and all(
        abs(p[0] - q[0]) <= EDGE_Y and abs(p[1] - q[1]) <= EDGE_Y and abs(p[2] - q[2]) <= EDGE_X and abs(p[3] - q[3]) <= EDGE_X
        for p, q in zip(pb, rb))
    if not ok or os.environ.get("GOLDEN_SAVE"):  # GOLDEN_SAVE=1 keeps every pair, to look at them
        debug.mkdir(exist_ok=True)
        side = Image.new("RGB", (preview.width * 2 + 10, preview.height), "white")
        side.paste(preview, (0, 0))
        side.paste(rendered, (preview.width + 10, 0))
        side.save(debug / f"golden-{name}.png")
    assert ok, msg
    if opts.get("hook"):
        assert len(pb) >= 2, f"{name}: the title and the subtitles should both be there: {msg}"
    assert not page.errors


@pytest.mark.parametrize("opts,at,shown", [
    ({"hook": True, "hook_sec": 5}, 4.0, True),    # «Перші 5 с»
    ({"hook": True, "hook_sec": 5}, 5.5, False),
    ({"hook": True}, 4.0, False),                  # «Перші 3 с»: no hook_sec key at all
    ({"hook": True}, 2.0, True),
])
def test_title_duration_in_preview(page, studio, golden, opts, at, shown):
    idx = golden
    r = page.request.patch(f"{studio['url']}/api/projects/{PID}/clips/{idx}", data={"vertical_opts": {"style": "one", "frame": "blur", **opts}})
    assert r.ok, r.text()
    _preview_shot(page, studio, idx)
    page.evaluate(f"""async () => {{
        const v = document.getElementById('edVideo');
        v.currentTime = {CLIP_START + at};
        await new Promise((r) => v.addEventListener('seeked', r, {{ once: true }}));
    }}""")
    page.wait_for_timeout(400)
    assert page.locator("#vxHook").is_hidden() == (not shown)
    saved = next(c for c in db.get_candidate_clips(PID) if c["clip_index"] == idx)
    vo = saved.get("vertical_opts") or {}
    if isinstance(vo, str):
        vo = json.loads(vo)
    assert ("hook_sec" in vo) == ("hook_sec" in opts)


@pytest.mark.parametrize("fx", [{}, {"color": {"on": True, "preset": "warm", "powers": {"warm": 100}}},
                                {"color": {"on": True, "preset": "cinema", "powers": {"cinema": 100}}}], ids=["plain", "warm", "cinema"])
def test_colours_and_blurred_background_match(page, studio, golden, fx):
    """The picture itself on a coloured video: the «Колір» looks and the darkened blurred background are the clip's."""
    # softer than the pure TV bars: those leave the video's colour range, are cut off a little differently and are not found in footage
    pid, title = "e2e_golden_col", "Кольоровий кадр"
    video = Path(studio["video"]).with_name("colour.mp4")
    if not video.exists():
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "smptehdbars=size=1280x720:rate=25,hue=s=0.55", "-f", "lavfi", "-i", "sine=frequency=300",
                        "-t", str(VIDEO_SEC), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
                        "-color_trc", "bt709", "-c:a", "aac", "-b:a", "32k", str(video)], check=True, timeout=120)
    db.create_project(pid, title, str(video), VIDEO_SEC)
    try:
        db.save_candidate_clips(pid, [{"start": CLIP_START, "end": CLIP_END, "score": 90, "title": "Кадр", "reason": "", "caption": "", "hashtags": []}])
        db.update_project_status(pid, "ready")
        idx = db.get_candidate_clips(pid)[0]["clip_index"]
        db.update_clip_fields(pid, idx, review_status="keep", vertical_opts={"style": "one", "frame": "blur", "fx": fx})
        preview = _preview_shot(page, studio, idx, title=title)
        page.wait_for_timeout(800)
        rendered = _render_frame(page, studio, idx, preview.size, pid)
        small = [i.resize((9, 16), Image.BOX) for i in (preview, rendered)]
        cells = [(x, y) for y in range(16) for x in range(9) if y not in (12, 13)]  # the subtitles stand there
        diffs = [max(abs(a - b) for a, b in zip(small[0].getpixel(c), small[1].getpixel(c))) for c in cells]
        assert sum(diffs) / len(diffs) < 8, f"mean {sum(diffs) / len(diffs):.1f}, worst {max(diffs)} at {cells[diffs.index(max(diffs))]}"
    finally:
        db.delete_project(pid)
