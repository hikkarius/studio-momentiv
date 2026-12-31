"""
Preview = render for «Стрім: вебка + гра».

The phone preview draws the stream layout with streamPlan() from frontend/js/vertical_geometry.js; the render
uses streamer.plan() in Python. They are twins written twice, and every difference shows up as «у прев'ю одне,
у кліпі інше». This test runs the real JS file in Node on hundreds of inputs (all layouts, odd webcam boxes,
zooms, windows moved off the phone, out-of-range values) and checks that both give the same plan.

Fonts are not loaded in Node, so both sides get the same fake text width for the nickname
(the nickname's real size is checked by the render tests).
"""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

import streamer

ROOT = Path(__file__).resolve().parent.parent
RUNNER = Path(__file__).with_name("js_geometry_runner.js")
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed (needed to run the preview's JS)")


def _fake_nick_size(text, style):
    """Same fake measurement as js_geometry_runner.js: 20 px per letter."""
    font, size, upper, px, py, icon = streamer.NICK_STYLES.get(style) or streamer.NICK_STYLES["twitch"]
    shown = text.upper() if upper else text
    return streamer._jsround(20 * len(shown) + 2 * px + icon), streamer._jsround(size * 1.25) + 2 * py


@pytest.mark.parametrize("style", list(streamer.NICK_STYLES))
def test_nick_height_rounds_like_the_preview(style):
    """Math.round in the preview sends halves up (42 px × 1.25 = 52.5 → 53); the render once said 52."""
    _font, size, _up, _px, py, _icon = streamer.NICK_STYLES[style]
    assert streamer.nick_size("Nick", style)[1] == int(size * 1.25 + 0.5) + 2 * py


def _cases(n=400, seed=7):
    rnd = random.Random(seed)
    sizes = [(1920, 1080), (2560, 1440), (3840, 2160), (1280, 720), (1440, 1080), (1080, 1920)]
    cases = []
    for i in range(n):
        W, H = sizes[i % len(sizes)]
        cam = None
        if i % 9:  # one in nine has no webcam found: the plan falls back to «гра»
            w, h = rnd.uniform(0.12, 0.45), rnd.uniform(0.12, 0.45)
            x = rnd.choice([0.0, 1 - w, rnd.uniform(0, 1 - w)])
            y = rnd.choice([0.0, 1 - h, rnd.uniform(0, 1 - h)])
            cam = [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]
        face = None
        if cam and rnd.random() < 0.6:
            face = [round(cam[0] + cam[2] * rnd.uniform(-0.2, 1.2), 4), round(cam[1] + cam[3] * rnd.uniform(-0.2, 1.2), 4)]
        look = {"layout": ["top", "full", "pip"][i % 3]}
        r = rnd.random
        if r() < 0.7:
            look["share"] = round(rnd.uniform(0.1, 0.7), 4)
        if r() < 0.5:
            look["cam_zoom"] = round(rnd.uniform(0.8, 3.2), 4)
        if r() < 0.5:
            look["game_zoom"] = round(rnd.uniform(1, 3), 4)
        if r() < 0.3:
            look["cam_fx"], look["cam_fy"] = round(r(), 4), round(r(), 4)
        if r() < 0.5:
            look["game_x"], look["game_y"] = round(r(), 4), round(r(), 4)
        if r() < 0.6:
            look["pip_x"], look["pip_y"], look["pip_w"] = round(r(), 4), round(r(), 4), round(rnd.uniform(0.2, 1.1), 4)
        if r() < 0.4:
            look["game_w"] = round(rnd.uniform(0.15, 4.2), 4)
            look["game_cx"], look["game_cy"] = round(rnd.uniform(-1.2, 2.2), 4), round(rnd.uniform(-1.2, 2.2), 4)
        if r() < 0.4:
            look["full_win"] = {"cam_w": round(rnd.uniform(0.2, 1.1), 4), "cam_x": round(r(), 4), "cam_y": round(r(), 4),
                                "game_w": round(rnd.uniform(0.2, 4), 4), "game_cy": round(rnd.uniform(-1, 2), 4)}
        if r() < 0.4:  # the free game frame (sometimes invalid on purpose)
            look["game_box"] = rnd.choice([[round(r(), 4), round(r(), 4), round(rnd.uniform(0.01, 1.1), 4), round(rnd.uniform(0.01, 1.1), 4)],
                                           [0.5, 0.1, 0.4, 0.8], [0, 0, 1, 1], [0.1, 0.1], "x"])
        look["round"] = r() < 0.5
        look["divider"] = r() < 0.5
        look["frame"] = rnd.choice(["none", "white", "cam", "gold", "nonsense"])
        if r() < 0.5:
            look["nick"] = rnd.choice(["streamer", "Артур", "a"])
            look["nick_style"] = rnd.choice(list(streamer.NICK_STYLES) + ["unknown"])
            if r() < 0.4:
                look["nick_x"], look["nick_y"] = round(r(), 4), round(r(), 4)
        if r() < 0.4:
            look["free"], look["wins"] = r() < 0.9, _wins(rnd)
        if r() < 0.1:
            look["nick_off"] = True
        cases.append([cam, face, W, H, look])
    return cases


def _wins(rnd):
    """«Моя»: windows anywhere, full-width ones that meet at a seam, hidden ones, added ones, some invalid."""
    r = rnd.random

    def win(extra=False):
        w = {"d": rnd.choice([[round(rnd.uniform(-0.2, 1), 4), round(rnd.uniform(-0.2, 1), 4), round(rnd.uniform(0.05, 1.2), 4), round(rnd.uniform(0.02, 1.1), 4)], [0, 0, 1, 1]]),
             "c": [round(r(), 3), round(r(), 3)], "z": round(rnd.uniform(0.5, 5), 3), "r": r() < 0.4, "f": rnd.choice(["none", "white", "cam", "gold", "odd"])}
        if r() < 0.15:
            w["off"] = True
        if extra:
            w["b"] = rnd.choice([[round(r(), 3), round(r(), 3), round(r(), 3), round(r(), 3)], [0.1, 0.1], None, [0.2, 0.2, 0.3, 0.3]])
        return w
    out = {k: win() for k in ("cam", "game") if r() < 0.85}
    if r() < 0.3:  # one on the other
        h = round(rnd.uniform(0.1, 0.9), 5)
        a, b = {**win(), "d": [0, 0, 1, h]}, {**win(), "d": [0, h, 1, round(1 - h, 5)]}
        out["cam"], out["game"] = rnd.choice([(a, b), (b, a)])
    if r() < 0.5:
        out["extra"] = [win(True) for _ in range(rnd.randint(1, 4))]
    return rnd.choice([out] * 12 + ["x", {}])


def _run_js(cases):
    r = subprocess.run([NODE, str(RUNNER)], input=json.dumps(cases), capture_output=True, text=True,
                       encoding="utf-8", timeout=60, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _close(a, b, tol):
    if a is None or b is None:
        return a is None and b is None
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def _diffs(py, js):
    """Human-readable differences between the render's plan and the preview's plan."""
    out = []
    for k in ("layout", "bg", "pos", "hook_pos", "divider_color"):
        if py[k] != js[k]:
            out.append(f"{k}: render {py[k]!r} ≠ preview {js[k]!r}")
    if not _close(py["divider"], js["divider"], 0):
        out.append(f"divider: render {py['divider']} ≠ preview {js['divider']}")
    if not _close(py["blur"], js["blur"], 2e-5):
        out.append(f"blur: render {py['blur']} ≠ preview {js['blur']}")
    if len(py["parts"]) != len(js["parts"]):
        return out + [f"parts: render {len(py['parts'])} ≠ preview {len(js['parts'])}"]
    for a, b in zip(py["parts"], js["parts"]):
        role = a["role"]
        for k in ("role", "border", "radius", "color"):
            if a[k] != b[k]:
                out.append(f"{role}.{k}: render {a[k]!r} ≠ preview {b[k]!r}")
        if not _close(a["dst"], b["dst"], 0):
            out.append(f"{role}.dst (px on the phone): render {a['dst']} ≠ preview {b['dst']}")
        if not _close(a["src"], b["src"], 2e-5):
            out.append(f"{role}.src (piece of the video): render {a['src']} ≠ preview {b['src']}")
        if not _close(a.get("win"), b.get("win"), 0.11):
            out.append(f"{role}.win: render {a.get('win')} ≠ preview {b.get('win')}")
    na, nb = py["nick"], js["nick"]
    if (na is None) != (nb is None) or (na and any(na[k] != nb[k] for k in ("text", "style", "w", "h", "x", "y"))):
        out.append(f"nick: render {na} ≠ preview {nb}")
    return out


@needs_node
def test_stream_preview_plan_equals_render_plan(monkeypatch):
    monkeypatch.setattr(streamer, "nick_size", _fake_nick_size)
    cases = _cases()
    js_plans = _run_js(cases)
    failures = []
    for case, js in zip(cases, js_plans):
        cam, face, W, H, look = case
        d = _diffs(streamer.plan(cam, face, W, H, look), js)
        if d:
            failures.append(f"cam={cam} face={face} {W}x{H} look={look}\n    " + "\n    ".join(d))
    assert not failures, f"{len(failures)} of {len(cases)} cases differ; first ones:\n" + "\n".join(failures[:5])


@needs_node
def test_clean_look_is_the_same_in_preview_and_render():
    """The look the preview draws with is the look the server stores and renders with."""
    cases = _cases(150, seed=11)
    js_plans = _run_js(cases)
    keys = [*streamer.LOOK_DEFAULT, *streamer.LOOK_EXTRA]
    failures = []
    for case, js in zip(cases, js_plans):
        py_look = streamer.clean_look(case[4])
        for k in keys:
            a, b = py_look.get(k), js["look"].get(k)
            same = (abs(a - b) <= 1e-9) if isinstance(a, float) and isinstance(b, (int, float)) else a == b
            if not same:
                failures.append(f"{k}: render {a!r} ≠ preview {b!r} (look={case[4]})")
    assert not failures, f"{len(failures)} differences; first ones:\n" + "\n".join(failures[:8])


# ─── «Колір»: the phone's SVG filter against the renderer's own ffmpeg filters ───
PATCHES = [(200, 170, 40), (40, 90, 200), (190, 40, 50), (60, 140, 70), (220, 180, 150), (128, 128, 128), (40, 40, 45), (225, 225, 220), (120, 60, 130)]


def _phone_color(rgb, spec):
    """What an SVG filter with these numbers does to one pixel (feComponentTransfer table by luma, then feColorMatrix)."""
    c = [v / 255 for v in rgb]
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def table(text):
        t = [float(v) for v in text.split()]
        i = min(int(y * (len(t) - 1)), len(t) - 2)
        return t[i] + (y * (len(t) - 1) - i) * (t[i + 1] - t[i]) - 0.5
    c = [min(1, max(0, v)) for v in (c[0] + table(spec["r"]), c[1], c[2] + table(spec["b"]))]
    m = [float(v) for v in spec["m"].split()]
    return [255 * min(1, max(0, sum(m[5 * r + j] * c[j] for j in range(3)) + m[5 * r + 4])) for r in range(3)]


@needs_node
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
@pytest.mark.parametrize("preset", ["warm", "cold", "cinema", "vivid"])
def test_color_look_on_the_phone_is_the_one_in_the_clip(preset, tmp_path):
    """The preview once used CSS sepia and hue-rotate: a yellow shirt went orange on the phone and stayed yellow in the clip."""
    Image = pytest.importorskip("PIL.Image")
    import vertical_render as vr
    r = subprocess.run([NODE, str(Path(__file__).with_name("js_color_runner.js"))], input=json.dumps([[preset, 1.0]]),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    spec = json.loads(r.stdout)[0]
    src, out = tmp_path / "in.png", tmp_path / "out.png"
    img = Image.new("RGB", (64 * len(PATCHES), 64))
    for i, p in enumerate(PATCHES):
        img.paste(p, (64 * i, 0, 64 * i + 64, 64))
    img.save(src)
    bal, eq = vr._COLOR_LOOKS[preset]
    graph = "[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[a];"
    graph += (vr._balance_graph(bal(1.0), "a", "b") + ";[b]") if bal(1.0) else "[a]"
    graph += eq(1.0) + ",scale=in_color_matrix=bt709:in_range=tv,format=rgb24[o]"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-filter_complex", graph, "-map", "[o]", "-frames:v", "1", str(out)],
                   check=True, timeout=60)
    clip = Image.open(out).convert("RGB")
    for i, p in enumerate(PATCHES):
        # the clip's 8-bit YUV alone moves strong colours by up to 5; CSS sepia was off by 40
        a, b = _phone_color(p, spec), clip.getpixel((64 * i + 32, 32))
        assert max(abs(x - y) for x, y in zip(a, b)) <= 10, f"{preset} on {p}: phone {[round(v) for v in a]} vs clip {b}"
