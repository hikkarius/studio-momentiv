"""
tests/test_vertical_render.py — vertical 9:16 clips: captions (.ass), face-based framing plan,
ffmpeg filter graph, option cleaning, a real (tiny) render, and the API endpoints.
"""
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import pauses
import vertical_render as vr
from backend import db, server
from backend.server import app

client = TestClient(app)

WORDS = [
    {"start": 10.0, "end": 10.3, "word": "Чи"},
    {"start": 10.3, "end": 10.6, "word": "можна"},
    {"start": 10.6, "end": 11.0, "word": "стати"},
    {"start": 11.0, "end": 11.8, "word": "мільйонером"},
    {"start": 11.8, "end": 12.3, "word": "чесно?"},
    {"start": 13.5, "end": 13.9, "word": "90"},
    {"start": 13.9, "end": 14.4, "word": "відсотків"},
]


# ─── Captions ────────────────────────────────────────────────────────────────

def test_clip_words_relative_times_and_edits():
    words = vr.clip_words(WORDS, 10.0, 14.0, edits={"10.30": {"w": "МОЖНА"}, "10.60": {"w": ""}, "10.00": {"k": True}})
    texts = [w["word"] for w in words]
    assert texts == ["Чи", "МОЖНА", "мільйонером", "чесно?", "90"]  # "стати" deleted, "відсотків" outside
    assert words[0]["start"] == 0.0 and words[0]["key"] is True
    assert words[0]["id"] == "10.00"
    assert next(w for w in words if w["word"] == "90")["key"] is True  # numbers are key words
    assert next(w for w in words if w["word"] == "мільйонером")["key"] is True  # long word


def test_chunk_words_breaks_on_pause_and_sentence_end():
    words = vr.clip_words(WORDS, 10.0, 15.0)
    chunks = vr.chunk_words(words, 3, 30)
    assert [len(c) for c in chunks] == [3, 2, 2]  # 3 max, then "чесно?" ends sentence, pause before "90"


@pytest.mark.parametrize("style", list(vr.CAPTION_STYLES))
def test_build_ass_every_style(style):
    words = vr.clip_words(WORDS, 10.0, 15.0)
    ass = vr.build_ass(words, 5.0, style, None, hook="Чесний бізнес")
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    assert vr.CAPTION_STYLES[style].font in ass
    assert ass.count("Dialogue:") >= 3
    assert "ЧЕСНИЙ БІЗНЕС" in ass  # hook title on top
    if vr.CAPTION_STYLES[style].upper:
        assert "МІЛЬЙОНЕРОМ" in ass


def test_build_ass_highlight_has_plate_layer_and_position():
    words = vr.clip_words(WORDS, 10.0, 12.5)
    ass = vr.build_ass(words, 2.5, "hl", pos_pct=50)
    assert "Style: Shape" in ass
    assert "\\pos(540,960)" in ass
    # one text event + one drawn plate per word
    assert sum(1 for l in ass.splitlines() if l.startswith("Dialogue: 2,")) == 5
    assert sum(1 for l in ass.splitlines() if l.startswith("Dialogue: 1,") and "\\p1" in l) == 5


def test_text_width_matches_libass_measurement():
    # measured with ffmpeg/libass: «ЧЕСНИЙ БІЗНЕС ЙОГО» at 100 → 788 px Montserrat Black, 736 px Rubik Bold
    assert abs(vr.text_width("Montserrat Black", False, "ЧЕСНИЙ БІЗНЕС ЙОГО", 100) - 788) < 3
    assert abs(vr.text_width("Rubik", True, "ЧЕСНИЙ БІЗНЕС ЙОГО", 100) - 736) < 3
    assert vr.text_width("Nope", False, "abc", 100) == 180  # unknown font → rough estimate


def test_wrap_lines_breaks_long_chunks():
    assert vr.wrap_lines([400, 400, 400], 20, 900) == [[0, 1], [2]]
    assert vr.wrap_lines([1000], 20, 900) == [[0]]


def test_rounded_plates_and_edges():
    words = vr.clip_words(WORDS, 10.0, 12.5)
    square = vr.build_ass(words, 2.5, "hl")
    rnd = vr.build_ass(words, 2.5, "hl", round_plates=True, stroke="FFFFFF")
    assert " b " not in square.split("[Events]")[1] and " b " in rnd  # bezier corners only when rounded
    assert "\\bord" in rnd and "\\3c&H00FFFFFF" in rnd  # white plate edge
    t = vr.build_ass(words, 2.5, "kar", stroke="FFFFFF", text_color="FFE14D")
    assert ",&H00000000,&H80000000," in vr.build_ass(words, 2.5, "kar", stroke="FFFFFF").split("Style: Txt")[1].split("\n")[0]
    assert "Style: Txt,Rubik Black" in t and ",&H00FFFFFF,&H80000000," in t.split("Style: Txt")[1].split("\n")[0]
    h = vr.build_ass(words, 2.5, "none", hook="Дуже довгий заголовок який точно не влізе в один рядок на екрані і ще трохи довшого тексту",
                     hook_round=True, hook_stroke="000000", hook_style="white")
    assert h.count(",Hook,,") >= 3  # wrapped by measured width: one event per row
    hp = [l for l in h.splitlines() if l.startswith("Dialogue: 3,") or l.startswith("Dialogue: 4,")]
    assert len(hp) == 2 and all("\\p1" in l for l in hp)  # ONE merged shape for the whole title: edge + fill, never one per line
    assert all(l.count("m ") >= 3 for l in hp)  # ...made of the sub-shapes of every line


def test_build_ass_escapes_braces():
    ass = vr.build_ass([{"start": 0, "end": 1, "word": "{\\b1}x", "key": False}], 1.0, "box")
    assert "{\\b1}x" not in ass and "(/b1)x" in ass


# ─── Framing plan ────────────────────────────────────────────────────────────

def _faces(samples, w=1920, h=1080):
    return {"w": w, "h": h, "samples": samples}


