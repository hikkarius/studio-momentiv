"""
tests/test_source_crop.py — «Обрізка джерела»: the frame is trimmed first, every framing mode works on the rest.
"""
import shutil
import subprocess

import pytest

import vertical_render as vr


def test_normalize_crop_keeps_only_real_trims():
    assert vr.normalize_crop(None) == [] and vr.normalize_crop([0, 0, 1, 1]) == []
    assert vr.normalize_crop([0.001, 0.0, 0.998, 1.0]) == []  # nothing really cut
    assert vr.normalize_crop([0.5, 0, 0.5, 0.82]) == [0.5, 0.0, 0.5, 0.82]
    assert vr.normalize_crop([0.9, 0.9, 0.5, 0.5]) == [0.5, 0.5, 0.5, 0.5]  # pushed back inside the frame
    assert vr.normalize_crop([0, 0, 0.01, 0.01]) == [0.0, 0.0, 0.15, 0.15]  # never thinner than CROP_MIN
    assert vr.normalize_crop(["a", 1, 1, 1]) == [] and vr.normalize_crop([0, 0, float("nan"), 1]) == []
    assert vr.normalize_opts({"crop": [0, 0, 1, 0.8]})["crop"] == [0.0, 0.0, 1.0, 0.8]
    assert "crop" not in vr.normalize_opts({"crop": [0, 0, 1, 1]})  # untouched clips keep their cache


def test_crop_px_is_even_and_inside():
    x, y, w, h = vr.crop_px([0.1, 0.0, 0.5, 0.82], 1920, 1080)
    assert (x, y, w, h) == (192, 0, 960, 886) and all(v % 2 == 0 for v in (x, y, w, h))
    x, y, w, h = vr.crop_px([0.999, 0.0, 0.15, 1.0], 101, 55)
    assert x + w <= 101 and y + h <= 55 and w % 2 == 0


def test_faces_move_into_the_trimmed_frame():
    faces = {"w": 1000, "h": 500, "cuts": [], "samples": [[0.0, [[0.75, 0.3, 0.1, 0.2, 0.9, 0.5], [0.2, 0.3, 0.1, 0.2, 0.9, 0.1]]]]}
    out = vr.crop_faces(faces, [0.5, 0, 0.5, 1.0], 1000, 500)
    assert (out["w"], out["h"]) == (500, 500)
    assert out["samples"][0][1] == [[0.5, 0.3, 0.2, 0.2, 0.9, 0.5]]  # the left face is cut off, the right one is re-based


def test_webcam_frame_in_the_trimmed_frame():
    crop = [0.0, 0.0, 1.0, 0.8]
    assert vr.crop_box([0.0, 0.66, 0.26, 0.3], crop, 1920, 1080) is None  # mostly cut off: no webcam
    assert vr.crop_box([0.0, 0.0, 0.26, 0.3], crop, 1920, 1080) == [0.0, 0.0, 0.26, 0.375]
    assert vr.crop_point([0.1, 0.9], crop, 1920, 1080) is None
    assert vr.crop_point([0.1, 0.4], crop, 1920, 1080) == [0.1, 0.5]


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def _source(tmp_path):
    """320x180: red top 3/4, a green strip at the bottom (the «чужі субтитри»); the right quarter is blue."""
    src = tmp_path / "v.mp4"
    vf = "drawbox=x=0:y=135:w=320:h=45:color=0x00ff00:t=fill,drawbox=x=240:y=0:w=80:h=135:color=0x0000ff:t=fill"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0xff0000:size=320x180:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "4", "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    return src


