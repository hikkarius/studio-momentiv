"""
tests/test_streamer.py — «Стрім: вебка + гра»: finding the webcam rectangle, the three layouts,
the ffmpeg graph (a real tiny render of each layout) and the /stream API.
"""
import json
import shutil
import subprocess
import uuid
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import streamer
import vertical_render as vr

# the e2e session fixture swaps detect_webcam for a fake while it runs: keep the real one
_REAL_DETECT_WEBCAM = streamer.detect_webcam
from backend import db, server
from backend.server import app

client = TestClient(app)
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")

CAM = [0.02, 0.70, 0.24, 0.26]   # bottom-left webcam
FACE = [0.14, 0.82]


# ─── Finding the webcam ──────────────────────────────────────────────────────

def _stream_frames(n=16, H=180, W=320, cam=(10, 126, 87, 172), seed=1):
    """Grey frames: a changing «game» everywhere, a calm «room» inside the webcam box with a framed border."""
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = cam
    frames = []
    for i in range(n):
        f = rng.uniform(0, 255, (H, W)).astype(np.float32)          # game: different every frame
        f = (f + np.roll(f, 1, 0) + np.roll(f, 1, 1)) / 3
        room = np.full((y1 - y0, x1 - x0), 90.0, dtype=np.float32)
        room[10:30, 30 + i % 3: 55 + i % 3] = 170                  # the face moves a little
        f[y0:y1, x0:x1] = room
        f[y0:y1, x0] = f[y0:y1, x1 - 1] = 250                       # the overlay border
        f[y0, x0:x1] = f[y1 - 1, x0:x1] = 250
        frames.append(f)
    return np.stack(frames)


def _faces_at(cx, cy, n, w=0.04, h=0.1):
    return [(cx + 0.002 * (i % 2), cy, w, h, i) for i in range(n)]


def test_find_cam_box_finds_the_framed_webcam():
    frames = _stream_frames()
    W, H = 320, 180
    faces = _faces_at((10 + 43) / W, (126 + 20) / H, len(frames))
    out = streamer.find_cam_box(faces, frames)
    x, y, w, h = out["cam"]
    assert abs(x * W - 10) <= 2 and abs(y * H - 126) <= 2
    assert abs((x + w) * W - 87) <= 2 and abs((y + h) * H - 172) <= 2
    assert out["face"] is not None and out["note"] == ""


def test_find_cam_box_passes_by_a_false_face_in_a_sliver_at_the_edge():
    """A real stream: the detector saw a «face» in a thin strip at the edge more often than the streamer's own."""
    frames = _stream_frames()
    frames[:, 40:120, 0:8] = 90.0
    frames[:, 40:120, 8] = 250.0
    W, H = 320, 180
    false = _faces_at(4 / W, 80 / H, len(frames), w=0.015, h=0.08)
    real = _faces_at((10 + 43) / W, (126 + 20) / H, len(frames))[:10]
    assert streamer.find_cam_box(false, frames)["cam"] is None
    x, y, w, h = streamer.find_cam_box(false + real, frames)["cam"]
    assert abs(x * W - 10) <= 2 and abs(w * W - 77) <= 3


def test_find_cam_box_needs_a_face_in_one_place():
    frames = _stream_frames()
    wandering = [(0.1 + 0.08 * i, 0.5, 0.05, 0.1, i) for i in range(len(frames))]
    out = streamer.find_cam_box(wandering, frames)
    assert out["cam"] is None and "не знайдено" in out["note"]
    assert streamer.find_cam_box([], frames)["cam"] is None


def test_find_cam_box_skips_ordinary_videos_with_a_big_face():
    frames = _stream_frames()
    out = streamer.find_cam_box(_faces_at(0.5, 0.45, len(frames), w=0.2, h=0.45), frames)
    assert out["cam"] is None and "звичайне відео" in out["note"]


def test_find_cam_box_skips_a_podcast_where_the_room_is_as_calm_as_the_person():
    """A studio podcast: a framed shot, but around the person nothing changes more than the person does."""
    frames = _stream_frames()
    rng = np.random.default_rng(7)
    calm = np.full_like(frames[0], 90.0) + rng.uniform(0, 4, frames[0].shape).astype(np.float32)
    podcast = np.stack([np.where(np.abs(f - 90.0) < 1e-3, f, calm) for f in frames])  # the room instead of the game
    podcast[:, 126:172, 10:87] = frames[:, 126:172, 10:87]                             # the same «webcam» box
    W, H = 320, 180
    out = streamer.find_cam_box(_faces_at((10 + 43) / W, (126 + 20) / H, len(frames)), podcast)
    assert out["cam"] is None and "подкаст" in out["note"]


def test_find_cam_box_skips_a_webcam_bigger_than_half_the_frame():
    frames = _stream_frames(cam=(20, 10, 300, 175))
    W, H = 320, 180
    out = streamer.find_cam_box(_faces_at(0.5, 0.5, len(frames), w=0.15, h=0.25), frames)
    assert out["cam"] is None and "подкаст" in out["note"]


def test_clean_cam():
    assert streamer.clean_cam([0.1, 0.2, 0.3, 0.4]) == [0.1, 0.2, 0.3, 0.4]
    assert streamer.clean_cam([0.9, 0.9, 0.5, 0.5]) == [0.9, 0.9, 0.1, 0.1]  # kept inside the frame
    assert streamer.clean_cam(None) is None and streamer.clean_cam([1, 2]) is None and streamer.clean_cam(["a", 0, 0, 0]) is None


# ─── Layouts ─────────────────────────────────────────────────────────────────

def _inside(src):
    x, y, w, h = src
    return x >= -1e-6 and y >= -1e-6 and x + w <= 1 + 1e-4 and y + h <= 1 + 1e-4