def test_plan_track_follows_face_and_cuts_on_speaker_change():
    s = [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]
    s += [[5 + i * 0.25, [[0.25, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]
    lay = vr.plan_layout(_faces(s), "auto", 10)
    assert lay.kind == "track"
    assert abs(lay.keyframes[0][1] - 0.7) < 0.01
    assert abs(lay.keyframes[-1][1] - 0.25) < 0.01
    t_cut = [k for k in lay.keyframes if abs(k[1] - 0.25) < 0.01][0][0]
    assert 4.9 <= t_cut <= 5.2  # hard cut, not a slow pan


def test_plan_switches_exactly_on_camera_cuts_and_never_slides_inside_a_shot():
    s = [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]           # shot 1: person right
    s += [[5 + i * 0.25, [[0.25, 0.3, 0.1, 0.2, 0.9]]] for i in range(8)]      # shot 2 from 5.13 s: person left
    s += [[7 + i * 0.25, [[0.45, 0.3, 0.1, 0.2, 0.9]]] for i in range(12)]     # same shot, person moves right
    lay = vr.plan_layout({"w": 1920, "h": 1080, "samples": s, "cuts": [5.13]}, "track", 10)
    keys = lay.keyframes
    def x_at(t):  # same easing as the render and the preview
        for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
            if t0 <= t < t1:
                u = (t - t0) / (t1 - t0)
                return x0 + (x1 - x0) * u * u * (3 - 2 * u)
        return keys[-1][1] if t >= keys[-1][0] else keys[0][1]
    assert abs(x_at(5.13) - 0.25) < 0.005          # the cut frame already shows the new person
    assert abs(x_at(5.13 - 1 / 30) - 0.7) < 0.005  # the frame before still shows the old one
    move = [(t0, t1) for (t0, x0), (t1, x1) in zip(keys, keys[1:]) if abs(x0 - 0.25) < 0.01 and abs(x1 - 0.45) < 0.01]
    assert move and move[0][1] - move[0][0] < 1 / 30                            # a jump within one frame, no slide
    assert 7.0 <= move[0][1] <= 7.3
    moving = [(t0, t1) for (t0, x0), (t1, x1) in zip(keys, keys[1:]) if abs(x1 - x0) > 0.005 and t1 - t0 > 1 / 30]
    assert not moving                                                            # nothing slides anywhere


def test_split_ignores_background_people_and_edited_multicam():
    # Wide shot: main person + small background person; close-up of another person alone.
    wide = [[0.29, 0.4, 0.06, 0.15, 0.9], [0.84, 0.4, 0.035, 0.09, 0.9]]
    s = [[i * 0.25, wide] for i in range(20)] + [[5 + i * 0.25, [[0.66, 0.35, 0.09, 0.3, 0.9]]] for i in range(20)]
    lay = vr.plan_layout({"w": 1920, "h": 1080, "samples": s, "cuts": [5.0]}, "split", 10)
    assert lay.kind == "track" and lay.note


def test_plan_ignores_small_background_faces_and_jitter():
    s = []
    for i in range(40):
        jitter = 0.02 if i % 2 else -0.02
        s.append([i * 0.25, [[0.6 + jitter, 0.3, 0.1, 0.2, 0.9], [0.05, 0.6, 0.03, 0.05, 0.8]]])
    lay = vr.plan_layout(_faces(s), "auto", 10)
    assert lay.kind == "track"
    assert len(lay.keyframes) == 1  # camera holds still


def test_plan_split_for_two_people():
    s = [[i * 0.25, [[0.25, 0.35, 0.09, 0.18, 0.9], [0.75, 0.35, 0.09, 0.18, 0.9]]] for i in range(20)]
    lay = vr.plan_layout(_faces(s), "auto", 5)
    assert lay.kind == "split"
    assert lay.split[0][0] < lay.split[1][0]


def test_plan_blur_when_no_faces_and_explicit_modes():
    s = [[i * 0.25, []] for i in range(20)]
    assert vr.plan_layout(_faces(s), "auto", 5).kind == "blur"
    assert vr.plan_layout(_faces(s), "track", 5).kind == "center"
    one = [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]
    lay = vr.plan_layout(_faces(one), "split", 5)
    assert lay.kind == "track" and lay.note
    assert vr.plan_layout(_faces(one), "blur", 5).kind == "blur"


def test_plan_vertical_source_needs_no_crop():
    lay = vr.plan_layout(_faces([[0, []]], w=1080, h=1920), "auto", 5)
    assert lay.kind == "center"


def test_x_expr_is_flat_piecewise_linear():
    expr = vr._x_expr([(0.0, 0.5), (2.0, 0.5), (2.6, 0.7)], 1920, 606)
    assert expr.startswith("657.0")
    assert "(clip((t-2.000)/0.600,0,1))*(clip((t-2.000)/0.600,0,1))*(3-2*" in expr  # eased
    assert "if(" not in expr


def test_video_filter_variants():
    track = vr.video_filter(vr.Layout("track", [(0, 0.5)]), 1920, 1080, "subs.ass", "../../frontend/fonts")
    assert "crop=606:1080" in track and "ass=subs.ass:fontsdir=../../frontend/fonts[v]" in track
    blur = vr.video_filter(vr.Layout("blur"), 1920, 1080, None, "f")
    assert "boxblur" in blur and blur.endswith("null[v]")
    split = vr.video_filter(vr.Layout("split", split=[(0.25, 0.3, 0.62), (0.75, 0.3, 0.62)]), 1920, 1080, None, "f")
    assert "vstack" in split


def test_normalize_opts():
    o = vr.normalize_opts({"style": "bad", "frame": "zzz", "pos": "200", "hook": 1,
                           "edits": {"12.30": {"w": "слово", "k": True}, "oops": {"w": "x"}, "1.5": {"w": "y"}}})
    assert o["style"] == vr.DEFAULT_STYLE and o["frame"] == "auto" and o["pos"] == 85.0 and o["hook"] is True
    assert o["edits"] == {"12.30": {"w": "слово", "k": True}}
    assert vr.normalize_opts({"style": "none"})["style"] == "none"


def test_default_height_is_the_same_in_the_preview_and_the_render():
    js = (Path(vr.__file__).parent / "frontend" / "js" / "vertical.js").read_text(encoding="utf-8")
    shown = {m[0]: int(m[1]) for m in re.findall(r'\{ id: "(\w+)", name: [^\n]*?pos: (\d+)', js)}
    assert shown == {s.id: s.default_pos for s in vr.CAPTION_STYLES.values()}


def test_new_default_height_renders_again_only_clips_without_their_own(monkeypatch):
    own, none = vr.normalize_opts({"pos": 70}), vr.normalize_opts({})
    a, b, clean = vr.cache_key(1, 20, own, True), vr.cache_key(1, 20, none, True), vr.cache_key(1, 20, none, False)
    monkeypatch.setattr(vr.CaptionStyle, "default_pos", 60)
    assert vr.cache_key(1, 20, own, True) == a
    assert vr.cache_key(1, 20, none, True) != b
    assert vr.cache_key(1, 20, none, False) == clean


def test_cache_key_changes_with_settings():
    a = vr.cache_key(1, 20, vr.normalize_opts({}), True)
    assert a == vr.cache_key(1, 20, vr.normalize_opts({}), True)
    assert a != vr.cache_key(1, 21, vr.normalize_opts({}), True)
    assert a != vr.cache_key(1, 20, vr.normalize_opts({"style": "one"}), True)
    assert a != vr.cache_key(1, 20, vr.normalize_opts({}), False)


# ─── Real render (needs ffmpeg with libass) ──────────────────────────────────

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def _make_video(path: Path, seconds: int = 2):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=25:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(path)], check=True)


@needs_ffmpeg
@pytest.mark.parametrize("layout", [vr.Layout("track", [(0, 0.3), (1.0, 0.3), (1.5, 0.7)]), vr.Layout("blur"),
                                    vr.Layout("split", split=[(0.3, 0.4, 0.62), (0.7, 0.4, 0.62)])])
def test_render_vertical_real(tmp_path, layout):
    src = tmp_path / "src.mp4"
    _make_video(src)
    words = vr.clip_words([{"start": 0.1, "end": 0.6, "word": "Привіт"}, {"start": 0.6, "end": 1.2, "word": "світ"}], 0, 2)
    out = tmp_path / "out" / "v.mp4"
    vr.render_vertical(str(src), 0, 2, str(out), layout, vr.build_ass(words, 2, "hl"))
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip()
    assert info == "1080,1920"
    assert not list(out.parent.glob("tmp_*"))


# ─── API ─────────────────────────────────────────────────────────────────────

def _project_with_clip(tmp_path):
    pid = f"vert_{uuid.uuid4().hex[:8]}"
    src = tmp_path / "source.mp4"
    src.write_bytes(b"x" * 2000)
    db.create_project(pid, "Тест", str(src), 60.0)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 15.0, "title": "ЧЕСНИЙ БІЗНЕС", "hook": "h", "reason": "r", "score": 90}])
    clip = db.get_candidate_clips(pid)[0]
    return pid, clip["clip_index"], src


def test_patch_vertical_opts_is_saved_cleaned(tmp_path):
    pid, idx, _ = _project_with_clip(tmp_path)
    assert db.get_candidate_clips(pid)[0]["vertical_opts"] == {}
    r = client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"style": "one", "frame": "track", "pos": 60,
                                                                                  "edits": {"10.30": {"w": "МОЖНА"}}}})
    assert r.status_code == 200
    vo = db.get_candidate_clips(pid)[0]["vertical_opts"]
    assert vo["style"] == "one" and vo["frame"] == "track" and vo["pos"] == 60.0 and vo["edits"]["10.30"]["w"] == "МОЖНА"


def test_vertical_plan_and_render_endpoints(tmp_path, monkeypatch):
    pid, idx, src = _project_with_clip(tmp_path)
    faces = {"w": 1920, "h": 1080, "samples": [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]}
    calls = {"detect": 0, "render": 0}

    def fake_detect(*a, **k):
        calls["detect"] += 1
        return faces

    def fake_render(source, start, end, output_path, layout, ass_text, has_nvenc=False, timeout=900, cuts_rel=None, fx=None, plate_pic=None, **_extra):
        calls["render"] += 1
        assert layout.kind == "track" and (ass_text is None or "МОЖНА" in ass_text)
        Path(output_path).write_bytes(b"mp4" * 1000)
        return output_path

    monkeypatch.setattr(vr, "detect_faces", fake_detect)
    monkeypatch.setattr(vr, "render_vertical", fake_render)
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], WORDS, "uk"))
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"edits": {"10.30": {"w": "можна!"}}}})

    plan = client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan").json()
    assert plan["layout"]["kind"] == "track"
    assert [w["word"] for w in plan["words"]][:2] == ["Чи", "можна!"]
    client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan")
    assert calls["detect"] == 1  # faces cached on disk

    r = client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=true")
    assert r.status_code == 200 and r.json()["filename"].endswith(" 9x16.mp4")
    d = client.get(f"/api/projects/{pid}/clips/{idx}/vertical?subs=true")
    assert d.status_code == 200 and d.headers["content-type"] == "video/mp4"
    assert calls["render"] == 1  # second request served from cache
    client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=false")
    assert calls["render"] == 2

    # ZIP of kept clips in the background
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"review_status": "keep"})
    job = client.post(f"/api/projects/{pid}/export-vertical-zip", json={"subs": True}).json()
    import time
    for _ in range(50):
        st = client.get(f"/api/vertical-jobs/{job['id']}").json()
        if st["status"] != "running":
            break
        time.sleep(0.05)
    assert st["status"] == "completed" and st["done"] == 1 and st["total"] == 1
    z = client.get(f"/api/vertical-jobs/{job['id']}/file")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"


