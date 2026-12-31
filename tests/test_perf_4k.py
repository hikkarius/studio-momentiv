"""Speed and memory on big sources (4K): one decode for faces + cuts, the decoder stops at the clip's end,
pause cuts don't queue whole frames per piece, hardware decoding falls back to the CPU."""
import re
import shutil
import subprocess

import numpy as np
import pytest

import hwdec
import pauses
import vertical_render as vr

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def test_pause_cuts_split_the_input_once():
    """[0:v] named once per piece made ffmpeg keep a copy of every decoded frame for each piece (gigabytes on 4K)."""
    for smooth in (pauses.SMOOTH, 0):
        fc = pauses.concat_filter([(0.0, 1.0), (2.0, 4.0), (4.5, 6.0)], True, smooth=smooth)
        assert fc.count("[0:v]") == 1 and fc.count("[0:a]") == 1
        assert "[0:v]split=3[pv0][pv1][pv2]" in fc and "[0:a]asplit=3[pa0][pa1][pa2]" in fc
    one = pauses.concat_filter([(0.0, 3.0)], False)
    assert "split" not in one and one.count("[0:v]") == 1


def test_hardware_decoding_falls_back_to_cpu(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if "-hwaccel" in cmd else 0, b"", b"")
    monkeypatch.setattr(hwdec.subprocess, "run", fake_run)
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    proc = hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x"], timeout=5)
    assert proc.returncode == 0 and calls == [["ffmpeg", "-hwaccel", "cuda", "-i", "x"], ["ffmpeg", "-i", "x"]]
    calls.clear()
    monkeypatch.setitem(hwdec.HWDEC, "on", False)
    hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x"], timeout=5)
    assert calls == [["ffmpeg", "-i", "x"]]


@needs_ffmpeg
def test_faces_and_cuts_in_one_decode_that_stops_at_the_clip_end(tmp_path, monkeypatch):
    src = tmp_path / "v.mp4"
    # 4 s of one picture, a hard cut to another, 20 s more: the clip asks for 2-6 s only
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:d=4",
                    "-f", "lavfi", "-i", "smptebars=size=320x180:rate=25:d=20",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(src)], check=True, timeout=60)
    runs = []
    real = subprocess.run

    def spy(cmd, **kw):
        if cmd and cmd[0] == "ffmpeg":
            runs.append(cmd)
        return real(cmd, **kw)
    monkeypatch.setattr(hwdec.subprocess, "run", spy)
    faces = vr.detect_faces(str(src), 2.0, 6.0)
    assert len(runs) == 1  # one ffmpeg: faces and cuts together
    cmd = runs[0]
    assert cmd.index("-t") < cmd.index("-i")  # an input option: the decoder stops at 6 s, not at the end of the video
    assert faces["cuts"] == [2.0] and len(faces["samples"]) == 16
    assert vr.detect_cuts(str(src), 2.0, 6.0) == [2.0]


@pytest.fixture(autouse=True)
def _fresh_gpu_memory(monkeypatch):
    monkeypatch.setattr(hwdec, "_gpu_good", set())
    monkeypatch.setattr(hwdec, "_gpu_bad", set())
    monkeypatch.setattr(hwdec, "_cuda_scale_good", set())
    monkeypatch.setattr(hwdec, "_cuda_scale_bad", set())
    monkeypatch.setattr(hwdec, "_bad_until", {})
    monkeypatch.setattr(hwdec.time, "sleep", lambda s: None)
    monkeypatch.setattr(hwdec, "HWDEC", {"on": False})


def test_av1_decoders(monkeypatch):
    """AV1: the GPU needs ffmpeg's own «av1» decoder; on the CPU libdav1d, not the slow libaom ffmpeg picks itself."""
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "av1")
    monkeypatch.setattr(hwdec, "available_decoders", lambda: {"libdav1d", "libaom-av1", "av1"})
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    hwdec._gpu_good.add("av1")  # this GPU passed the test decode
    assert hwdec.decode_tries("x.webm") == [["-hwaccel", "cuda", "-c:v", "av1"], ["-c:v", "libdav1d"], []]
    monkeypatch.setitem(hwdec.HWDEC, "on", False)
    assert hwdec.decode_tries("x.webm") == [["-c:v", "libdav1d"], []]
    monkeypatch.setattr(hwdec, "available_decoders", lambda: {"libaom-av1", "av1"})
    assert hwdec.decode_tries("x.webm") == [[]]
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "h264")
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    assert hwdec.decode_tries("x.mp4") == [["-hwaccel", "cuda"], []]