def test_plan_top_fills_the_phone_and_puts_subtitles_on_the_seam():
    sp = streamer.plan(CAM, FACE, 1920, 1080)
    cam, game = sp["parts"]
    assert cam["role"] == "cam" and game["role"] == "game"
    assert cam["dst"][3] + game["dst"][3] == 1920 and game["dst"][1] == cam["dst"][3]
    assert sp["pos"] == pytest.approx(100 * cam["dst"][3] / 1920, abs=0.1)
    for p in sp["parts"]:
        assert _inside(p["src"])
        # the piece keeps the phone part's proportions (nothing stretched)
        src_aspect = p["src"][2] * 1920 / (p["src"][3] * 1080)
        assert src_aspect == pytest.approx(p["dst"][2] / p["dst"][3], rel=0.01)
    # the game crop is centred on the game (middle of the frame), the webcam crop stays inside the webcam
    assert game["src"][0] + game["src"][2] / 2 == pytest.approx(0.5, abs=0.01)
    assert cam["src"][0] >= CAM[0] and cam["src"][0] + cam["src"][2] <= CAM[0] + CAM[2] + 1e-4
    assert sp["blur"][0] <= CAM[0] and sp["blur"][2] >= CAM[2]


def test_clean_game_box():
    assert streamer.clean_look({})["game_box"] is None
    assert streamer.clean_game_box([0.5, 0.1, 0.4, 0.8]) == [0.5, 0.1, 0.4, 0.8]
    assert streamer.clean_game_box([0.9, 0.9, 0.5, 0.5]) == [0.9, 0.9, 0.1, 0.1]  # kept inside the frame
    assert streamer.clean_game_box([0, 0, 0.001, 0.001]) == [0.0, 0.0, 0.06, 0.06]
    for bad in (None, "x", [1, 2, 3], [0, 0, float("inf"), 1], ["a", 0, 1, 1]):
        assert streamer.clean_game_box(bad) is None
    assert streamer.clean_look({"game_box": [0.2, 0.2, 0.5, 0.5]})["game_box"] == [0.2, 0.2, 0.5, 0.5]
    assert streamer.clean_look({"game_box": "junk"}, {"game_box": [0.2, 0.2, 0.5, 0.5]})["game_box"] is None


def test_plan_top_with_free_game_box_shows_exactly_the_box():
    box = [0.5, 0.1, 0.4, 0.8]  # tall and narrow
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "top", "game_box": box})
    cam, game = sp["parts"]
    assert game["src"] == pytest.approx(box, abs=1e-3)
    assert cam["dst"][3] + game["dst"][3] == 1920


def test_plan_full_and_pip_use_the_free_game_box():
    box = [0.3, 0.2, 0.5, 0.4]
    for layout in ("full", "pip"):
        sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": layout, "game_box": box})
        game = next(p for p in sp["parts"] if p["role"] == "game")
        sx, sy, sw, sh = game["src"]
        assert sx >= box[0] - 1e-3 and sy >= box[1] - 1e-3 and sx + sw <= box[0] + box[2] + 1e-3 and sy + sh <= box[1] + box[3] + 1e-3


def test_plan_share_game_x_and_other_layouts():
    big = streamer.plan(CAM, FACE, 1920, 1080, {"share": 0.45})
    assert big["parts"][0]["dst"][3] == 864
    moved = streamer.plan(CAM, FACE, 1920, 1080, {"game_x": 0.7})
    g = moved["parts"][1]["src"]
    assert g[0] + g[2] / 2 == pytest.approx(0.7, abs=0.01)
    edge = streamer.plan(CAM, FACE, 1920, 1080, {"game_x": 1.0})
    assert _inside(edge["parts"][1]["src"])

    full = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "full"})
    # two windows: the webcam full width on top, under it the whole game without the strip where the webcam sits
    g, c = full["parts"]
    assert c["role"] == "cam" and c["dst"][:3] == [0, 0, 1080]
    assert full["bg"] and g["src"][0] >= CAM[0] + CAM[2] and g["src"][0] + g["src"][2] == pytest.approx(1.0, abs=1e-3)
    assert g["src"][3] == pytest.approx(1.0, abs=1e-3) and g["dst"][2] == 1080 and g["dst"][3] > 608
    assert abs(g["dst"][1] - c["dst"][3]) <= 1  # right under the webcam
    assert full["pos"] > 100 * (c["dst"][3] + g["dst"][3]) / 1920
    mid = streamer.plan([0.4, 0.05, 0.2, 0.25], None, 1920, 1080, {"layout": "full"})["parts"][0]
    assert mid["src"] == pytest.approx([0, 0, 1, 1], abs=0.002) and mid["dst"][3] == 607  # a webcam in the middle: nothing to cut, it is blurred
    # both windows moved and resized: the webcam smaller at the bottom right, the game bigger on top
    moved = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "full", "divider": True, "nick": "lebiga", "full_win": {
        "cam_w": 0.5, "cam_x": 1, "cam_y": 1, "game_w": 1.3, "game_cy": 0.3}})
    g, c = moved["parts"]
    assert c["dst"][0] + c["dst"][2] == 1080 and c["dst"][1] + c["dst"][3] == 1920 and c["dst"][2] == 540
    assert g["win"][2] == pytest.approx(1404, abs=1) and g["dst"][0] == 0 and g["dst"][2] == 1080
    assert moved["divider"] == [c["dst"][0], c["dst"][1] + c["dst"][3] - 3, 540, 6]
    assert moved["nick"]["x"] == c["dst"][0] + 36 and moved["nick"]["y"] == c["dst"][1] + 48
    assert streamer.clean_look({"full_win": {"cam_w": 7, "x": 1}})["full_win"] == {"cam_w": 1.0}
    assert streamer.clean_look({"full_win": {"x": 1}})["full_win"] is None

    pip = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip"})
    game, cam = pip["parts"]
    assert game["dst"] == [0, 0, 1080, 1920] and cam["border"] > 0
    assert pip["hook_pos"] > 100 * (cam["dst"][1] + cam["dst"][3]) / 1920  # the title goes under the window

    none = streamer.plan(None, None, 1920, 1080)
    assert none["layout"] == "game" and len(none["parts"]) == 1 and none["blur"] is None