def test_vertical_zip_without_kept_clips(tmp_path):
    pid, _, _ = _project_with_clip(tmp_path)
    r = client.post(f"/api/projects/{pid}/export-vertical-zip", json={})
    assert r.status_code == 400


def test_build_ass_size_colours_and_title_variants():
    words = vr.clip_words(WORDS, 10.0, 12.5)
    base = vr.build_ass(words, 2.5, "hl")
    big = vr.build_ass(words, 2.5, "hl", size=1.5, accent="FF4D4D", text_color="FFE14D")
    assert "Montserrat Black,100," in base and "Montserrat Black,150," in big
    assert "&H004D4DFF" in big                       # red plate behind the active word (ASS is BGR)
    assert "Style: Txt,Montserrat Black,150,&H004DE1FF" in big  # yellow text
    for hs in vr.HOOK_STYLES:
        ass = vr.build_ass(words, 2.5, "box", hook="Мій заголовок", hook_style=hs, hook_size=1.5, hook_sec=None)
        line = next(l for l in ass.splitlines() if ",Hook," in l and l.startswith("Dialogue"))
        assert "0:00:02.50" in line and "МІЙ ЗАГОЛОВОК" in line and "\\fad" not in line  # whole clip
        assert ("Montserrat Black,90," in ass) or ("Montserrat Black,108," in ass)


def test_normalize_new_opts():
    o = vr.normalize_opts({"size": 9, "hook_size": "1.4", "color": "#ff4d4d", "text": "not a colour", "hook_text": "  Привіт ",
                           "hook_style": "black", "hook_full": 1})
    assert o["size"] == 1.6 and o["hook_size"] == 1.4 and o["color"] == "FF4D4D" and o["text"] is None
    assert o["hook_text"] == "Привіт" and o["hook_style"] == "black" and o["hook_full"] is True
    d = vr.normalize_opts({})
    assert d["hook_style"] == "white" and d["size"] == 1.0 and d["color"] is None
    assert vr.cache_key(0, 5, vr.normalize_opts({"hook": True}), True, "A") != vr.cache_key(0, 5, vr.normalize_opts({"hook": True, "hook_text": "B"}), True, "A")


def test_normalize_plate_opts():
    o = vr.normalize_opts({"round": 1, "stroke": "#ffffff", "hook_round": True, "hook_stroke": "123456"})
    assert o["round"] is True and o["stroke"] is None and o["hook_round"] is True and o["hook_stroke"] is None
    d = vr.normalize_opts({})
    assert d["round"] is False and d["stroke"] is None


def test_hook_position():
    a = vr.build_ass([], 2.0, "none", hook="Заголовок")
    b = vr.build_ass([], 2.0, "none", hook="Заголовок", hook_pos=50)
    assert "\\pos(540,190)" in a and "\\pos(540,960)" in b
    assert vr.normalize_opts({"hook_pos": 120})["hook_pos"] == 80.0 and vr.normalize_opts({})["hook_pos"] is None


ARTUR_TITLE = {"hook": True, "hook_text": "хто така РУСАЛОЧКА XXL?👀", "hook_style": "outline", "hook_size": 2.35, "hook_font": "fira",
               "hook_preset": "oy", "hook_ital": True, "hook_lh": 0.6, "hook_pos": 38.0, "safe": "tiktok"}


def _hook_rows(ass):
    """(y of the line, the text) of every Hook event, top to bottom."""
    rows = []
    for ln in ass.splitlines():
        if ln.startswith("Dialogue:") and ",Hook," in ln:
            y = int(ln.split("\\pos(540,")[1].split(")")[0])
            rows.append((y, ln.rsplit("}", 1)[1]))
    return rows


def test_hook_lines_are_the_ones_the_render_draws():
    """The phone preview breaks the title where hook_lines() says; the .ass must hold the very same lines."""
    o = vr.normalize_opts(ARTUR_TITLE)
    lines = vr.hook_lines(o["hook_text"], o, 38.0)
    assert lines == [3, 1]  # «хто така РУСАЛОЧКА» / «XXL?👀»: the browser alone broke it 2 + 2
    ass = vr.build_ass([], 3.0, "one", hook=o["hook_text"], hook_sec=None, hook_style=o["hook_style"], hook_size=o["hook_size"],
                       hook_font="fira", hook_preset="oy", hook_italic=True, hook_lh=0.6, hook_pos=38.0, safe="tiktok")
    rows = _hook_rows(ass)
    assert len(rows) == 2 and len(rows[0][1].split()) == 3  # the emoji row is drawn as a blank mark: only the count matters


def test_hook_line_step_follows_the_letter_size_not_the_font_line_height():
    """The preview's line step is CSS 1.56 × the letter size × the gap setting; a font with a lower libass line height (Fira 1.2)
    used to get a step 23 % shorter and sit lower/higher than the preview."""
    for font, lh in (("fira", 0.6), ("fira", 1.0), ("montserrat", 1.0), ("oswald", 1.5), ("unbounded", 0.8)):
        info = {}
        ass = vr.build_ass([], 3.0, "one", hook="один два три чотири п'ять шість сім вісім дев'ять десять", hook_sec=None, hook_style="outline",
                           hook_size=1.0, hook_font=font, hook_lh=lh, hook_pos=20.0, info=info)
        ys = [y for y, _t in _hook_rows(ass)]
        assert len(ys) >= 2, (font, ys)
        letter = vr.HOOK_EM_OUTLINE * 1.0  # px of the 1080 frame at size 100 %
        assert ys[1] - ys[0] == pytest.approx(letter * vr.HOOK_CSS_LINE * lh, abs=1.5), (font, lh, ys)
        assert sum(info["hook_lines"]) == 10


def test_hook_lines_api_matches_the_helper():
    r = client.post("/api/vertical-hook-lines", json={"text": ARTUR_TITLE["hook_text"], "opts": ARTUR_TITLE, "hook_pos": 38.0})
    assert r.status_code == 200 and r.json()["lines"] == [3, 1] and 0 < r.json()["scale"] <= ARTUR_TITLE["hook_size"]
    # nonsense input is cleaned like any other options: no title text → no lines, no error
    assert client.post("/api/vertical-hook-lines", json={"text": "", "opts": {"hook_size": "x"}}).json()["lines"] == []


def test_vertical_render_follows_cut_pauses(tmp_path, monkeypatch):
    pid, idx, _ = _project_with_clip(tmp_path)
    faces = {"w": 1920, "h": 1080, "samples": [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]}
    seen = {}

    def fake_render(source, start, end, output_path, layout, ass_text, has_nvenc=False, timeout=900, cuts_rel=None, fx=None, plate_pic=None, **_extra):
        seen.update(cuts=cuts_rel, ass=ass_text, keys=layout.keyframes)
        Path(output_path).write_bytes(b"mp4" * 1000)
        return output_path

    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: faces)
    monkeypatch.setattr(vr, "render_vertical", fake_render)
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], WORDS, "uk"))
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"cuts": [[11.0, 12.0]]})
    r = client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=true")
    assert r.status_code == 200
    assert seen["cuts"] == [(1.0, 2.0)]
    assert all(t <= 4.0 for t, _ in seen["keys"])  # the camera path ends at the shorter length
    # a new cut list is a new render
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"cuts": []})
    client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=true")
    assert seen["cuts"] is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_render_vertical_with_cuts_real(tmp_path):
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    out = tmp_path / "v916.mp4"
    vr.render_vertical(str(src), 1.0, 5.0, str(out), vr.Layout("track", [(0.0, 0.5), (3.0, 0.6)]), None, cuts_rel=[(1.0, 2.0)])
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=20).stdout)
    assert 2.8 < dur < 3.3


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_render_with_cuts_and_picture_layer_does_not_freeze_the_tail(tmp_path):
    """A looped picture input (title emoji, plate) never ends: with pauses cut out the clip is shorter than its span, and the
    output used to run on to the span length with the last frame frozen (a glued clip: a minute of one frame)."""
    from PIL import Image
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "12", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    plate = tmp_path / "plate.png"
    Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(plate)
    out = tmp_path / "v916.mp4"
    vr.render_vertical(str(src), 0.0, 12.0, str(out), vr.Layout("track", [(0.0, 0.5)]), None, cuts_rel=[(2.0, 9.0)],
                       plate_pic={"path": str(plate), "size": 30, "x": 50, "y": 50})
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=20).stdout)
    assert 4.5 < dur < 5.6, dur  # 12 s span minus 7 s cut = 5 s


# ─── «Прибрати паузи» + «Авто»: the camera follows the cut timeline ──────────

def _x_at(keys, t):
    """Same easing as the render and the preview."""
    for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
        if t0 <= t < t1:
            u = (t - t0) / (t1 - t0)
            return x0 + (x1 - x0) * u * u * (3 - 2 * u)
    return keys[-1][1] if t >= keys[-1][0] else keys[0][1]


