"""Hand work on the framing: moved halves of the split screen and the «Весь кадр» background."""
import shutil
import subprocess

import pytest

import vertical_render as vr

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def test_halves_are_cleaned_and_stored_only_when_used():
    assert "halves" not in vr.normalize_opts({})
    assert "halves" not in vr.normalize_opts({"halves": {"top": [0, 0, 1]}})
    o = vr.normalize_opts({"halves": {"top": [0.9, -0.2, 9], "bot": ["x"], "evil": [1, 1, 1]}})
    assert o["halves"] == {"top": [0.5, -0.2, 3.0]}


def test_bg_is_cleaned():
    assert "bg" not in vr.normalize_opts({})
    assert vr.normalize_opts({"bg": {"mode": "blur"}})["bg"] == {"mode": "blur", "dim": 0}  # picked, so not the black of new clips
    assert vr.normalize_opts({"bg": {"mode": "none", "dim": 50}})["bg"] == {"mode": "none", "dim": 0}
    assert vr.normalize_opts({"bg": {"mode": "blur", "dim": 25}})["bg"] == {"mode": "blur", "dim": 25}
    assert vr.normalize_opts({"bg": {"mode": "gradient", "c1": "#ff0000", "c2": "zz", "dim": 40}})["bg"] == \
        {"mode": "gradient", "dim": 0, "c1": "FF0000", "c2": "000000"}
    assert "bg" not in vr.normalize_opts({"bg": {"mode": "image", "image": "../../etc/passwd"}})
    assert vr.normalize_opts({"bg": {"mode": "image", "image": "0123456789.png"}})["bg"]["image"] == "0123456789.png"


def test_finish_layout_moves_both_halves_and_keeps_the_rest():
    base = [(0.3, 0.4, 0.6), (0.7, 0.4, 0.6)]
    lay = vr.Layout("split", split=list(base))
    vr.finish_layout(lay, {"frame": "auto", "halves": {"top": [0.1, 0.05, 2.0]}})
    assert lay.split[0] == pytest.approx((0.4, 0.45, 0.3))
    assert lay.split[1] == base[1]
    mix = vr.Layout("mix", parts=[{"t0": 0, "t1": 1, "kind": "split", "split": list(base)},
                                  {"t0": 1, "t1": 2, "kind": "one", "split": []}])
    vr.finish_layout(mix, {"frame": "auto", "halves": {"bot": [-0.1, 0, 1.5]}})
    assert mix.parts[0]["split"][1] == pytest.approx((0.6, 0.4, 0.4))
    assert mix.parts[1]["split"] == []


def test_bg_applies_only_to_the_whole_frame_mode(tmp_path):
    opts = {"frame": "blur", "bg": {"mode": "color", "c1": "112233", "dim": 0}}
    lay = vr.finish_layout(vr.Layout("blur"), opts)
    assert lay.bg["mode"] == "color" and "bg" in lay.to_dict() and "path" not in lay.to_dict()["bg"]
    assert vr.finish_layout(vr.Layout("blur"), {**opts, "frame": "auto"}).bg == {}
    assert vr.finish_layout(vr.Layout("blur"), {"frame": "blur", "bg": {"mode": "none", "dim": 0}}).bg == {"mode": "color", "c1": "000000", "dim": 0}
    assert vr.finish_layout(vr.Layout("blur"), {"frame": "blur"}).bg == {}  # clips made before the switch keep their blur
    # a picture that is gone falls back to the blur
    gone = {"frame": "blur", "bg": {"mode": "image", "image": "0123456789.png", "dim": 0}}
    assert vr.finish_layout(vr.Layout("blur"), gone, tmp_path).bg == {}


@needs_ffmpeg
@pytest.mark.parametrize("bg", [{"mode": "color", "c1": "FF0000", "dim": 0},
                                {"mode": "gradient", "c1": "5B2A86", "c2": "1C3B7A", "dim": 50},
                                {"mode": "blur", "dim": 75},
                                {"mode": "image", "image": "0123456789.png", "dim": 25}])
@pytest.mark.parametrize("cuts", [None, [(0.5, 0.9)]])
def test_whole_frame_background_really_renders(tmp_path, bg, cuts):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", str(src)], check=True, timeout=60)
    bgdir = tmp_path / "bg"
    bgdir.mkdir()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=300x500", "-frames:v", "1",
                    str(bgdir / "0123456789.png")], check=True, timeout=60)
    lay = vr.finish_layout(vr.Layout("blur"), {"frame": "blur", "bg": bg}, bgdir)
    out = tmp_path / "o" / "v.mp4"
    vr.render_vertical(str(src), 0, 2, str(out), lay, None, cuts_rel=cuts)
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,nb_read_frames",
                           "-count_frames", "-of", "csv=p=0", str(out)], capture_output=True, text=True, timeout=60).stdout.strip()
    w, h, n = info.split(",")
    assert (w, h) == ("1080", "1920") and int(n) >= 40 if cuts is None else int(n) >= 20
    if bg["mode"] == "color":  # the top strip really is the chosen colour
        px = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "crop=4:4:500:20", "-frames:v", "1", "-f", "rawvideo",
                             "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
        assert px[0] > 200 and px[1] < 60 and px[2] < 60
    if bg["mode"] == "gradient":  # the whole gradient fills the screen: c1 at the top, c2 at the bottom (dimmed by half)
        for y, want in ((4, (45, 21, 67)), (1912, (14, 29, 61))):
            px = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", f"crop=4:4:500:{y}", "-frames:v", "1", "-f", "rawvideo",
                                 "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
            assert all(abs(px[k] - want[k]) < 10 for k in range(3)), (y, tuple(px[:3]), want)


def test_a_plain_background_does_not_stretch_the_clip_under_it():
    """The copy of the clip under a colour is painted black: at full size it doubled the render time for nothing."""
    chain = vr._blur_chain("v", {"mode": "color", "c1": "000000", "dim": 0})
    under = chain.split("[vbga]")[-1].split("[vbgz]")[0]
    assert under.index("scale=16:16") < under.index("drawbox") < under.index("scale=1080:1920")


def test_fit_is_stored_only_when_moved_and_clamped():
    assert "fit" not in vr.normalize_opts({"fit": [0, 0, 1]})
    assert "fit" not in vr.normalize_opts({"fit": "x"})
    assert vr.normalize_opts({"fit": [0.1, -0.2, 2]})["fit"] == [0.1, -0.2, 2.0]
    assert vr.normalize_opts({"fit": [9, -9, 99]})["fit"] == [1.0, -1.0, 4.0]
    assert vr.normalize_opts({"fit": [0, 0, 0.1]})["fit"] == [0.0, 0.0, 0.5]
    assert vr.normalize_opts({"fit": [float("nan"), 0, 1]}).get("fit") is None


def test_fit_applies_only_to_the_whole_frame_mode_and_reaches_the_filter():
    opts = {"frame": "blur", "fit": [0.1, 0.0, 2.0]}
    lay = vr.finish_layout(vr.Layout("blur"), opts)
    assert lay.fit == [0.1, 0.0, 2.0] and lay.to_dict()["fit"] == [0.1, 0.0, 2.0]
    assert vr.finish_layout(vr.Layout("blur"), {**opts, "frame": "auto"}).fit == []
    chain = vr._blur_chain("v", lay.bg, lay.fit)
    assert "scale=2160:-2" in chain and "overlay=(W-w)/2+(108.0)" in chain
    assert "scale=1080:-2" in vr._blur_chain("v")