def _samples(spec, step=0.25):
    """spec: [(seconds, faces)] → face samples like vertical_render.detect_faces."""
    out, t = [], 0.0
    for sec, faces in spec:
        for _ in range(int(round(sec / step))):
            out.append([round(t, 3), faces])
            t += step
    return out


WEBCAM_FACE = [0.14, 0.82, 0.04, 0.09, 0.9]


def test_scenes_chat_and_moved_webcam():
    s = _samples([(3, [WEBCAM_FACE]), (3, [[0.55, 0.4, 0.2, 0.42, 0.9]]), (1, []), (4, [[0.85, 0.2, 0.04, 0.09, 0.9]])])
    out = streamer.scenes(s, CAM, FACE)
    assert [o["kind"] for o in out] == ["chat", "cam"]
    chat, moved = out
    assert chat["start"] == 3.0 and chat["end"] == 7.0 and chat["x"] == 0.55  # the faceless second stays in the scene
    assert moved["start"] == 7.0 and moved["end"] == 11.0
    # the webcam keeps its size and moves with the face
    assert moved["cam"][2:] == CAM[2:]
    assert moved["cam"][0] == pytest.approx(CAM[0] + 0.85 - FACE[0], abs=1e-3)
    assert moved["cam"][1] == pytest.approx(CAM[1] + 0.2 - FACE[1], abs=1e-3)


def test_scenes_ignore_noise():
    # a short close-up, a game character walking around, a face next to the webcam face: nothing changes
    walking = [(0.5, [[0.3 + 0.1 * i, 0.4, 0.04, 0.09, 0.9]]) for i in range(8)]
    s = _samples([(3, [WEBCAM_FACE]), (1, [[0.5, 0.4, 0.25, 0.45, 0.9]]), (2, [WEBCAM_FACE])] + walking)
    assert streamer.scenes(s, CAM, FACE) == []
    cutscene = _samples([(4, [WEBCAM_FACE, [0.6, 0.4, 0.3, 0.5, 0.9]])])
    assert streamer.scenes(cutscene, CAM, FACE) == []
    assert streamer.scenes(_samples([(5, [[0.5, 0.4, 0.3, 0.5, 0.9]])]), None) == []
    assert streamer.scenes([], CAM) == []


def test_with_scenes_builds_each_picture():
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip"})
    out = streamer.with_scenes(sp, [{"kind": "chat", "start": 1, "end": 3, "x": 0.98},
                                    {"kind": "cam", "start": 3, "end": 6, "cam": [0.7, 0.05, 0.24, 0.26], "face": [0.82, 0.15]}], 1920, 1080)
    chat, moved = out["scenes"]
    assert _inside(chat["src"]) and chat["src"][2] == pytest.approx(1080 * 1080 / 1920 / 1920, abs=1e-3)
    assert moved["plan"]["layout"] == "pip" and moved["plan"]["blur"][0] < 0.7 < moved["plan"]["blur"][0] + 0.3
    assert "[0:v]fps=30,split=3" in streamer.video_filter(out, 1920, 1080)


def test_clean_look_ranges():
    lk = streamer.clean_look({"layout": "weird", "share": 5, "cam_zoom": 0, "game_zoom": "x", "cam_fx": None,
                              "pip_w": 0.1, "frame": "pink", "nick": "  {\\b1}Лебіга\n  " + "x" * 40, "round": 1})
    assert lk["layout"] == "top" and lk["share"] == 0.6 and lk["cam_zoom"] == 1.0 and lk["game_zoom"] == 1.0
    assert lk["cam_fx"] is None and lk["pip_w"] == 0.25 and lk["frame"] == "white" and lk["round"] is True
    assert "{" not in lk["nick"] and "\\" not in lk["nick"] and len(lk["nick"]) == 30
    # a partial change keeps the rest of the base
    assert streamer.clean_look({"cam_zoom": 2}, {"layout": "pip", "pip_w": 0.6}) == {
        **streamer.LOOK_DEFAULT, "layout": "pip", "pip_w": 0.6, "cam_zoom": 2.0}