def test_camera_cut_inside_a_removed_pause_switches_on_the_join():
    # person right until the camera cut at 5.0 s, then person left; the pause 4.5–6.0 s is taken out
    s = [[i * 0.25, [[0.7, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]
    s += [[5 + i * 0.25, [[0.25, 0.3, 0.1, 0.2, 0.9]]] for i in range(20)]
    faces = {"w": 1920, "h": 1080, "samples": s, "cuts": [5.0]}
    cut = vr.faces_on_cut_timeline(faces, [(4.5, 6.0)])
    assert cut["joins"] == [4.5] and cut["cuts"] == []          # the camera cut was inside the pause
    keys = vr.plan_layout(cut, "auto", 8.5).keyframes
    assert abs(_x_at(keys, 4.5) - 0.25) < 0.005                # the join frame already shows the new person
    assert abs(_x_at(keys, 4.5 - 1 / 30) - 0.7) < 0.005         # the frame before still shows the old one
    assert abs(_x_at(keys, 2.0) - 0.7) < 0.005                  # no slow drift towards the new person before it


def test_without_pauses_the_faces_are_unchanged():
    faces = {"w": 1920, "h": 1080, "samples": [[0.0, []]], "cuts": [1.0]}
    assert vr.faces_on_cut_timeline(faces, []) is faces


def test_segment_frames_hold_their_own_stretch():
    lay = vr.Layout("track", [(0.0, 0.7), (1.975, 0.7), (1.995, 0.25), (4.0, 0.25)])   # hard switch on the join at 2.0 s
    frame, marks = vr.segment_frames(lay, [(0.0, 2.0), (3.0, 5.0)], 1920, 1080)
    # piece 1 never reaches the switch (it is clamped before 2.0 s), piece 2 starts on the new framing
    assert "clip(t,0.000,1.970)" in frame(0, 1.0, "a")      # clamped before the switch keys at 1.975 s
    assert frame(1, 1.92, "b").startswith("crop=606:1080:x='177.0':y=0,")   # only the new framing (x=0.25), no move in it
    assert marks == []


def test_segment_frames_pick_the_part_of_the_plan():
    one, two = {"kind": "one", "split": []}, {"kind": "split", "split": [(0.2, 0.3, 0.6), (0.8, 0.3, 0.6)]}
    lay = vr.Layout("mix", [(0.0, 0.5)], parts=[{"t0": 0.0, "t1": 2.0, **one}, {"t0": 2.0, "t1": 3.0, **two}, {"t0": 3.0, "t1": 4.0, **one}])
    frame, marks = vr.segment_frames(lay, [(0.0, 2.0), (3.0, 5.0)], 1920, 1080)
    assert marks == [pytest.approx(2.0 - 0.5 / 30), pytest.approx(3.0 - 0.5 / 30)]  # right before the frame of the cut
    split = [("vstack" in frame(k, at, "x")) for k, at in ((0, 1.0), (0, 1.999), (1, 1.92), (1, 2.5), (1, 3.5))]
    assert split == [False, False, True, True, False]       # a piece never shows its neighbour's part


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_render_with_cuts_crops_each_piece_where_the_person_is(tmp_path):
    """Real render: a white «person» jumps from left to right at a camera cut inside the removed pause;
    every output frame must show it in the middle (with the old remapped keyframes it slid off-screen)."""
    import numpy as np
    src = tmp_path / "v.mp4"
    box = "drawbox=x={x}:y=40:w=30:h=100:color=white:t=fill"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=black:size=640x360:rate=25:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=300:d=6",
                    "-vf", f"{box.format(x=60)}:enable='lt(t,2.5)',{box.format(x=540)}:enable='gte(t,2.5)'",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                   check=True, timeout=60)
    s = [[i * 0.25, [[75 / 640, 0.25, 0.05, 0.28, 0.9] if i * 0.25 < 2.5 else [555 / 640, 0.25, 0.05, 0.28, 0.9]]]
         for i in range(24)]
    faces = vr.faces_on_cut_timeline({"w": 640, "h": 360, "samples": s, "cuts": [2.5]}, [(2.2, 3.0)])
    layout = vr.plan_layout(faces, "track", 5.2)
    out = tmp_path / "v916.mp4"
    vr.render_vertical(str(src), 0.0, 6.0, str(out), layout, None, cuts_rel=[(2.2, 3.0)])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=54:96,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, timeout=60).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 96, 54)
    assert len(frames) > 100
    bad = []
    for i, f in enumerate(frames):
        cols = f[10:40].mean(axis=0)
        if cols.max() < 60 or not 12 <= int(cols.argmax()) <= 42:
            bad.append(i)
    # the crossfade at the join may blend two frames; nothing else may lose the person
    assert len(bad) <= 4, bad


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
@pytest.mark.parametrize("fps", ["25", "24000/1001", "30"])
@pytest.mark.parametrize("kind", ["track", "mix"])
def test_framing_switches_with_the_shot_whatever_was_cut_before(tmp_path, fps, kind):
    """A pause cut out shifts the frames off the clip's own rate by a part of a frame. The framing must still change on the very
    frame of the camera cut: once it came one frame early, a flash of the old shot in the new framing."""
    import numpy as np
    rate = eval(fps)
    shot = round(3 * rate) / rate  # the camera cut is on this frame
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=black:s=640x360:r={fps}:d=5", "-vf",
                    f"drawbox=x=0:y=0:w=320:h=360:color=white:t=fill:enable='lt(t,{shot - 0.01})',"
                    f"drawbox=x=320:y=0:w=320:h=360:color=white:t=fill:enable='gte(t,{shot - 0.01})'",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src)], check=True, timeout=60)
    for gap in (0.5, 0.507, 0.513, 0.527, 0.533):
        t, total = shot - gap, 5 - gap
        lay = (vr.Layout("track", [(0.0, 0.25), (t - 0.025, 0.25), (t - 0.005, 0.75), (total, 0.75)]) if kind == "track" else
               vr.Layout("mix", [(0.0, 0.5)], parts=[{"t0": 0.0, "t1": t, "kind": "one", "split": [], "one": [-0.25, 0, 1]},
                                                    {"t0": t, "t1": total, "kind": "one", "split": [], "one": [0.25, 0, 1]}]))
        frame, marks = vr.segment_frames(lay, [(0.0, 1.0), (1.0 + gap, 5.0)], 640, 360, fps)
        graph = pauses.concat_filter([(0.0, 1.0), (1.0 + gap, 5.0)], False, fps=fps, frame=frame, marks=marks) + ";[cv]scale=16:16,format=gray[v]"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-filter_complex", graph, "-map", "[v]", "-t", str(total), "-f", "rawvideo", "-"],
                             capture_output=True, timeout=60).stdout
        light = np.frombuffer(raw, np.uint8).reshape(-1, 256).mean(axis=1)
        assert len(light) > total * rate - 2 and light.min() > 230, (gap, int(light.argmin()), light.min())  # always the white half


# ─── Picking a font for subtitles and the title ──────────────────────────────

def test_font_choices_files_exist_and_measure():
    for fid, (family, fname, script, _label) in vr.FONT_CHOICES.items():
        assert (vr.FONTS_DIR / fname).is_file(), fid
        assert script in ("cyr", "lat")
        assert vr._metrics(family, False) is not None, fid  # metrics are read from the file
        assert vr.text_width(family, False, "Hola ñé", 50) > 40, fid


def test_chosen_font_goes_into_the_ass_for_subtitles_and_title():
    words = [{"start": 0.0, "end": 0.5, "word": "привіт", "key": False}]
    ass = vr.build_ass(words, 2.0, "hl", hook="Заголовок", font="pacifico", hook_font="anton")
    txt = [ln for ln in ass.splitlines() if ln.startswith("Style: Txt")][0]
    hook = [ln for ln in ass.splitlines() if ln.startswith("Style: Hook")][0]
    assert txt.startswith("Style: Txt,Pacifico,") and hook.startswith("Style: Hook,Anton,")
    plain = vr.build_ass(words, 2.0, "hl", hook="Заголовок")
    assert "Style: Txt,Montserrat Black," in plain and "Style: Hook,Montserrat Black," in plain


def test_font_options_are_cleaned_and_kept_out_of_untouched_clips():
    assert "font" not in vr.normalize_opts({"style": "hl"}) and "hook_font" not in vr.normalize_opts({})
    o = vr.normalize_opts({"font": "comic-sans", "hook_font": "bebas"})
    assert "font" not in o and o["hook_font"] == "bebas"
    key_a = vr.cache_key(0, 5, vr.normalize_opts({"style": "hl"}), True)
    key_b = vr.cache_key(0, 5, vr.normalize_opts({"style": "hl", "font": "rubik"}), True)
    assert key_a != key_b