def _colors(path):
    """The share of green and blue-ish pixels over the whole first frame of the output."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=54:96", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=30).stdout
    px = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    green = sum(1 for r, g, b in px if g > 150 and r < 100 and b < 100) / len(px)
    blue = sum(1 for r, g, b in px if b > 150 and r < 100 and g < 100) / len(px)
    return green, blue


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["blur", "track", "split"])
@pytest.mark.parametrize("cuts", [None, [(1.0, 1.5)]])
def test_render_with_crop_never_shows_the_trimmed_part(tmp_path, kind, cuts):
    src = _source(tmp_path)
    crop = [0.0, 0.0, 1.0, 0.7]  # the green strip goes
    lay = {"blur": vr.Layout("blur"), "track": vr.Layout("track", [(0.0, 0.5)]),
           "split": vr.Layout("split", split=[(0.3, 0.4, 0.5), (0.7, 0.4, 0.5)])}[kind]
    plain, trimmed = tmp_path / "plain.mp4", tmp_path / "trimmed.mp4"
    vr.render_vertical(str(src), 0.0, 3.0, str(plain), lay, None, cuts_rel=cuts)
    vr.render_vertical(str(src), 0.0, 3.0, str(trimmed), lay, None, cuts_rel=cuts, crop=crop)
    if kind == "blur":  # the whole picture is on the phone: the strip must show before, and be gone after
        assert _colors(plain)[0] > 0.05
    assert _colors(trimmed)[0] < 0.01
    size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(trimmed)],
                          capture_output=True, text=True, timeout=20).stdout.split()[0]
    assert size == "1080,1920"


@needs_ffmpeg
def test_stream_render_with_crop(tmp_path):
    import streamer
    src = _source(tmp_path)
    crop = [0.0, 0.0, 1.0, 0.7]
    _, _, cw, ch = vr.crop_px(crop, 320, 180)
    sp = streamer.plan(None, None, cw, ch, {})
    out = tmp_path / "s.mp4"
    vr.render_vertical(str(src), 0.0, 3.0, str(out), vr.Layout("stream", stream=sp), None, crop=crop)
    assert _colors(out)[0] < 0.01


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_python_and_js_trim_the_same_way():
    """vertical_render.crop_px / crop_box / crop_point and their twins in vertical_geometry.js."""
    import json
    from pathlib import Path
    js = Path(__file__).resolve().parent.parent / "frontend" / "js" / "vertical_geometry.js"
    cases = [([0.1, 0.0, 0.5, 0.82], 1920, 1080), ([0.999, 0.0, 0.15, 1.0], 101, 55), ([0.333, 0.271, 0.6, 0.55], 1280, 720)]
    box, pt = [0.05, 0.4, 0.3, 0.4], [0.3, 0.6]
    script = ("const vm=require('vm'),fs=require('fs');const sb={window:{},document:{createElement:()=>({getContext:()=>({})})},Math,Number,Object,String};"
              f"vm.createContext(sb);vm.runInContext(fs.readFileSync({json.dumps(str(js))},'utf8'),sb);const G=sb.window.VerticalGeometry;"
              f"const cases={json.dumps(cases)};console.log(JSON.stringify(cases.map(([c,w,h])=>[G.cropPx(c,w,h),G.cropBox({json.dumps(box)},c,w,h),G.cropPoint({json.dumps(pt)},c,w,h)])));")
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=True).stdout)
    for (c, w, h), (px, bx, p) in zip(cases, out):
        assert tuple(px) == vr.crop_px(c, w, h)
        assert bx == vr.crop_box(box, c, w, h)
        assert p == vr.crop_point(pt, c, w, h)


def test_stream_game_window_keeps_clear_of_a_side_webcam_after_trimming():
    """The video's look says «game_x 0.5» of the whole frame; on a trimmed frame that point moves, or the game window slides
    left over the webcam (a blurred strip of the webcam showed on the game)."""
    import streamer
    from backend import server
    cam = [0.0, 0.0, 0.256, 0.347]
    info = {"cam": cam, "face": [0.12, 0.17], "w": 1920, "h": 1080, "look": {}}
    for crop in ([0.0, 0.15, 0.9, 0.85], [0.0, 0.0, 0.9, 1.0], [0.05, 0.05, 0.9, 0.9]):
        lay = server._stream_layout(info, {"crop": crop})
        sp = lay.stream
        game = next(p for p in sp["parts"] if p["role"] == "game")
        assert sp["blur"] is not None and game["src"][0] >= sp["blur"][0] + sp["blur"][2] - 0.002, (crop, game["src"], sp["blur"])
    # the look moves into the trimmed frame and a drag writes it back in whole-frame fractions
    look = vr.crop_look({"game_x": 0.5, "game_y": 0.5, "share": 0.3}, [0.1, 0.2, 0.8, 0.8], 1000, 1000)
    assert look["game_x"] == 0.5 and abs(look["game_y"] - 0.375) < 1e-6 and look["share"] == 0.3


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_look_in_the_trimmed_frame_matches_in_js():
    import json
    from pathlib import Path
    js = Path(__file__).resolve().parent.parent / "frontend" / "js" / "vertical_geometry.js"
    cases = [([0.0, 0.15, 0.9, 0.85], 1920, 1080), ([0.1, 0.1, 0.5, 0.5], 1280, 720)]
    look = {"game_x": 0.37, "game_y": 0.81, "layout": "top"}
    script = ("const vm=require('vm'),fs=require('fs');const sb={window:{},document:{createElement:()=>({getContext:()=>({})})},Math,Number,Object,String};"
              f"vm.createContext(sb);vm.runInContext(fs.readFileSync({json.dumps(str(js))},'utf8'),sb);const G=sb.window.VerticalGeometry;"
              f"console.log(JSON.stringify({json.dumps(cases)}.map(([c,w,h])=>G.cropLook({json.dumps(look)},c,w,h))));")
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=True).stdout)
    for (c, w, h), got in zip(cases, out):
        assert got == vr.crop_look(look, c, w, h)


def test_free_windows_on_a_trimmed_frame():
    look = {"wins": {"game": {"c": [0.5, 0.5], "z": 1}, "extra": [{"b": [0.1, 0.1, 0.4, 0.4]}, {"b": [0.0, 0.8, 0.2, 0.2]}]}}
    out = vr.crop_look(look, [0.0, 0.0, 1.0, 0.75], 1920, 1080)["wins"]
    assert out["game"]["c"] == [0.5, 0.6667] and out["extra"][0]["b"] == [0.1, 0.1333, 0.4, 0.5333]
    assert out["extra"][1]["off"] is True and "off" not in look["wins"]["extra"][1]