def test_plan_zoom_pan_window_and_styling():
    base = streamer.plan(CAM, FACE, 1920, 1080)
    z = streamer.plan(CAM, FACE, 1920, 1080, {"cam_zoom": 2, "game_zoom": 2})
    for i in (0, 1):  # twice closer = half the piece, same place on the phone
        assert z["parts"][i]["src"][2] == pytest.approx(base["parts"][i]["src"][2] / 2, rel=0.01)
        assert z["parts"][i]["dst"] == base["parts"][i]["dst"]
    # panning inside the webcam: the crop follows cam_fx/cam_fy and stays inside the webcam
    left = streamer.plan(CAM, FACE, 1920, 1080, {"cam_zoom": 2, "cam_fx": 0.0, "cam_fy": 0.0})["parts"][0]["src"]
    right = streamer.plan(CAM, FACE, 1920, 1080, {"cam_zoom": 2, "cam_fx": 1.0, "cam_fy": 1.0})["parts"][0]["src"]
    assert left[0] < right[0] and left[1] < right[1]
    for c in (left, right):
        assert c[0] >= CAM[0] and c[0] + c[2] <= CAM[0] + CAM[2] + 1e-4
    low = streamer.plan(CAM, FACE, 1920, 1080, {"game_zoom": 2, "game_y": 1.0})["parts"][1]["src"]
    assert low[1] + low[3] == pytest.approx(1.0, abs=1e-3)

    pip = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "pip_w": 0.6, "pip_x": 1, "pip_y": 1,
                                                 "round": True, "frame": "gold", "nick": "lebiga"})
    cam = pip["parts"][1]
    assert cam["dst"][2] == 648 + 12 and cam["dst"][0] + cam["dst"][2] == 1080 and cam["dst"][1] + cam["dst"][3] == 1920
    assert cam["radius"] > 0 and cam["color"] == "E6C068" and pip["hook_pos"] is None
    nk = pip["nick"]
    assert nk["text"] == "lebiga" and nk["style"] == "twitch" and nk["y"] + nk["h"] < cam["dst"][1]  # above a bottom window
    up = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "nick": "x"})
    assert up["nick"]["y"] > up["parts"][1]["dst"][1] + up["parts"][1]["dst"][3]
    # the window can be as wide as the phone; the nick can be moved anywhere and stays on the phone
    wide = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "pip_w": 1.0, "pip_y": 0.4, "nick": "lebiga", "nick_x": 0.9, "nick_y": 0.5})
    assert wide["parts"][1]["dst"][0] == 0 and wide["parts"][1]["dst"][2] == 1080
    assert wide["nick"]["x"] + wide["nick"]["w"] == 1080 and wide["nick"]["y"] == 960
    plain = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "frame": "none"})
    assert plain["parts"][1]["border"] == 0 and plain["parts"][1]["color"] is None

    top = streamer.plan(CAM, FACE, 1920, 1080, {"divider": True, "frame": "cam", "nick": "lebiga"})
    ch = top["parts"][0]["dst"][3]
    assert top["divider"] == [0, ch - 3, 1080, 6] and top["divider_color"] == "9146FF"
    assert (top["nick"]["x"], top["nick"]["y"], top["nick"]["style"]) == (36, 48, "twitch")
    assert base["divider"] is None and base["nick"] is None


@pytest.mark.parametrize("style", list(streamer.NICK_STYLES))
def test_nick_styles_draw_plates_and_text(style):
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"nick": "lebiga", "nick_style": style})
    nk = sp["nick"]
    w, h = streamer.nick_size("lebiga", style)
    assert (nk["w"], nk["h"]) == (w, h) and w > h > 40
    ev = streamer.nick_events(nk)
    text = [e for e in ev if ",Nick," in e]
    assert text and all(("LEBIGA" if streamer.NICK_STYLES[style][2] else "lebiga") in e for e in text)
    assert (style in ("neon", "bold")) == (not any("NickShape" in e for e in ev))  # these two have no plate


def test_nick_ass_adds_to_subtitles_or_makes_its_own():
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"nick": "lebiga"})
    own = streamer.nick_ass(None, sp)
    assert "Style: Nick" in own and "lebiga" in own and "[Events]" in own
    subs = vr.build_ass([{"word": "привіт", "start": 0, "end": 1}], 2, "hl", 70)
    both = streamer.nick_ass(subs, sp)
    assert "Style: Nick" in both and both.count("[Events]") == 1 and "ПРИВІТ" in both
    assert streamer.nick_ass(subs, {"nick": None}) == subs


@needs_ffmpeg
def test_render_with_scenes_real(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True, timeout=60)
    sp = streamer.with_scenes(streamer.plan(CAM, FACE, 640, 360, {"nick": "lebiga"}),
                              [{"kind": "chat", "start": 0.5, "end": 1.5, "x": 0.5},
                               {"kind": "cam", "start": 1.5, "end": 2.5, "cam": [0.7, 0.1, 0.24, 0.26], "face": [0.8, 0.2]}], 640, 360)
    out = tmp_path / "v.mp4"
    vr.render_vertical(str(src), 0, 3, str(out), vr.Layout("stream", stream=sp), streamer.nick_ass(None, sp))
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(out)], capture_output=True, text=True, timeout=30).stdout.strip()
    assert info == "1080,1920"


@needs_ffmpeg
@pytest.mark.parametrize("look", [{"layout": "top", "divider": True, "nick": "lebiga", "cam_zoom": 1.5},
                                  {"layout": "full", "game_zoom": 1.4, "nick": "lebiga", "nick_style": "tape"},
                                  {"layout": "full", "full_win": {"cam_w": 0.5, "cam_x": 1, "cam_y": 0.8, "game_w": 1.5, "game_cy": 0.3}},
                                  {"layout": "top", "nick": "lebiga", "nick_style": "neon"},
                                  {"layout": "pip", "pip_w": 1.0, "nick": "lebiga", "nick_style": "pill"},
                                  {"layout": "pip", "round": True, "frame": "gold", "pip_x": 1, "pip_y": 1},
                                  {"layout": "pip", "frame": "none"}, None])
def test_render_each_layout_real(tmp_path, look):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(src)], check=True, timeout=60)
    sp = streamer.plan(CAM if look else None, FACE, 640, 360, look)
    out = tmp_path / "v.mp4"
    vr.render_vertical(str(src), 0, 2, str(out), vr.Layout("stream", stream=sp), streamer.nick_ass(None, sp))
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(out)], capture_output=True, text=True, timeout=30).stdout.strip()
    assert info == "1080,1920"


def test_normalize_stream_opts():
    o = vr.normalize_opts({"frame": "stream", "stream_look": {"layout": "pip", "share": 0.9}})
    assert o["frame"] == "stream" and o["stream_look"]["layout"] == "pip" and o["stream_look"]["share"] == 0.6
    assert vr.normalize_opts({"stream_look": "x"})["stream_look"] is None
    assert vr.normalize_opts({})["stream_look"] is None