def test_template_carries_the_font_and_a_template_without_one_resets_it():
    tpl = vr.template_of({"style": "hl", "font": "lobster"})
    assert tpl["font"] == "lobster"
    assert "font" not in vr.template_of({"style": "hl"})
    clip = vr.apply_template({"font": "lobster", "hook_font": "anton"}, {"style": "kar"})
    assert "font" not in clip and "hook_font" not in clip
    assert vr.apply_template({}, tpl)["font"] == "lobster"


def test_front_end_font_list_matches_the_server():
    import re
    from pathlib import Path
    js = (Path(vr.__file__).parent / "frontend" / "js" / "vertical.js").read_text(encoding="utf-8")
    block = js.split("const FONTS = [")[1].split("];")[0]
    assert re.findall(r'\["(\w+)", "[^"]+", "(cyr|lat)"\]', block) == [(i, v[2]) for i, v in vr.FONT_CHOICES.items()]


def _scene_log(scores):
    return "\n".join(f"pts_time:{i / 25:.3f}\nlavfi.scene_score={s}" for i, s in enumerate(scores))


def test_weak_cut_counts_when_it_is_a_lone_spike():
    # two cameras on the same backdrop: a cut scores only ~0.24, every other frame ~0.01
    quiet = [0.01] * 100
    quiet[50] = 0.24
    assert vr._cut_times(_scene_log(quiet), 4.0) == [2.0]
    # motion: several frames around 0.2 in a row is not a cut
    moving = [0.01] * 100
    for i in range(48, 54):
        moving[i] = 0.2
    assert vr._cut_times(_scene_log(moving), 4.0) == []


def test_single_crop_moved_and_zoomed_by_hand():
    lay = vr.finish_layout(vr.Layout("track", [(0.0, 0.5)]), {"halves": {"one": [0.1, -0.1, 2.0]}})
    assert lay.one == [0.1, -0.1, 2.0] and lay.to_dict()["one"] == [0.1, -0.1, 2.0]
    f = vr.video_filter(lay, 3840, 2160, None, "f")
    # half the width and height of the plain 9:16 crop, shifted right and up
    assert "crop=606:1076:x='2001.0':y=326" in f
    plain = vr.video_filter(vr.Layout("track", [(0.0, 0.5)]), 3840, 2160, None, "f")
    assert "crop=1214:2160:x='1313.0':y=0" in plain
    assert vr.normalize_halves({"one": [0, 0, 1]}) == {}


def test_balanced_lines_splits_in_two_and_falls_back():
    assert vr.balanced_lines([100, 100, 100, 100], 10, 500) == [[0, 1], [2, 3]]
    assert vr.balanced_lines([300, 100, 100], 10, 500) == [[0], [1, 2]]
    assert vr.balanced_lines([100], 10, 500) == [[0]]
    assert vr.balanced_lines([400, 400], 10, 500) == [[0], [1]]
    assert len(vr.balanced_lines([300, 300, 300], 10, 500)) == 3  # no 2-line split fits → greedy wrapping


def test_lines_styles_colour_first_line_and_key_words():
    words = [{"start": i * 0.3, "end": i * 0.3 + 0.28, "word": w, "key": k}
             for i, (w, k) in enumerate([("це", False), ("було", False), ("моє", False), ("рішення", True)])]
    neon = vr.build_ass(words, 2.0, "neon")
    line = next(l for l in neon.splitlines() if l.startswith("Dialogue: 2,"))
    # two lines: «це було моє» in the accent, the second one is the key word «рішення» (accent too, white without the flag)
    assert "\\N" in line and line.count("&H00FFA03F") == 4 and "&H00FFFFFF" not in line
    plain = vr.build_ass([dict(w, key=False) for w in words], 2.0, "neon")
    assert next(l for l in plain.splitlines() if l.startswith("Dialogue: 2,")).count("&H00FFFFFF") == 1
    halos = [l for l in neon.splitlines() if l.startswith("Dialogue: 1,")]
    assert len(halos) == 2 and all("\\1a&HFF&" in l and "\\blur" in l for l in halos)
    assert "&H004D4DFF" in vr.build_ass(words, 2.0, "neon", accent="FF4D4D")  # the accent picker recolours line 1 and the glow
    pod = vr.build_ass(words, 2.0, "pod")
    assert "&H0000FFD4" in pod and "\\blur" not in pod  # «Подкаст»: acid first line, no glow


def test_pop_style_alternates_spoken_word_colour_between_phrases():
    words = [{"start": i * 0.4, "end": i * 0.4 + 0.38, "word": w, "key": False}
             for i, w in enumerate(["а", "ти", "в", "форбсі", "я", "в", "форбсі", "і"])]
    ass = vr.build_ass(words, 4.0, "pop")
    texts = [l for l in ass.splitlines() if l.startswith("Dialogue: 2,")]
    assert any("&H006FFF" in l or "&H006F2DFF" in l for l in texts)  # pink spoken word (phrase 1)
    assert any("&H00D6E62D" in l for l in texts)                     # cyan spoken word (phrase 2)


def test_caps_italic_underline_options():
    words = [{"start": 0.0, "end": 0.4, "word": "ПриВіт", "key": False}, {"start": 0.4, "end": 0.8, "word": "СВІТ", "key": False}]
    text = lambda a: next(l for l in a.splitlines() if l.startswith("Dialogue: 2,"))  # noqa: E731
    assert "ПРИВІТ" in text(vr.build_ass(words, 1.0, "hl", caps="up"))
    assert "привіт" in text(vr.build_ass(words, 1.0, "hl", caps="low"))
    assert "Привіт" in text(vr.build_ass(words, 1.0, "min", caps="cap"))
    style = vr.build_ass(words, 1.0, "min", italic=True, underline=True).split("Style: Txt")[1].split("\n")[0]
    assert ",-1,-1,0,100,100," in style
    plain = vr.build_ass(words, 1.0, "min").split("Style: Txt")[1].split("\n")[0]
    assert ",0,0,0,100,100," in plain
    o = vr.normalize_opts({"caps": "up", "ital": True, "under": False})
    assert o["caps"] == "up" and o["ital"] is True and "under" not in o
    assert "caps" not in vr.normalize_opts({"caps": "weird"}) and "caps" not in vr.normalize_opts({})
    assert vr.template_of({"caps": "low", "ital": True}).get("caps") == "low"
    assert "caps" not in vr.apply_template({"caps": "up"}, {"style": "kar"})  # a template without it puts the style's own back


def test_sentence_case_and_light_cut():
    words = [{"start": i * 0.3, "end": i * 0.3 + 0.28, "word": w, "key": False}
             for i, w in enumerate(["ПРИВІТ", "МІЙ", "ДРУГ.", "ЯК", "СПРАВИ"])]
    ass = "\n".join(l for l in vr.build_ass(words, 2.0, "min", caps="cap").splitlines() if l.startswith("Dialogue: 2,"))
    assert "Привіт" in ass and "мій" in ass and "Як" in ass and "спрами" not in ass  # a capital only after a full stop
    assert "Друг." not in ass and "друг." in ass
    light = vr.build_ass(words, 2.0, "hl", light=True)
    assert "Montserrat Medium" in light and "Montserrat Black" not in light
    assert "Rubik Medium" in vr.build_ass(words, 2.0, "box", light=True)
    assert "Russo One" in vr.build_ass(words, 2.0, "gold", light=True)  # one weight only: nothing changes
    assert vr.normalize_opts({"light": True})["light"] is True and "light" not in vr.normalize_opts({"light": False})
    for m in vr.LIGHT_CUTS.values():
        assert (vr.FONTS_DIR / m[1]).is_file()


def test_title_caps_light_italic_underline():
    words = [{"start": 0.0, "end": 0.5, "word": "слово", "key": False}]
    hook = "Як вибрати. Чоловіка ДЛЯ життя"
    ass = lambda **kw: vr.build_ass(words, 3.0, "hl", hook=hook, **kw)  # noqa: E731
    hook_line = lambda a: next(l for l in a.splitlines() if ",Hook," in l and l.startswith("Dialogue: 5,"))  # noqa: E731
    assert "ЯК ВИБРАТИ. ЧОЛОВІКА ДЛЯ ЖИТТЯ" in hook_line(ass()).replace(chr(92) + "N", " ")
    assert "як вибрати. чоловіка для життя" in hook_line(ass(hook_caps="low")).replace(chr(92) + "N", " ")
    assert "Як вибрати. Чоловіка для життя" in hook_line(ass(hook_caps="cap")).replace(chr(92) + "N", " ")
    style = ass(hook_italic=True, hook_underline=True).split("Style: Hook")[1].split("\n")[0]
    assert ",-1,-1,0,100,100," in style
    assert "Montserrat Medium" in ass(hook_light=True) and "Montserrat Medium" not in ass()
    o = vr.normalize_opts({"hook_caps": "low", "hook_ital": True, "hook_light": True})
    assert o["hook_caps"] == "low" and o["hook_ital"] is True and o["hook_light"] is True and "hook_under" not in o
    assert vr.template_of({"hook_caps": "cap"}).get("hook_caps") == "cap"
    assert "hook_caps" not in vr.apply_template({"hook_caps": "low"}, {"style": "kar"})