def test_gpu_without_av1_decoding_is_skipped_after_a_quick_test(monkeypatch):
    """GTX 1650 and older can't decode AV1: one short test decode, then straight to libdav1d (no 90 s failed run)."""
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "av1")
    monkeypatch.setattr(hwdec, "available_decoders", lambda: {"libdav1d", "av1"})
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if "-hwaccel" in cmd else 0, b"", b"")
    monkeypatch.setattr(hwdec.subprocess, "run", fake_run)
    assert hwdec.decode_tries("x.webm") == [["-c:v", "libdav1d"], []]
    assert len(calls) == 2 and "-xerror" in calls[0] and "-frames:v" in calls[0]  # tested twice (a busy GPU), then remembered
    hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x.webm"], timeout=5, source="x.webm")
    assert calls[2:] == [["ffmpeg", "-c:v", "libdav1d", "-i", "x.webm"]]  # tested once, remembered


def test_a_codec_the_gpu_failed_on_stays_on_the_cpu(monkeypatch):
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "h264")
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if "-hwaccel" in cmd else 0, b"", b"")
    monkeypatch.setattr(hwdec.subprocess, "run", fake_run)
    hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x"], timeout=5, source="x.mp4")
    assert len(calls) == 2 and "h264" in hwdec._gpu_bad
    calls.clear()
    hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x"], timeout=5, source="x.mp4")
    assert calls == [["ffmpeg", "-i", "x"]]


def test_a_gpu_that_failed_once_is_tried_again_later(monkeypatch):
    """One hiccup must not leave the processor decoding 4K until the studio restarts (renders were 2-4x slower)."""
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "h264")
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    clock = [1000.0]
    monkeypatch.setattr(hwdec.time, "monotonic", lambda: clock[0])
    hwdec.gpu_failed("x.mp4")
    assert hwdec.decode_tries("x.mp4") == [[]]
    clock[0] += hwdec.RECHECK_AFTER - 1
    assert hwdec.decode_tries("x.mp4") == [[]]
    clock[0] += 2
    assert hwdec.decode_tries("x.mp4") == [["-hwaccel", "cuda"], []]
    assert not hwdec._gpu_bad and not hwdec._bad_until


def test_av1_gpu_test_is_repeated_once_and_rechecked_after_a_failure(monkeypatch):
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "av1")
    monkeypatch.setattr(hwdec, "available_decoders", lambda: {"libdav1d", "av1"})
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    clock = [1000.0]
    monkeypatch.setattr(hwdec.time, "monotonic", lambda: clock[0])
    results = iter([1, 0])  # the first test decode fails (GPU busy), the second passes

    monkeypatch.setattr(hwdec.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, next(results), b"", b""))
    assert hwdec.decode_tries("x.webm")[0] == ["-hwaccel", "cuda", "-c:v", "av1"]  # not written off by one failure
    # a GPU that fails every test is skipped for a while, then tried again
    hwdec._gpu_good.clear()
    monkeypatch.setattr(hwdec.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b"", b"busy"))
    assert hwdec.decode_tries("x.webm") == [["-c:v", "libdav1d"], []]
    clock[0] += hwdec.RECHECK_AFTER + 1
    monkeypatch.setattr(hwdec.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, b"", b""))
    assert hwdec.decode_tries("x.webm")[0] == ["-hwaccel", "cuda", "-c:v", "av1"]