# ─── API ─────────────────────────────────────────────────────────────────────

def _project(tmp_path):
    pid = f"strm_{uuid.uuid4().hex[:8]}"
    src = tmp_path / "stream.mp4"
    src.write_bytes(b"x" * 2000)
    db.create_project(pid, "Стрім", str(src), 60.0)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 15.0, "title": "1 проти 3", "hook": "h", "reason": "r", "score": 90}])
    return pid, db.get_candidate_clips(pid)[0]["clip_index"]


def test_stream_api_detects_once_moves_frame_and_renders(tmp_path, monkeypatch):
    pid, idx = _project(tmp_path)
    calls = {"detect": 0, "render": [], "ass": []}

    def fake_detect(source, **k):
        calls["detect"] += 1
        return {"cam": CAM, "face": FACE, "w": 1920, "h": 1080, "note": ""}

    def fake_render(source, start, end, output_path, layout, ass_text, has_nvenc=False, timeout=900, cuts_rel=None, fx=None, plate_pic=None, **_extra):
        calls["render"].append(layout)
        calls["ass"].append(ass_text)
        Path(output_path).write_bytes(b"mp4" * 1000)
        return output_path

    monkeypatch.setattr(streamer, "detect_webcam", fake_detect)
    # the streamer fills the screen for 2-4.5 s of the clip
    samples = [[i * 0.25, [[0.12, 0.83, 0.04, 0.09, 0.9]] if not 8 <= i < 18 else [[0.5, 0.45, 0.25, 0.45, 0.9]]] for i in range(20)]
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 1920, "h": 1080, "samples": samples, "cuts": []})
    monkeypatch.setattr(vr, "detect_cuts", lambda *a, **k: [])
    monkeypatch.setattr(vr, "render_vertical", fake_render)
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], [], "uk"))

    info = client.get(f"/api/projects/{pid}/stream").json()
    assert info["cam"] == CAM and info["auto"] is True and info["look"] == streamer.LOOK_DEFAULT
    client.get(f"/api/projects/{pid}/stream")
    assert calls["detect"] == 1  # kept in stream.json

    plan = client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan?frame=stream").json()
    assert plan["layout"]["kind"] == "stream" and plan["layout"]["stream"]["layout"] == "top"
    assert plan["src"] == {"w": 1920, "h": 1080}
    assert [(sc["kind"], sc["start"], sc["end"]) for sc in plan["layout"]["stream"]["scenes"]] == [("chat", 2.0, 4.5)]
    assert "на весь екран" in plan["layout"]["note"]

    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"frame": "stream"}})
    assert client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=false").status_code == 200
    assert calls["render"][-1].kind == "stream" and calls["render"][-1].stream["layout"] == "top"

    # the video's look: partial changes are merged, every clip without its own look follows, a new render
    r = client.put(f"/api/projects/{pid}/stream", json={"keep_cam": True, "look": {"layout": "full", "game_zoom": 1.5}})
    assert r.json()["look"]["layout"] == "full" and r.json()["look"]["game_zoom"] == 1.5 and r.json()["cam"] == CAM
    r = client.put(f"/api/projects/{pid}/stream", json={"keep_cam": True, "look": {"nick": "lebiga"}})
    assert r.json()["look"]["layout"] == "full" and r.json()["look"]["nick"] == "lebiga"
    client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=false")
    assert len(calls["render"]) == 2 and calls["render"][-1].stream["layout"] == "full"
    assert calls["render"][-1].stream["nick"]["text"] == "lebiga"
    assert calls["ass"][-1] and "lebiga" in calls["ass"][-1]  # the nick even without subtitles

    # one clip with its own look
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"frame": "stream", "stream_look": {"layout": "pip"}}})
    plan = client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan").json()
    assert plan["layout"]["stream"]["layout"] == "pip"
    client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=false")
    assert calls["render"][-1].stream["layout"] == "pip"
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"frame": "stream"}})

    # moving the frame: saved, marked as the user's, the look stays, a new render
    r = client.put(f"/api/projects/{pid}/stream", json={"cam": [0.7, 0.7, 0.28, 0.28]})
    assert r.status_code == 200 and r.json()["auto"] is False and r.json()["face"] is None
    assert r.json()["look"]["layout"] == "full"
    n = len(calls["render"])
    client.post(f"/api/projects/{pid}/clips/{idx}/vertical?subs=false")
    assert len(calls["render"]) == n + 1

    # no webcam: the game only, and a clear note
    client.put(f"/api/projects/{pid}/stream", json={"cam": None})
    plan = client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan?frame=stream").json()
    assert plan["layout"]["stream"]["layout"] == "game" and "лише гру" in plan["layout"]["note"]

    client.post(f"/api/projects/{pid}/stream/redetect")
    assert calls["detect"] == 2
    assert client.get(f"/api/projects/{pid}/stream").json()["look"]["nick"] == "lebiga"  # kept across a new search


def test_stream_old_file_with_game_x_still_works(tmp_path):
    pid, _ = _project(tmp_path)
    path = server._stream_path(pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"cam": [0.02, 0.7, 0.24, 0.26], "face": null, "w": 1920, "h": 1080, "note": "", "auto": true, "game_x": 0.3}',
                    encoding="utf-8")
    info = client.get(f"/api/projects/{pid}/stream").json()
    assert info["look"]["game_x"] == 0.3 and "game_x" not in info
    r = client.put(f"/api/projects/{pid}/stream", json={"keep_cam": True, "look": {"cam_zoom": 2}})
    assert r.json()["look"]["game_x"] == 0.3 and r.json()["look"]["cam_zoom"] == 2 and "game_x" not in r.json()


def test_stream_api_unknown_project():
    assert client.get("/api/projects/nope_123/stream").status_code == 404