def test_look_presets_for_captions_and_title():
    words = [{"start": 0.0, "end": 0.5, "word": "привіт", "key": False}, {"start": 0.5, "end": 1.0, "word": "світе", "key": False}]
    plain = vr.build_ass(words, 2.0, "hl")
    yel = vr.build_ass(words, 2.0, "hl", preset="yel")
    assert yel.count("\p1") > plain.count("\p1")  # a plate under the whole phrase on top of the word plates
    assert "&H0000D4FF" in yel  # the plate colour FFD400 (ASS is BGR)
    assert "&H00111111" in yel  # dark letters on it
    ow = vr.build_ass(words, 2.0, "min", preset="ow")
    assert "\p1" not in ow  # no plate for a text-only preset
    hook = vr.build_ass(words, 2.0, "hl", hook="Привіт", hook_preset="pur", hook_sec=None)
    assert "&H00FF007A" in hook  # the title plate 7A00FF
    assert vr.normalize_opts({"preset": "yel", "hook_preset": "blk"})["preset"] == "yel"
    assert "preset" not in vr.normalize_opts({"preset": "nope"})
    assert vr.template_of({"preset": "pur"}).get("preset") == "pur"
    assert "preset" not in vr.apply_template({"preset": "pur"}, {"style": "kar"})


def test_title_two_colours_style():
    words = [{"start": 0.0, "end": 0.5, "word": "слово", "key": False}]
    hook = "Так закінчаться всі ці роки стосунків разом"
    duo = vr.build_ass(words, 2.0, "hl", hook=hook, hook_style="duo", hook_sec=None)
    line = next(l for l in duo.splitlines() if l.startswith("Dialogue: 5,"))
    assert "&H001C9FFF" in line and len([l for l in duo.splitlines() if l.startswith("Dialogue: 5,")]) >= 2  # first line orange (FF9F1C), more rows follow
    assert "&H004D4DFF" in vr.build_ass(words, 2.0, "hl", hook=hook, hook_style="duo", hook_sec=None, accent="FF4D4D")
    one = vr.build_ass(words, 2.0, "hl", hook="Два кольори", hook_style="duo", hook_sec=None)
    rows = [l for l in one.splitlines() if l.startswith("Dialogue: 5,")]
    assert len(rows) == 1 and "&H001C9FFF" in rows[0]  # a one-line title is the first line too
    assert "\p1" not in "\n".join(l for l in duo.splitlines() if l.startswith("Dialogue: 3,"))  # no plate
    assert vr.normalize_opts({"hook_style": "duo"})["hook_style"] == "duo"


def test_title_hard_break_and_line_gap():
    words = [{"word": "a", "start": 0.0, "end": 1.0}]

    def hook_rows(**kw):
        ass = vr.build_ass(words, 2.0, "hl", hook="Перший\nдругий рядок", **kw)
        return [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 5,") and ",Hook," in ln]

    rows = hook_rows()
    assert len(rows) == 2 and rows[0].endswith("ПЕРШИЙ") and rows[1].endswith("ДРУГИЙ РЯДОК")  # the break stays, each row is its own event

    def y(row):
        return int(row.split(chr(92) + "pos(540,")[1].split(")")[0])
    gap = y(rows[1]) - y(rows[0])
    wide = hook_rows(hook_lh=1.5)
    tight = hook_rows(hook_lh=0.8)
    assert y(wide[1]) - y(wide[0]) > gap > y(tight[1]) - y(tight[0])
    assert vr.normalize_opts({"hook_lh": 1.0}).get("hook_lh") is None  # untouched clips keep their cached renders
    assert vr.normalize_opts({"hook_lh": 9}).get("hook_lh") == 1.8
    assert vr.normalize_opts({"hook_text": "A\nB"})["hook_text"] == "A\nB"


def test_title_own_colours():
    words = [{"word": "a", "start": 0.0, "end": 1.0}]
    hook = "Перший рядок\nдругий рядок"

    def rows(**kw):
        ass = vr.build_ass(words, 2.0, "hl", hook=hook, **kw)
        return [ln for ln in ass.splitlines() if ln.startswith("Dialogue: 5,")], ass

    r, _ = rows(hook_style="duo", accent="FF4D4D", hook_color="3FA0FF")
    assert "&H00FFA03F" in r[0] and "&H004D4DFF" not in r[0]  # the title's accent beats the subtitles' one
    r, _ = rows(hook_style="duo", accent="FF4D4D")
    assert "&H004D4DFF" not in r[0] and "&H001C9FFF" in r[0]  # without its own: the title's default orange, never the subtitles' colour
    _, ass = rows(hook_style="outline", text_color="FFE14D", hook_fg="FF4D4D")
    assert "Style: Hook,Montserrat Black,72,&H004D4DFF," in ass
    _, ass = rows(hook_style="outline", text_color="FFE14D")
    assert "Style: Hook,Montserrat Black,72,&H00FFFFFF," in ass  # the subtitles' text colour does not reach the title
    _, ass = rows(hook_style="white", hook_fg="FF4D4D")
    assert "Style: Hook,Montserrat Black,60,&H004D4DFF," in ass
    o = vr.normalize_opts({"hook_color": "3fa0ff", "hook_fg": "111111", "color": "D4FF00"})
    assert (o["hook_color"], o["hook_fg"], o["color"]) == ("3FA0FF", "111111", "D4FF00")  # the new accents are no longer dropped
    assert vr.normalize_opts({"hook_fg": "123456", "text": "#abcdef", "plate_bg": "12ab34"}).get("hook_fg") == "123456"  # any colour is fine now
    assert vr.normalize_opts({"text": "#abcdef", "plate_bg": "12ab34"})["text"] == "ABCDEF"
    assert "hook_fg" not in vr.normalize_opts({"hook_fg": "nope"}) and "plate_bg" not in vr.normalize_opts({"plate_bg": "12"})


def test_subtitle_size_down_to_ten_percent():
    assert vr.normalize_opts({"size": 0.1})["size"] == 0.1
    assert vr.normalize_opts({"size": 0.01})["size"] == 0.1
    words = [{"word": "слово", "start": 0.0, "end": 1.0}]
    ass = vr.build_ass(words, 2.0, "hl", size=0.1)  # must still build a valid script
    assert "Dialogue:" in ass


def test_custom_plate_colours_and_text_over_preset():
    words = [{"word": "слово", "start": 0.0, "end": 1.0}]
    a = vr.build_ass(words, 2.0, "none", plate_bg="FFC400")  # a plate of one's own with no preset: dark letters on a light plate
    assert "&H0000C4FF" in a and "&H00111111" in a
    b = vr.build_ass(words, 2.0, "none", preset="blk", text_color="FF4D4D")  # a picked text colour beats the preset's
    assert "&H004D4DFF" in b.split("Style: Txt")[1].split(chr(10))[0]
    h = vr.build_ass(words, 2.0, "hl", hook="Заголовок", hook_plate="3FA0FF")
    assert "&H00FFA03F" in h and "Style: Hook" in h
    assert vr.contrast_fg("FFFFFF") == "111111" and vr.contrast_fg("000000") == "FFFFFF"


def _dialogues(ass):
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]


@pytest.mark.parametrize("style", list(vr.CAPTION_STYLES))
def test_title_and_subtitle_looks_are_independent(style):
    """The title's own look never changes the subtitle events, and the subtitles' look never changes the title events."""
    words = vr.clip_words(WORDS, 10.0, 15.0)
    base_sub = _dialogues(vr.build_ass(words, 5.0, style, None))
    title_opts = [dict(hook_color="FF2D6F"), dict(hook_fg="00FF00"), dict(hook_plate="123456"), dict(hook_font="anton"),
                  dict(hook_preset="pur"), dict(hook_style="duo"), dict(hook_caps="low", hook_italic=True, hook_lh=1.4)]
    for kw in title_opts:
        with_title = _dialogues(vr.build_ass(words, 5.0, style, None, hook="Чесний бізнес", **kw))
        assert all(ln in with_title for ln in base_sub), kw  # every subtitle event is untouched
    sub_opts = [dict(accent="FF2D6F"), dict(text_color="00FF00"), dict(plate_bg="123456"), dict(font="anton"), dict(preset="pur"),
                dict(caps="low", italic=True, size=1.4)]
    ref = _dialogues(vr.build_ass(words, 5.0, style, None, hook="Чесний бізнес"))
    ref_title = [ln for ln in ref if ln not in base_sub]
    for kw in sub_opts:
        sub_base = _dialogues(vr.build_ass(words, 5.0, style, None, **kw))
        out = _dialogues(vr.build_ass(words, 5.0, style, None, hook="Чесний бізнес", **kw))
        assert [ln for ln in out if ln not in sub_base] == ref_title, kw  # the title events stay the same