def test_a_run_that_fails_everywhere_keeps_the_gpu(monkeypatch):
    """A bad filter fails on the CPU too: that says nothing about the GPU."""
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "h264")
    monkeypatch.setitem(hwdec.HWDEC, "on", True)
    monkeypatch.setattr(hwdec.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b"", b""))
    hwdec.run_decoding(lambda hw: ["ffmpeg", *hw, "-i", "x"], timeout=5, source="x.mp4")
    assert not hwdec._gpu_bad


def test_closed_connection_noise_stays_out_of_the_console():
    import logging
    import logger as studio_logger
    f = studio_logger._ClosedConnectionNoise()

    def rec(name, exc, msg):
        return logging.LogRecord(name, logging.ERROR, __file__, 1, msg, None, (type(exc), exc, None))
    assert not f.filter(rec("asyncio", ConnectionResetError(10054, "x"),
                            "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"))
    assert f.filter(rec("asyncio", ValueError("x"), "Exception in callback something_else"))
    assert f.filter(rec("shorts_core", ConnectionResetError(), "_call_connection_lost"))


@needs_ffmpeg
def test_real_codec_probe(tmp_path):
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=25:d=1",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True, timeout=60)
    assert hwdec.video_codec(str(src)) == "h264"
    assert "h264" in hwdec.available_decoders()


@needs_ffmpeg
def test_light_preview_copy_of_a_big_source(tmp_path, monkeypatch):
    """Above 1080p the browser plays a 720p copy with the same timeline; the editor gets it once it exists."""
    import uuid
    from fastapi.testclient import TestClient
    from backend import db, preview_proxy, server

    big = tmp_path / "big.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=2560x1440:rate=25:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=300:d=2", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(big)], check=True, timeout=60)
    assert preview_proxy.needed(str(big))
    out = preview_proxy.make(str(big), tmp_path / "p" / "preview.mp4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration",
                            "-of", "csv=p=0", str(out)], capture_output=True, text=True, timeout=20).stdout.split()
    assert probe[0] == "h264,1280,720" and probe[1] == "aac" and abs(float(probe[2]) - 2.0) < 0.1

    pid = f"test_preview_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "4K", str(big), 2.0)
    asked = []
    monkeypatch.setattr(preview_proxy, "request", lambda src, d: asked.append(src))
    client = TestClient(server.app)
    proj = client.get(f"/api/projects/{pid}").json()["project"]
    assert proj["preview_path"] == str(big) and asked == [str(big)]  # not made yet: the original, and the copy is queued
    (server.OUTPUT_DIR / pid).mkdir(parents=True, exist_ok=True)
    (server.OUTPUT_DIR / pid / "preview.mp4").write_bytes(out.read_bytes())
    proj = client.get(f"/api/projects/{pid}").json()["project"]
    assert proj["preview_path"].endswith("preview.mp4") and proj["source_path"] == str(big)
    assert client.get("/api/media", params={"path": proj["preview_path"]}).status_code == 200


def test_small_sources_need_no_copy(monkeypatch):
    from backend import preview_proxy
    monkeypatch.setattr(preview_proxy, "_size", lambda s: (1920, 1080))
    assert not preview_proxy.needed("x.mp4")
    monkeypatch.setattr(preview_proxy, "_size", lambda s: (3840, 2160))
    assert preview_proxy.needed("x.mp4")


def test_hwdec_scale_filter_follows_where_the_frames_are():
    cpu = hwdec.scale(["-c:v", "libdav1d"], 640, 360, "bgr24")
    assert cpu == "scale=640:360,format=bgr24"
    gpu = hwdec.scale(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-c:v", "av1"], 640, 360, "gray")
    assert gpu == "scale_cuda=640:360:interp_algo=bicubic,hwdownload,format=nv12,format=gray"


def test_cuda_scale_try_comes_first_and_is_dropped_after_a_failure(monkeypatch):
    monkeypatch.setattr(hwdec, "HWDEC", {"on": True})
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "av1")
    monkeypatch.setattr(hwdec, "_cuda_scale_works", lambda s, c: c not in hwdec._cuda_scale_bad)
    monkeypatch.setattr(hwdec, "_gpu_decodes", lambda s, c: True)
    monkeypatch.setattr(hwdec, "_cuda_scale_bad", set())
    assert "-hwaccel_output_format" in hwdec.decode_tries("x.mp4", gpu_scale=True)[0]
    assert all("-hwaccel_output_format" not in t for t in hwdec.decode_tries("x.mp4"))
    hwdec.cuda_scale_failed("x.mp4")
    assert all("-hwaccel_output_format" not in t for t in hwdec.decode_tries("x.mp4", gpu_scale=True))