def test_webcam_search_after_analysis_switches_stream_on(tmp_path, monkeypatch):
    from backend import job_runner
    pid, idx = _project(tmp_path)
    src = str(tmp_path / "stream.mp4")
    monkeypatch.setattr(job_runner, "OUTPUT_DIR", str(server.OUTPUT_DIR))
    monkeypatch.setattr(streamer, "detect_webcam", lambda s, **k: {"cam": CAM, "face": FACE, "w": 1920, "h": 1080, "note": ""})
    job_runner._find_webcam_once(pid, src)
    info = client.get(f"/api/projects/{pid}/stream?detect=false").json()
    assert info["known"] and info["use"] is True and info["cam"] == CAM
    # a clip nobody touched renders as «Стрім»; a clip with its own frame keeps it
    plan = client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan").json()
    assert plan["opts"]["frame"] == "stream" and plan["layout"]["kind"] == "stream"
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"frame": "blur"}})
    monkeypatch.setattr(server, "_clip_faces", lambda *a, **k: {"w": 1920, "h": 1080, "faces": [], "duration": 5})
    monkeypatch.setattr(vr, "plan_layout", lambda *a, **k: vr.Layout("blur"))
    assert client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan").json()["opts"]["frame"] == "blur"
    # switched off for the video: untouched clips are ordinary again; a second search does not run
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {}})
    client.put(f"/api/projects/{pid}/stream", json={"keep_cam": True, "use": False})
    assert client.get(f"/api/projects/{pid}/clips/{idx}/vertical-plan").json()["opts"]["frame"] == "auto"
    monkeypatch.setattr(streamer, "detect_webcam", lambda *a, **k: pytest.fail("searched twice"))
    job_runner._find_webcam_once(pid, src)


def test_webcam_search_after_analysis_never_fails_the_job(tmp_path, monkeypatch):
    from backend import job_runner
    pid, _ = _project(tmp_path)
    monkeypatch.setattr(job_runner, "OUTPUT_DIR", str(server.OUTPUT_DIR))
    monkeypatch.setattr(streamer, "detect_webcam", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bad video")))
    job_runner._find_webcam_once(pid, str(tmp_path / "stream.mp4"))
    job_runner._find_webcam_once(pid, str(tmp_path / "missing.mp4"))
    assert client.get(f"/api/projects/{pid}/stream?detect=false").json() == {"known": False}


def test_quick_look_changes_never_fail_or_search_again(tmp_path, monkeypatch):
    """Fast clicks send several saves at once: each must succeed, none may see half a file and search again."""
    from concurrent.futures import ThreadPoolExecutor
    pid, _ = _project(tmp_path)
    calls = {"detect": 0}

    def fake_detect(source, **k):
        calls["detect"] += 1
        return {"cam": CAM, "face": FACE, "w": 1920, "h": 1080, "note": ""}

    monkeypatch.setattr(streamer, "detect_webcam", fake_detect)
    client.get(f"/api/projects/{pid}/stream")
    styles = list(streamer.NICK_STYLES) * 8

    def put(s):
        return client.put(f"/api/projects/{pid}/stream", json={"keep_cam": True, "look": {"nick": "lebiga", "nick_style": s}}).status_code

    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(put, styles))
    assert set(codes) == {200} and calls["detect"] == 1
    info = client.get(f"/api/projects/{pid}/stream").json()
    assert info["look"]["nick"] == "lebiga" and info["cam"] == CAM
    assert not list(server._stream_path(pid).parent.glob("*.tmp"))


def test_save_info_is_whole(tmp_path):
    p = tmp_path / "a" / "stream.json"
    streamer.save_info(str(p), {"cam": CAM})
    streamer.save_info(str(p), {"cam": None})
    assert json.loads(p.read_text(encoding="utf-8")) == {"cam": None} and [f.name for f in p.parent.iterdir()] == ["stream.json"]


def test_game_window_in_pip_layout():
    """«Гра на весь екран»: the game can be a 16:9 window too; untouched it still fills the phone."""
    full = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip"})
    g = full["parts"][0]
    assert g["dst"] == [0, 0, 1080, 1920] and not full["bg"] and g["win"][3] == 1920.0 and g["win"][2] > 3000
    # the whole game at the phone's width, in the middle: the rest is blurred game
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "game_w": 1.0, "game_cy": 0.5})
    g = sp["parts"][0]
    assert sp["bg"] and g["src"] == [0.0, 0.0, 1.0, 1.0] and g["dst"] == [0, 656, 1080, 607]
    # sticking out of the phone: only the seen piece of the game, never less than 120 px left on the phone
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "game_w": 0.6, "game_cx": 5, "game_cy": -3})
    g = sp["parts"][0]
    assert g["dst"][0] == 1080 - 120 and g["dst"][2] == 120 and g["dst"][1] == 0
    assert abs(g["src"][2] - 120 / 648) < 0.002 and g["src"][0] == 0.0
    # zoom inside the window
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "game_w": 1.0, "game_zoom": 2, "game_x": 0.75, "game_y": 0.25})
    assert sp["parts"][0]["src"] == [0.5, 0.0, 0.5, 0.5]
    # a window bigger than the phone covers it: no background needed
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip", "game_w": 3.5})
    assert not sp["bg"] and sp["parts"][0]["dst"] == [0, 0, 1080, 1920]
    assert streamer.clean_look({"game_w": 9, "game_cx": "x"})["game_w"] == 4.0
    assert streamer.clean_look({"game_w": None})["game_w"] is None