def test_huge_title_stays_in_frame():
    assert vr.normalize_opts({"hook_size": 9})["hook_size"] == 3.0
    for hs in vr.HOOK_STYLES:
        ass = vr.build_ass(WORDS, 2.5, "box", hook="Мільйонерство понад усе і ще багато слів тут", hook_style=hs, hook_size=3.0, hook_sec=None)
        sizes = [int(l.split(",")[2]) for l in ass.splitlines() if l.startswith("Style: Hook,")]
        assert sizes and sizes[0] > 100
        ys = [int(l.split("\\pos(540,")[1].split(")")[0]) for l in ass.splitlines() if l.startswith("Dialogue") and ",Hook," in l]
        assert max(ys) < vr.OUT_H


# ─── preview = render: letter size of the title, 4K HDR strength, bitrate cap ─

def _hook_style_size(ass: str) -> int:
    line = next(l for l in ass.splitlines() if l.startswith("Style: Hook,"))
    return int(line.split(",")[2])


@pytest.mark.parametrize("font", ["montserrat", "russo", "oswald", "anton"])
@pytest.mark.parametrize("style,em", [("outline", vr.HOOK_EM_OUTLINE), ("white", vr.HOOK_EM_PLATE)])
def test_title_letters_have_the_preview_size_in_any_font(font, style, em):
    """The phone preview draws the title with a font size of 4.27 % (3.56 % on a plate) of the width, whatever the font;
    the .ass size must give letters of that size (a font with a short line height used to come out ~30 % bigger)."""
    ass = vr.build_ass(WORDS, 2.5, "box", hook="Тест", hook_style=style, hook_size=1.3, hook_font=font, hook_sec=None)
    letters = _hook_style_size(ass) / vr.line_ratio(vr.FONT_CHOICES[font][0])
    assert letters == pytest.approx(em * 1.3, rel=0.03)


def test_subtitle_font_change_keeps_the_letter_size():
    def size(font):
        ass = vr.build_ass(WORDS, 2.5, "box", font=font)
        return int(next(l for l in ass.splitlines() if l.startswith("Style: Txt,")).split(",")[2]) / vr.line_ratio(vr.FONT_CHOICES[font][0] if font else vr.CAPTION_STYLES["box"].font)
    assert size("russo") == pytest.approx(size(None), rel=0.03)


def test_hdr_is_a_clearly_visible_sharpening():
    """«4K HDR»: one wide unsharp mask (picture * (1 + a) - blur * a) whose strength and radius follow the slider."""
    g = vr.fx_graph({"hdr": {"on": True, "sharp": 50}})
    # the blur runs on a copy HDR_SHRINK times smaller, with the sigma shrunk too: the same radius, far less work
    assert f"scale=iw/{vr.HDR_SHRINK}:ih/{vr.HDR_SHRINK}" in g
    assert f"gblur=sigma={vr.HDR_SIGMA * 0.5 / vr.HDR_SHRINK:.3f}" in g
    assert f"x*{1 + vr.HDR_AMOUNT * 0.5:.3f}-y*{vr.HDR_AMOUNT * 0.5:.3f}" in g
    assert vr.fx_graph({"hdr": {"on": True, "sharp": 0}}) == ""


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_hdr_really_sharpens_a_picture():
    """The graph runs in ffmpeg and makes a soft edge steeper (more contrast between neighbouring pixels)."""
    from PIL import Image
    import io

    def frame(graph):
        fc = "[0:v]null[base]" + (";" + graph if graph else ";[base]null[fxo]")
        out = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=1,gblur=sigma=2",
                              "-filter_complex", fc, "-map", "[fxo]", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
                             capture_output=True, timeout=60)
        assert out.returncode == 0, out.stderr.decode(errors="replace")
        return Image.open(io.BytesIO(out.stdout)).convert("L")

    def edges(img):
        w, h = img.size
        px = img.load()
        return sum(abs(px[x, y] - px[x + 1, y]) for y in range(0, h, 2) for x in range(w - 1))

    plain = edges(frame(""))
    sharp = edges(frame(vr.fx_graph({"hdr": {"on": True, "sharp": 100}})))
    assert sharp > plain * 1.3


def test_encoders_cap_the_bitrate():
    for has_nvenc in (False, True):
        for enc in vr._encoders(has_nvenc):
            assert enc[enc.index("-maxrate") + 1] == vr.VIDEO_MAXRATE


def test_safe_zone_lets_subtitles_sit_lower_but_only_with_a_zone():
    assert vr.normalize_opts({"pos": 95})["pos"] == 85.0  # no zone: unchanged
    assert "safe" not in vr.normalize_opts({"pos": 95})
    assert vr.normalize_opts({"pos": 95, "safe": "tiktok"})["pos"] == vr.SAFE_POS_MAX
    assert vr.normalize_opts({"pos": 87, "safe": "fb"})["pos"] == 87.0
    low = vr.build_ass([{"start": 0.0, "end": 1.0, "word": "тест"}], 2.0, pos_pct=89, safe="tiktok")
    plain = vr.build_ass([{"start": 0.0, "end": 1.0, "word": "тест"}], 2.0, pos_pct=89)
    y = lambda s: int(s.split("\\pos(")[1].split(",")[1].split(")")[0])
    ass_y = lambda a: [y(l) for l in a.splitlines() if l.startswith("Dialogue") and "Txt" in l][0]
    assert ass_y(low) == int(vr.OUT_H * 0.89) and ass_y(plain) == int(vr.OUT_H * 0.85)


def test_trimming_a_clip_reuses_one_padded_face_scan(tmp_path, monkeypatch):
    """Dragging an edge back and forth must not decode the source again every time (9 s per scan on a 4K file)."""
    pid, idx, _ = _project_with_clip(tmp_path)   # clip 10..15 s of a 60 s video
    scans = []

    def fake_detect(source, start, end, **k):
        scans.append((round(start, 2), round(end, 2)))
        n = int(round((end - start) * 4))
        return {"w": 1920, "h": 1080, "cuts": [round(end - start - 1, 3)],
                "samples": [[round(i * 0.25, 3), [[0.5, 0.4, 0.1, 0.2, 0.9, -1]]] for i in range(n + 1)]}

    monkeypatch.setattr(vr, "detect_faces", fake_detect)
    proj = db.get_project(pid)
    clip = lambda: db.get_candidate_clips(pid)[0]

    first = server._clip_faces(pid, proj, clip())
    assert scans == [(10.0, 15.0)] and first["samples"][-1][0] == 5.0      # the first look: just the clip
    client.put(f"/api/projects/{pid}/clips/{idx}/trim", json={"start_sec": 11.0, "end_sec": 16.0})
    server._clip_faces(pid, proj, clip())
    assert scans[-1] == (6.0, 21.0)                                         # a trim: padded around the clip
    for s, e in [(12.0, 17.5), (7.0, 12.0), (11.0, 16.0)]:                  # more drags inside the pad: no scan
        client.put(f"/api/projects/{pid}/clips/{idx}/trim", json={"start_sec": s, "end_sec": e})
        faces = server._clip_faces(pid, proj, clip())
        assert faces["samples"][0][0] == 0.0 and abs(faces["samples"][-1][0] - (e - s)) < 0.01
        assert all(0 < t < e - s for t in faces["cuts"])                    # cuts move with the clip's start
    assert len(scans) == 2
    assert len(list(server._vertical_dir(pid).glob("faces4_*.json"))) == 1