def test_frames_to_cpu_only_touches_graphs_with_frames_on_the_gpu():
    graph = "[0:v]split=2[a][b];[a]crop=100:100[v]"
    assert hwdec.frames_to_cpu(["-c:v", "libdav1d"], graph) == graph
    assert hwdec.frames_to_cpu(["-hwaccel", "cuda"], graph) == graph
    gpu = hwdec.frames_to_cpu(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"], graph)
    assert gpu == "[0:v]hwdownload,format=nv12[hwd];[hwd]split=2[a][b];[a]crop=100:100[v]"
    # boxblur would blur the interleaved colour plane of nv12 as one: it gets planar frames
    assert hwdec.frames_to_cpu(["-hwaccel_output_format", "cuda"], "[0:v]boxblur=5:1[v]").startswith(
        "[0:v]hwdownload,format=nv12,format=yuv420p[hwd];[hwd]boxblur")


def _render_commands(monkeypatch, tmp_path, **kw):
    """Runs render_vertical with the GPU decode way available and records the ffmpeg commands (every way fails)."""
    import vertical_render as vr
    monkeypatch.setattr(hwdec, "HWDEC", {"on": True})
    monkeypatch.setattr(hwdec, "video_codec", lambda s: "h264")
    monkeypatch.setattr(hwdec, "_cuda_scale_works", lambda s, c: True)
    monkeypatch.setattr(hwdec, "_gpu_decodes", lambda s, c: True)
    monkeypatch.setattr(vr, "probe_size", lambda s: (3840, 2160))
    monkeypatch.setattr(vr, "RENDER_TMP", tmp_path / "work")
    cmds = []
    def fake_run(cmd, **k):
        if cmd[0] == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, "30\n" if k.get("text") else b"30\n", "")
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, b"", b"")
    monkeypatch.setattr(hwdec.subprocess, "run", fake_run)
    src = tmp_path / "s.mp4"
    src.write_bytes(b"x")
    with pytest.raises(RuntimeError):
        vr.render_vertical(str(src), 0.0, 10.0, str(tmp_path / "o.mp4"), vr.Layout("blur"), None, **kw)
    return cmds


def test_render_copies_frames_off_the_gpu_in_one_go(monkeypatch, tmp_path):
    """A 4K source is decoded on the GPU and its frames copied to memory by hwdownload (not by ffmpeg's slower
    automatic copy); a failed run falls back to the old way and finally to the processor."""
    cmds = _render_commands(monkeypatch, tmp_path)
    graphs = [c[c.index("-filter_complex") + 1] for c in cmds]
    assert "-hwaccel_output_format" in cmds[0]
    # a «Весь кадр» picture is shown 1080 wide: the 4K frame is scaled down on the GPU before the copy (3840x2160 -> 1080x608)
    assert graphs[0].startswith("[0:v]scale_cuda=1080:608:interp_algo=lanczos:format=nv12,hwdownload,format=nv12")
    assert any(g.startswith("[0:v]scale=1080:608:flags=lanczos+accurate_rnd[hwd];") for g in graphs[1:])  # the way back scales on the CPU
    assert "[hwd]" in graphs[0]
    assert "[0:v]" not in graphs[0][len("[0:v]"):]  # the source is read once
    assert any("-hwaccel_output_format" not in c and graphs[i].startswith("[0:v]") for i, c in enumerate(cmds))  # the way back


def test_glued_render_keeps_the_old_decode_way(monkeypatch, tmp_path):
    cmds = _render_commands(monkeypatch, tmp_path, cuts_rel=[(3.0, 8.0)], seams_rel=[(3.0, 8.0)])
    assert cmds and all("-hwaccel_output_format" not in c for c in cmds)