def test_render_game_window_real(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True, timeout=60)
    for lk in ({"layout": "pip", "game_w": 0.8, "game_cx": 0.4, "game_cy": 0.6, "game_zoom": 1.3},
               {"layout": "pip", "game_w": 0.5, "game_cx": 1.2, "game_cy": 0.95}):
        sp = streamer.plan(CAM, FACE, 640, 360, lk)
        out = tmp_path / "v.mp4"
        vr.render_vertical(str(src), 0, 2, str(out), vr.Layout("stream", stream=sp), streamer.nick_ass(None, sp))
        info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                               "-of", "csv=p=0", str(out)], capture_output=True, text=True, timeout=30).stdout.strip()
        assert info == "1080,1920"


def test_detect_webcam_takes_detector_tuples_with_landmarks(monkeypatch):
    """Regression: the face detector returns (x, y, w, h, score, landmarks); webcam search unpacked 5 values
    and every «Стрім: вебка + гра» failed with «too many values to unpack (expected 5)»."""
    W, H = 640, 360
    frame = np.zeros((H, W, 3), dtype=np.uint8)
    seen = []

    def fake_make_detector(w, h):
        def detect(img):
            return [(20.0, 250.0, 60.0, 70.0, 0.9, [0.0] * 10), (300.0, 100.0, 40.0, 40.0, 0.3, None)]
        return detect

    def fake_find(faces, frames):
        seen.extend(faces)
        return {"cam": [0.0, 0.6, 0.2, 0.4], "face": [0.08, 0.79]}

    monkeypatch.setattr(vr, "_make_detector", fake_make_detector)
    monkeypatch.setattr(vr, "probe_size", lambda s: (1280, 720))
    monkeypatch.setattr(streamer, "_duration", lambda s: 60.0)
    monkeypatch.setattr(streamer, "_grab", lambda s, t, w, h: frame)
    monkeypatch.setattr(streamer, "find_cam_box", fake_find)
    res = _REAL_DETECT_WEBCAM("x.mp4", samples=4)
    assert res["cam"] == [0.0, 0.6, 0.2, 0.4]
    assert len(seen) == 4  # one confident face per frame, the weak one dropped
    cx, cy, fw, fh, k = seen[0]
    assert (cx, cy) == pytest.approx(((20 + 30) / W, (250 + 35) / H))


def test_clip_own_webcam_frame_replaces_the_videos_only_for_that_clip():
    """An edit of «Рамки на кадрі» is kept in the clip (opts.stream_cam); other clips keep the video's frame."""
    from backend import server
    vr = __import__("vertical_render")
    info = {"cam": [0.0, 0.5, 0.3, 0.3], "face": [0.1, 0.6], "w": 1920, "h": 1080}
    assert vr.normalize_opts({})["stream_cam"] is None
    assert vr.normalize_opts({"stream_cam": [0.5, 0.5, 0.2, 0.2]})["stream_cam"] == [0.5, 0.5, 0.2, 0.2]
    assert vr.normalize_opts({"stream_cam": False})["stream_cam"] is False
    assert vr.normalize_opts({"stream_cam": "x"})["stream_cam"] is None
    assert server._clip_stream_info(info, {"stream_cam": None}) is info  # follows the video
    own = server._clip_stream_info(info, {"stream_cam": [0.5, 0.5, 0.2, 0.2]})
    assert own["cam"] == [0.5, 0.5, 0.2, 0.2] and own["face"] is None and info["cam"] == [0.0, 0.5, 0.3, 0.3]
    assert server._clip_stream_info(info, {"stream_cam": False})["cam"] is None


def test_template_never_touches_stream_frames():
    """A template carries no webcam frame or stream look, and applying it leaves a clip's own ones."""
    vr = __import__("vertical_render")
    tpl = vr.template_of({"frame": "stream", "stream_look": {"layout": "pip"}, "stream_cam": [0.1, 0.1, 0.2, 0.2]})
    assert "stream_look" not in tpl and "stream_cam" not in tpl
    merged = vr.apply_template({"frame": "stream", "stream_look": {"layout": "full"}, "stream_cam": [0.3, 0.3, 0.2, 0.2]}, tpl)
    assert merged["stream_look"]["layout"] == "full" and merged["stream_cam"] == [0.3, 0.3, 0.2, 0.2]


def test_pip_graph_has_no_full_frame_blur():
    fc = streamer.video_filter(streamer.plan(CAM, FACE, 1920, 1080, {"layout": "pip"}), 1920, 1080)
    assert fc.startswith("[0:v]fps=30,")
    assert "boxblur" not in fc  # the game crop does not contain the webcam, so nothing to blur


def test_a_webcam_from_an_old_search_is_checked_once_more(tmp_path, monkeypatch):
    """Older searches took some interviews for streams; the wrong «Стрім» goes off, a box in use or set by hand stays."""
    pid, idx = _project(tmp_path)
    path = server._stream_path(pid)
    old = {"cam": CAM, "face": FACE, "w": 1920, "h": 1080, "note": "", "auto": True, "look": {}, "use": True}
    talk = {"cam": None, "face": None, "w": 1920, "h": 1080, "note": streamer.NOT_A_STREAM}
    calls = []
    monkeypatch.setattr(streamer, "detect_webcam", lambda s, **k: calls.append(s) or talk)

    def put(info):
        path.write_text(json.dumps(info), encoding="utf-8")

    put(old)
    assert client.get(f"/api/projects/{pid}/stream?detect=false").json() == {"known": False}
    info = client.get(f"/api/projects/{pid}/stream").json()
    assert (info["cam"], info["use"]) == (None, False)
    assert client.get(f"/api/projects/{pid}/stream?detect=false").json()["known"] is True
    assert server._clip_vertical_opts(pid, {"vertical_opts": {}})["frame"] == "auto"
    assert len(calls) == 1

    put({**old, "auto": False})  # the user's own box
    assert client.get(f"/api/projects/{pid}/stream").json()["cam"] == CAM
    put(old)
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"vertical_opts": {"frame": "stream"}})  # the user works with it
    assert client.get(f"/api/projects/{pid}/stream").json()["cam"] == CAM
    assert len(calls) == 1