def _fx_frames(graph, n=3, size="1080x1920", src="testsrc2"):
    """Runs an fx graph in ffmpeg on n frames; returns the grey frames as PIL images."""
    from PIL import Image
    import io
    fc = "[0:v]format=yuv420p[base];" + graph
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", (src if src.endswith(":") else src + "=") + f"size={size}:rate=30:duration={n / 30:.4f}",
                          "-filter_complex", fc, "-map", "[fxo]", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
                         capture_output=True, timeout=120)
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    data, frames = out.stdout, []
    while data:
        img = Image.open(io.BytesIO(data))
        img.load()
        frames.append(img.convert("L"))
        end = data.find(b"IEND") + 8
        data = data[end:]
    return frames


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_fast_yuv_hdr_looks_like_the_full_rgb_one():
    """The fast render (Y, U, V and a shrunk blur) must stay close to the exact RGB unsharp mask the preview draws."""
    from PIL import ImageChops, ImageStat
    t = 0.5
    full = (f"[base]format=gbrp,split=2[a][b];[b]gblur=sigma={vr.HDR_SIGMA * t:.3f}:steps=3[c];"
            f"[a][c]lut2=c0='clip(x*{1 + vr.HDR_AMOUNT * t:.3f}-y*{vr.HDR_AMOUNT * t:.3f},0,255)':"
            f"c1='clip(x*{1 + vr.HDR_AMOUNT * t:.3f}-y*{vr.HDR_AMOUNT * t:.3f},0,255)':"
            f"c2='clip(x*{1 + vr.HDR_AMOUNT * t:.3f}-y*{vr.HDR_AMOUNT * t:.3f},0,255)',format=yuv420p[fxo]")
    a = _fx_frames(full, n=1)[0]
    b = _fx_frames(vr.fx_graph({"hdr": {"on": True, "sharp": 50}}), n=1)[0]
    assert ImageStat.Stat(ImageChops.difference(a, b)).mean[0] < 3.5   # out of 255 (measured 1.7 at 60 % on the laptop, 2.6 at 50 % on CI)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_vignette_darkens_the_corners_on_every_frame():
    g = vr.fx_graph({"vig": {"on": True, "strength": 100}})
    frames = _fx_frames(g, n=4, src="color=c=gray:")
    assert len(frames) == 4                                 # the looped mask neither adds nor drops frames
    for f in frames:
        w, h = f.size
        centre, corner = f.getpixel((w // 2, h // 2)), f.getpixel((5, 5))
        assert abs(centre - 128) <= 6 and corner < centre * 0.4
    assert vr.fx_graph({"vig": {"on": True, "strength": 0}}) == ""


def test_template_never_changes_the_framing_and_knows_its_mode():
    auto_tpl = vr.template_of({"style": "one", "frame": "auto"})
    assert auto_tpl["mode"] == "auto"
    assert vr.template_mode(auto_tpl) == "auto"
    assert vr.template_mode(vr.template_of({"frame": "center"})) == "blur"
    assert vr.template_mode(vr.template_of({"frame": "stream"})) == "stream"
    # templates saved before «mode»: by their frame; no frame at all = saved on a stream
    assert vr.template_mode({"frame": "blur"}) == "blur"
    assert vr.template_mode({"style": "hl"}) == "stream"
    # an «Авто» template put on a stream clip keeps «Стрім»
    out = vr.apply_template({"frame": "stream", "style": "hl"}, auto_tpl)
    assert out["frame"] == "stream" and out["style"] == "one"
    # a clip with no saved options yet: its current framing (from the client) is kept
    assert vr.apply_template({}, auto_tpl, "stream")["frame"] == "stream"
    assert vr.apply_template({"frame": "blur"}, {"style": "one", "frame": "auto"})["frame"] == "blur"


def test_classic_reveal_style_dims_each_word_until_it_is_said():
    ass = vr.build_ass(WORDS, 15.0, "classic")
    txt = [l for l in ass.splitlines() if l.startswith("Dialogue:") and ",Txt," in l]
    assert txt and all("\\alpha&H%02X&" % vr.REVEAL_DIM in l and "\\t(" in l for l in txt)
    assert vr.CAPTION_STYLES["classic"].mode == "reveal"


def test_yellow_word_style_uses_the_colour_mode():
    st = vr.CAPTION_STYLES["yellow"]
    assert st.mode == "color" and st.active == "FFFB00" and st.max_words == 3
    assert vr.build_ass(WORDS, 15.0, "yellow")


def test_small_yellow_style_is_lowercase_color_mode():
    st = vr.CAPTION_STYLES["ylow"]
    assert st.mode == "color" and st.active == "F4FC00" and st.max_words == 3 and not st.upper
    assert vr.build_ass(WORDS, 15.0, "ylow")


def test_vignette_curve_starts_clean_and_is_darkest_in_the_corners():
    assert vr.VIG_CURVE[0][1] == 0 and vr.VIG_CURVE[-1][1] > 190
    assert all(a[1] < b[1] for a, b in zip(vr.VIG_CURVE, vr.VIG_CURVE[1:]))


def test_hook_fit_scale_shrinks_big_title_like_the_render():
    fit = vr.hook_fit("Як Буткевич ловив фальшивомонетчиків", {"hook": True, "hook_size": 2.0})
    assert fit["lines"] == [3, 1] and 1.4 < fit["scale"] < 2.0
    assert vr.hook_fit("Як Буткевич ловив фальшивомонетчиків", {"hook": True, "hook_size": 1.0})["scale"] == 1.0
    assert vr.hook_lines("Як Буткевич ловив фальшивомонетчиків", {"hook": True, "hook_size": 2.0}) == [3, 1]


def test_hook_sec_only_stored_for_five_seconds():
    assert vr.normalize_opts({"hook": True, "hook_sec": 5})["hook_sec"] == 5
    assert "hook_sec" not in vr.normalize_opts({"hook": True})
    assert "hook_sec" not in vr.normalize_opts({"hook": True, "hook_sec": 3})
    ass = vr.build_ass([], 20.0, "hl", None, hook="Тест", hook_sec=5.0)
    assert "0:00:00.00,0:00:05.00,Hook" in ass
    assert vr.template_of({"hook": True, "hook_sec": 5})["hook_sec"] == 5
    assert "hook_sec" not in vr.apply_template({"hook_sec": 5}, {"hook": True})


# ── how low the subtitles stand when nobody picked a height: one rule (caption_pos), autoPos() in vertical.js is its twin ──

def test_caption_pos_is_off_the_faces():
    o = vr.normalize_opts({})
    split = [(0.3, 0.4, 0.5), (0.7, 0.4, 0.5)]
    part = lambda kind, a, b: {"t0": a, "t1": b, "kind": kind, "split": split}  # noqa: E731
    assert vr.caption_pos(o, vr.Layout("track")) == 80
    assert vr.caption_pos(o, vr.Layout("blur")) == 80
    assert vr.caption_pos(o, vr.Layout("split", split=split)) == 50
    assert vr.caption_pos(o, vr.Layout("mix", parts=[part("split", 0, 3), part("one", 3, 6)])) == 80
    # a half of one stretch moved by hand turns the plan into parts: the screen is still split, the text must not jump
    assert vr.caption_pos(o, vr.Layout("mix", parts=[part("split", 0, 3), part("split", 3, 6)])) == 50
    assert vr.caption_pos(o, vr.Layout("stream", stream={"pos": 34.0})) == 34
    assert vr.caption_pos(vr.normalize_opts({"pos": 61}), vr.Layout("split", split=split)) == 61


def test_caption_pos_keeps_the_default_above_the_apps_panel():
    pos = {n: vr.caption_pos(vr.normalize_opts({"safe": n}), vr.Layout("track")) for n in vr.SAFE_ZONES}
    assert pos == {"tiktok": 80, "reels": 78, "shorts": 78, "fb": 80}
    assert vr.caption_pos(vr.normalize_opts({"safe": "reels", "pos": 84}), vr.Layout("track")) == 84  # picked by hand: kept


def test_safe_zones_are_the_same_in_the_preview():
    js = (Path(vr.__file__).parent / "frontend" / "js" / "safe_zone.js").read_text(encoding="utf-8")
    for name, z in vr.SAFE_ZONES.items():
        row = re.search(rf"\b{name}: \{{ (top: [^}}]*)\}}", js)[1]
        shown = {k: float(v) for k, v in re.findall(r"(\w+): ([\d.]+)", row)}
        assert {k: shown[k] for k in z} == z, name


@pytest.mark.parametrize("style", ["neon", "pod"])
def test_picked_plate_is_drawn_under_the_whole_phrase_styles(style):
    """«Неон» and «Подкаст» with a ready plate had it on the phone but not in the clip; on a plate there is no glow."""
    words = vr.clip_words(WORDS, 10.0, 12.5)
    plain = vr.build_ass(words, 2.0, style)
    plated = vr.build_ass(words, 2.0, style, preset="pur")
    assert "\\p1" not in plain and "\\p1" in plated
    assert "\\blur" not in plated
    # clips made before get a new file, and no other clip does
    keys = [json.loads(p) for p in _key_payloads([{"style": style, "preset": "pur"}, {"style": style}, {"style": "hl", "preset": "pur"}])]
    assert ["lp" in k for k in keys] == [True, False, False]


def _key_payloads(looks):
    seen = []
    real = vr.hashlib.sha1
    vr.hashlib.sha1 = lambda b: (seen.append(b.decode("utf-8")), real(b))[1]
    try:
        for o in looks:
            vr.cache_key(0, 5, vr.normalize_opts(o), True)
    finally:
        vr.hashlib.sha1 = real
    return seen


def test_hook_fit_tells_how_high_the_plate_is():
    """The phone draws the title's plate as high as the clip does: two lines' plates touch there."""
    o = {"hook": True, "hook_font": "montserrat"}
    assert vr.hook_fit("Два рядки", o)["plate_h"] == pytest.approx(vr.line_ratio("Montserrat Black", False), abs=1e-3)


def test_every_enlarged_crop_is_scaled_the_exact_way():
    """ffmpeg 8 with several threads spoils rows at the left edge of a crop scaled without accurate_rnd."""
    root = Path(vr.__file__).parent
    for name in ("vertical_render.py", "streamer.py", "hwdec.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "flags=lanczos" in text and "flags=lanczos" not in text.replace("flags=lanczos+accurate_rnd", ""), name