def test_blur_entry_size_only_for_big_whole_frame_pictures():
    from vertical_render import Layout, blur_entry_size
    assert blur_entry_size(Layout("blur"), 3840, 2160) == (1080, 608)
    assert blur_entry_size(Layout("blur", fit=[0.0, 0.0, 1.98]), 3840, 2026) == (2138, 1128)  # hand zoom keeps its sharpness
    assert blur_entry_size(Layout("blur", fit=[0.0, 0.0, 4.0]), 3840, 2160) is None  # nothing to save
    assert blur_entry_size(Layout("blur"), 1920, 1080) is None  # small source
    assert blur_entry_size(Layout("track"), 3840, 2160) is None  # face windows need the real pixels
    # a source crop: the cropped part (1920 wide) must still reach 1080, so the whole frame goes to 2160 wide
    assert blur_entry_size(Layout("blur"), 3840, 2160, crop=[0.0, 0.0, 0.5, 0.5]) == (2160, 1216)


def _formats(args, graph):
    """Pixel formats ffmpeg really picks inside a filter graph (its verbose log)."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-v", "verbose", *args, "-filter_complex", graph, "-map", "[v]",
                          "-t", "0.3", "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    assert log.returncode == 0, log.stderr[-600:]
    return log.stderr


@needs_ffmpeg
def test_pause_joins_keep_the_video_in_420():
    """xfade refuses nv12 (what the GPU gives): so the joins do without it."""
    joined = pauses.concat_filter([(0.0, 0.5), (1.5, 2.0)], False, fps="30")
    out = _formats(["-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2"],
                   "[0:v]format=nv12[hwd];" + joined.replace("[0:v]", "[hwd]") + ";[cv]null[v]")
    assert "444p" not in out


@needs_ffmpeg
@pytest.mark.parametrize("fps", ["30", "24", "30000/1001", "50"])
@pytest.mark.parametrize("framed", [False, True])
def test_pause_joins_play_the_right_moment(fps, framed):
    """The brightness of the source tells its time, so every joined frame shows which moment it plays: within one frame
    of the plan, crossfades included (uneven cuts, and a gap too short for a crossfade)."""
    segs = [(0.0, 1.013), (1.777, 2.9), (2.93, 4.05), (4.9, 6.0)]
    per_sec, rate = 36, eval(fps)
    # framed: the way of «Авто», every stretch gets its own filter (here it changes nothing) and joins are mixed on their own
    how = {"frame": lambda k, at, tag: "null", "marks": [0.5, 1.02, 3.0]} if framed else {}
    graph = pauses.concat_filter(segs, False, fps=fps, **how) + ";[cv]scale=16:16,format=gray[v]"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s=64x36:r={fps}:d=6,format=yuv420p,geq=lum='16+T*{per_sec}':cb=128:cr=128",
                          "-filter_complex", graph, "-map", "[v]", "-t", str(sum(b - a for a, b in segs)), "-f", "rawvideo", "-"], capture_output=True, timeout=60)
    assert raw.returncode == 0, raw.stderr[-600:]
    seen = (np.frombuffer(raw.stdout, np.uint8).reshape(-1, 256).mean(axis=1)) * 219 / 255 / per_sec  # gray is full range
    assert abs(len(seen) / rate - sum(b - a for a, b in segs)) <= 1.01 / rate

    def planned(t):
        pos = 0.0
        for k, (a, b) in enumerate(segs):
            half = min(pauses.SMOOTH / 2, (segs[k + 1][0] - b) / 2 - 0.01) if k < len(segs) - 1 else 0
            end = pos + b - a
            if half >= 0.02 and abs(t - end) <= half:
                p = (t - end + half) / (2 * half)
                return (1 - p) * (a + t - pos) + p * (segs[k + 1][0] + t - end)
            if t < end:
                return a + t - pos
            pos = end
        return segs[-1][1]
    off = [abs(s - planned(i / rate)) for i, s in enumerate(seen)]
    # at a crossfade the mix moves by up to the gap / its length per frame: the plan is met within one frame there too
    slack = [max(abs(planned((i + d) / rate) - planned(i / rate)) for d in (-1, 1)) + 0.03 for i in range(len(seen))]
    assert all(o <= s for o, s in zip(off, slack)), [(i, round(o, 3), round(s, 3)) for i, (o, s) in enumerate(zip(off, slack)) if o > s]


@needs_ffmpeg
@pytest.mark.parametrize("fps", ["24", "25", "30", "50"])
@pytest.mark.parametrize("short", [0.03, 0.06, 0.1, 0.15])
def test_a_tiny_piece_between_two_pauses_does_not_delay_the_picture(fps, short):
    """Crossfades on both sides of a piece shorter than one of them overlapped: its frames were shown twice, and with every
    such piece the picture fell 40-80 ms further behind the sound."""
    segs, t = [(0.0, 1.0)], 1.0
    for _ in range(3):
        segs.append((t + 0.5, t + 0.5 + short))
        t = segs[-1][1]
    segs.append((t + 0.5, t + 2.0))
    rate, total, graphs = eval(fps), sum(b - a for a, b in segs), []
    for how in ({}, {"frame": lambda k, at, tag: "null", "marks": []}):
        graph = "[0:v]null[src];" + pauses.concat_filter(segs, False, vin="src", fps=fps, **how) + f";[cv]trim=end={total:.4f},format=yuv420p[v]"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s=16x16:r={fps}:d=6,format=yuv420p,geq=lum='mod(N*7,256)':cb=128:cr=128",
                              "-filter_complex", graph, "-map", "[v]", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
        assert raw.returncode == 0, raw.stderr[-600:]
        graphs.append(np.frombuffer(raw.stdout, np.uint8).reshape(-1, 384)[:, 0])
    plain, framed = graphs
    assert abs(len(framed) - total * rate) <= 1
    after = int((1.0 + 3 * short + 0.2) * rate)
    n = min(len(plain), len(framed))
    assert (plain[after:n] == framed[after:n]).all() and (plain[:int(0.8 * rate)] == framed[:int(0.8 * rate)]).all()


@needs_ffmpeg
@pytest.mark.parametrize("late", [0.0, 0.3, 0.7])
def test_framed_joins_keep_time_when_the_clip_starts_between_two_frames(late):
    """The first frame then comes a part of a frame after 0. «Авто» once moved it to 0 and the whole picture ran a frame
    ahead of the sound; it must show the same frames as the plain way."""
    segs, seen = [(0.0, 1.0), (1.7, 3.0)], []
    for how in ({}, {"frame": lambda k, at, tag: "null", "marks": [0.5]}):
        graph = f"[0:v]settb=AVTB,setpts=PTS+{late}/25/TB[src];" + pauses.concat_filter(segs, False, vin="src", fps="25", **how) + ";[cv]fps=25,format=yuv420p[v]"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "nullsrc=s=16x16:r=25:d=4,format=yuv420p,geq=lum='16+2*N':cb=128:cr=128",
                              "-filter_complex", graph, "-map", "[v]", "-fps_mode", "passthrough", "-copyts", "-f", "framehash", "-"], capture_output=True, text=True, timeout=60)
        assert raw.returncode == 0, raw.stderr[-600:]
        seen.append([ln.split(",")[2].strip() + ln.split(",")[-1] for ln in raw.stdout.splitlines() if not ln.startswith("#")])
    assert len(seen[1]) > 50 and seen[1][:20] == seen[0][:20] and seen[1][30:50] == seen[0][30:50]


@needs_ffmpeg
@pytest.mark.parametrize("fps", ["30", "24", "30000/1001", "60"])
def test_framed_joins_switch_on_the_very_frame(fps):
    """«Авто» with pauses cut out: no frame may show the framing of its neighbour, and every frame of a crossfade is mixed
    (its last one once came out as the bare old piece)."""
    segs, mark, rate = [(0.0, 1.0), (2.0, 4.0)], 1.7, eval(fps)
    shade = {(0, False): 60, (1, False): 160, (1, True): 220}  # each framing paints the picture its own colour
    graph = pauses.concat_filter(segs, False, fps=fps, marks=[mark],
                                 frame=lambda k, at, tag: f"lutyuv=y={shade[(k, at >= mark)]}") + ";[cv]format=yuv420p[v]"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s=16x16:r={fps}:d=5", "-filter_complex", graph,
                          "-map", "[v]", "-t", "3", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
    assert raw.returncode == 0, raw.stderr[-600:]
    seen = np.frombuffer(raw.stdout, np.uint8).reshape(-1, 384)[:, :256].mean(axis=1)
    assert abs(len(seen) - 3 * rate) <= 1
    half = pauses.SMOOTH / 2
    for i, y in enumerate(seen):
        t = i / rate
        if abs(t - 1.0) <= half - 1 / rate:
            assert 65 < y < 155, (i, t, y)
        elif abs(t - 1.0) > half + 1 / rate:
            assert abs(y - (60 if t < 1 else 160 if t < mark else 220)) <= 1, (i, t, y)
    fade = [y for i, y in enumerate(seen) if abs(i / rate - 1.0) <= half + 1 / rate]
    assert fade == sorted(fade)  # the old piece only ever fades out


@needs_ffmpeg
@pytest.mark.parametrize("fade", [0.0, 0.1])
def test_title_emoji_does_not_turn_the_video_into_rgb(tmp_path, fade):
    from PIL import Image
    Image.new("RGBA", (vr.OUT_W, vr.OUT_H), (0, 0, 0, 0)).save(tmp_path / "e.png")
    graph = vr.video_filter(vr.Layout(kind="blur"), 640, 360, None, ".", emoji={"t0": 0.0, "t1": 0.3, "fade": fade})
    out = _formats(["-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1,format=yuv420p", "-framerate", "30", "-i", str(tmp_path / "e.png")], graph)
    assert "main w:1080 h:1920 fmt:yuv420p overlay w:1080 h:1920 fmt:yuva420p" in out
    assert "main w:1080 h:1920 fmt:rgba" not in out


@needs_ffmpeg
def test_a_render_does_not_read_the_video_past_the_clip(tmp_path, monkeypatch):
    """A clip with pauses from the start of a long video: ffmpeg used to go on to the end of the file (+50 s for a 20-min 4K one)."""
    src = tmp_path / "long.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=120", "-f", "lavfi", "-i", "sine=r=48000:d=120",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    real, read = subprocess.run, []

    def spy(cmd, **kw):
        if "-filter_complex" not in cmd:
            return real(cmd, **kw)
        text = {**kw, "text": True, "encoding": "utf-8", "errors": "replace"}
        proc = real([c if c != "error" else "verbose" for c in cmd], **text)
        read.extend((int(p), int(d)) for p, d in re.findall(
            r"Input stream #0:0 \(video\): (\d+) packets read \(\d+ bytes\); (\d+) frames decoded", proc.stderr))
        return proc
    monkeypatch.setattr(subprocess, "run", spy)
    cuts = [(2.0, 2.6), (4.0, 4.5)]
    vr.render_vertical(str(src), 1.0, 7.0, str(tmp_path / "v.mp4"), vr.Layout(kind="blur"), None, cuts_rel=cuts)
    pauses.render_with_cuts(str(src), 1.0, 7.0, [(a + 1, b + 1) for a, b in cuts], str(tmp_path / "c.mp4"))
    # Decoding is what costs time: 1 s before the clip, the clip and READ_MARGIN are 8 s of the 120.
    # Newer ffmpeg also reads some 200-250 packets ahead without decoding them, the same number for a video of any length.
    assert len(read) == 2 and all(d < 24 * 10 and p < 24 * 30 for p, d in read), read
    for name in ("v.mp4", "c.mp4"):
        v, a = (float(real(["ffprobe", "-v", "error", "-select_streams", s, "-show_entries", "stream=duration", "-of", "csv=p=0",
                            str(tmp_path / name)], capture_output=True, text=True, timeout=20).stdout) for s in ("v", "a"))
        assert abs(v - 4.9) < 0.045 and abs(v - a) < 0.045, (name, v, a)