def test_whole_frame_chosen_for_the_video_beats_an_old_webcam_search(tmp_path):
    pid, _ = _project(tmp_path)
    db.set_project_framing(pid, "blur")
    info = {"cam": CAM, "face": FACE, "w": 1920, "h": 1080, "note": "", "auto": True, "use": True}
    server._stream_path(pid).write_text(json.dumps(info), encoding="utf-8")
    assert server._clip_vertical_opts(pid, {"vertical_opts": {}})["frame"] == "blur"
    server._stream_path(pid).write_text(json.dumps({**info, "v": streamer.DETECT_VERSION}), encoding="utf-8")
    assert server._clip_vertical_opts(pid, {"vertical_opts": {}})["frame"] == "stream"  # picked by the user since


def test_default_subtitles_leave_a_webcam_window_moved_down():
    """«Гра на весь екран»: the window dragged to the bottom would lie under the subtitles: they go above it."""
    cam = [0.02, 0.66, 0.26, 0.3]
    assert streamer.plan(cam, None, 1920, 1080, {"layout": "pip"})["pos"] is None  # window on top: the usual height
    sp = streamer.plan(cam, None, 1920, 1080, {"layout": "pip", "pip_y": 0.75})
    win = next(p for p in sp["parts"] if p["role"] == "cam")["dst"]
    assert sp["pos"] == pytest.approx(100 * win[1] / 1920 - 6, abs=0.1)


def test_webcam_search_runs_ahead_and_its_answer_is_used(monkeypatch):
    """It looks at the video while Whisper listens; the search for clips takes that answer and does not look again."""
    from backend import job_runner
    looks = []
    monkeypatch.setattr(job_runner, "_find_webcam_once", lambda *a: looks.append(a) or True)
    monkeypatch.setattr(job_runner, "_reaction_hints", lambda *a: looks.append("hints") or {})
    monkeypatch.setattr(job_runner, "analyze_and_find_clips", lambda **k: [])
    ahead = job_runner._webcam_ahead("p", "v.mp4")
    with pytest.raises(RuntimeError):  # no clips from Gemini here
        job_runner.find_clips_for("p", {"source_path": "v.mp4", "duration": 100.0}, [], [], "uk", 1, "Viral Hooks", webcam=ahead)
    assert looks == [("p", "v.mp4"), "hints"]


def test_webcam_search_does_not_bring_back_a_deleted_video(monkeypatch, tmp_path):
    from backend import job_runner
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    monkeypatch.setattr(job_runner, "OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(streamer, "detect_webcam", lambda p: {"cam": None, "face": None, "w": 1, "h": 1, "note": ""})
    assert job_runner._find_webcam_once("deleted_video", str(src)) is False
    assert not (tmp_path / "out").exists()


WINS = {"cam": {"d": [0.1, 0.05, 0.5, 0.2], "z": 1.5, "r": True, "f": "gold"}, "game": {"d": [0, 0.3, 1, 0.5], "c": [0.6, 0.5]},
        "extra": [{"d": [0.5, 0.75, 0.4, 0.15], "b": [0.5, 0.5, 0.4, 0.4]}]}


def test_free_windows_plan():
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"free": True, "wins": WINS})
    assert sp["layout"] == "free" and sp["bg"] and [p["role"] for p in sp["parts"]] == ["game", "cam", "extra"]
    assert sp["parts"][1]["dst"] == [108, 96, 540, 384] and sp["parts"][1]["border"] == streamer.PIP_BORDER
    # one right on the other over the whole phone: no blurred picture behind, the subtitles on the seam
    stack = {"cam": {"d": [0, 0, 1, 0.3]}, "game": {"d": [0, 0.3, 1, 0.7]}}
    sp = streamer.plan(CAM, FACE, 1920, 1080, {"free": True, "wins": stack, "divider": True})
    assert not sp["bg"] and sp["pos"] == 30.0 and sp["divider"] == [0, 573, 1080, 6]
    # a hidden webcam is not blurred in the game; all hidden: only the blurred picture
    off = streamer.plan(CAM, FACE, 1920, 1080, {"free": True, "wins": {**stack, "cam": {"d": [0, 0, 1, 0.3], "off": True}}})
    assert off["blur"] is None and [p["role"] for p in off["parts"]] == ["game"]
    # wins without free wait for «Моя»; an old look has neither key
    lk = streamer.clean_look({"wins": stack})
    assert "free" not in lk and "wins" in lk and streamer.plan(CAM, FACE, 1920, 1080, lk)["layout"] == "top"
    assert streamer.clean_look({"free": False, "wins": None}, {"free": True, "wins": stack}) == streamer.LOOK_DEFAULT
    assert streamer.clean_look({"free": True}) == streamer.LOOK_DEFAULT


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg")
@pytest.mark.parametrize("wins", [WINS, {"cam": {"d": [0, 0, 1, 0.3]}, "game": {"d": [0, 0.3, 1, 0.7]}}, {"game": {"d": [0, 0, 1, 1], "off": True}, "cam": {"d": [0, 0, 1, 1], "off": True}}])
def test_render_free_windows_real(tmp_path, wins):
    src, out = tmp_path / "s.mp4", tmp_path / "o.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1", "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True, timeout=60)
    sp = streamer.plan(CAM, FACE, 640, 360, {"free": True, "wins": wins, "nick": "lebiga"})
    vr.render_vertical(str(src), 0, 1, str(out), vr.Layout("stream", stream=sp), streamer.nick_ass(None, sp))
    assert vr.probe_size(str(out)) == (1080, 1920)
