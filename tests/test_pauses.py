"""«Прибрати паузи»: finding pauses, the cut timeline, saving cuts, cut renders and subtitles."""
import shutil
import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient

import pauses
from backend import activity, db, server
from backend.server import app

client = TestClient(app)
R = pauses.LEVEL_RATE


def _levels(*parts):
    """parts: (seconds, dB) runs → level list."""
    out = []
    for sec, db_ in parts:
        out += [float(db_)] * int(round(sec * R))
    return out


def test_find_pauses_by_audio():
    # 10 s clip: speech 3 s, silence 1.5 s, speech 2 s, silence 0.4 s (short), speech 3.1 s
    lv = _levels((3, -20), (1.5, -60), (2, -18), (0.4, -60), (3.1, -22))
    cuts = pauses.find_pauses(100.0, 110.0, levels=lv, words=[])
    assert cuts == [(103.1, 104.4)]  # 1.5 s pause minus 0.1 s kept on each side
    assert pauses.find_pauses(100.0, 110.0, levels=lv, words=[], min_gap=0.3)[1][0] == pytest.approx(106.6, abs=0.01)


def test_quiet_speech_is_not_a_pause():
    lv = _levels((3, -20), (1.5, -60), (5.5, -20))
    words = [{"start": 103.6, "end": 103.9, "word": "тихо"}]
    assert pauses.find_pauses(100.0, 110.0, levels=lv, words=words) == []


def test_flat_audio_falls_back_to_words():
    words = [{"start": 0.5, "end": 1.0, "word": "а"}, {"start": 2.5, "end": 9.0, "word": "б"}]
    assert pauses.find_pauses(0.0, 10.0, levels=_levels((10, -30)), words=words) == [(1.1, 2.4)]


def test_find_pauses_by_words_without_audio():
    words = [{"start": 0.5, "end": 1.0, "word": "а"}, {"start": 2.5, "end": 3.0, "word": "б"}, {"start": 3.2, "end": 9.0, "word": "в"}]
    assert pauses.find_pauses(0.0, 10.0, levels=None, words=words) == [(1.1, 2.4)]


def test_cut_timeline_helpers():
    assert pauses.normalize_cuts([[5, 6], [5.5, 7], [1, 1.05], ["x"], [-3, 0.5]], 0.0, 10.0) == [(0.05, 0.5), (5.0, 7.0)]
    cuts = [(2.0, 3.0), (5.0, 5.5)]
    assert pauses.kept_segments(0.0, 8.0, cuts) == [(0.0, 2.0), (3.0, 5.0), (5.5, 8.0)]
    assert pauses.map_time(1.0, cuts) == 1.0 and pauses.map_time(2.5, cuts) is None and pauses.map_time(6.0, cuts) == 4.5
    assert pauses.map_time_clamped(2.5, cuts) == 2.0
    words = [{"start": 1.5, "end": 2.4, "word": "а"}, {"start": 2.2, "end": 2.6, "word": "в паузі"}, {"start": 4.0, "end": 4.5, "word": "б"}]
    assert [(w["word"], w["start"], w["end"]) for w in pauses.remap_words(words, cuts)] == [("а", 1.5, 2.0), ("б", 3.0, 3.5)]
    assert pauses.removed(cuts) == 1.5
    assert pauses.cuts_key([]) == "" and len(pauses.cuts_key(cuts)) == 8


def _project(tmp_path):
    pid = f"test_pauses_{uuid.uuid4().hex[:8]}"
    src = tmp_path / "source.mp4"
    src.write_bytes(b"dummy")
    db.create_project(pid, "Подкаст", str(src), 120.0)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 30.0, "title": "Перший", "score": 70}])
    return pid


def test_pauses_endpoint_saves_cuts_and_srt_follows(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    words = [{"start": 10.2 + i * 0.5, "end": 10.6 + i * 0.5, "word": f"с{i}"} for i in range(10)]  # 10.2 … 15.1
    words += [{"start": 18.0 + i * 0.5, "end": 18.4 + i * 0.5, "word": f"д{i}"} for i in range(20)]  # pause 15.1 → 18.0
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], words, "uk"))
    monkeypatch.setattr("subtitles_generator.load_transcript_cache", lambda p, **kw: ([], words, "uk"))
    monkeypatch.setattr(pauses, "audio_levels", lambda *a, **k: _levels((5.1, -20), (2.9, -60), (12, -20)))

    data = client.post(f"/api/projects/{pid}/clips/1/pauses", json={"min_gap": 0.6}).json()
    assert data["count"] == 1 and data["by"] == "audio"
    assert data["cuts"] == [[15.2, 17.9]] and data["removed_sec"] == 2.7
    assert db.get_candidate_clips(pid)[0]["cuts"] == [[15.2, 17.9]]

    # the SRT runs on the cut timeline: the first word after the pause comes right after the last one before it
    srt = client.get(f"/api/projects/{pid}/clips/1/export-srt").text.replace("\r\n", "\n")  # CRLF on Windows
    # «д1» ends at 18.9 s in the video = 8.9 s into the clip, minus the 2.7 s pause = 6.2 s
    assert "00:00:04,200 --> 00:00:06,200\nс8 с9 д0 д1" in srt
    assert srt.rstrip().endswith("00:00:14,300 --> 00:00:15,200\nд18 д19")

    # restoring one pause = saving the list without it; junk is cleaned
    res = client.patch(f"/api/projects/{pid}/clips/1", json={"cuts": [[1, 2], [25.0, 26.0]]})
    assert res.status_code == 200 and res.json()["clip"]["cuts"] == [[25.0, 26.0]]
    assert client.patch(f"/api/projects/{pid}/clips/1", json={"cuts": []}).json()["clip"]["cuts"] == []
    assert client.post(f"/api/projects/{pid}/clips/1/pauses", json={"min_gap": 9}).status_code == 422


def test_cuts_switch_off_keeps_them_saved(tmp_path):
    pid = _project(tmp_path)
    client.patch(f"/api/projects/{pid}/clips/1", json={"cuts": [[25.0, 26.0]]})
    clip = client.patch(f"/api/projects/{pid}/clips/1", json={"cuts_off": True}).json()["clip"]
    assert clip["cuts_off"] == 1 and clip["cuts"] == [[25.0, 26.0]]  # saved, but nothing is cut
    assert server._clip_cuts(clip) == []
    clip = client.patch(f"/api/projects/{pid}/clips/1", json={"cuts_off": False}).json()["clip"]
    assert server._clip_cuts(clip) == [(25.0, 26.0)]


def test_levels_endpoint(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    monkeypatch.setattr(pauses, "audio_levels", lambda src, lo, hi, **k: [-30.0] * int((hi - lo) * R))
    data = client.get(f"/api/projects/{pid}/clips/1/levels?pad=4").json()
    assert data["start"] == 6.0 and data["rate"] == R and len(data["db"]) == 28 * R


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_render_with_cuts_is_shorter(tmp_path):
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    out = tmp_path / "cut.mp4"
    with activity.running("cut", "Збираю 16:9") as task:
        pauses.render_with_cuts(str(src), 1.0, 5.0, [(2.0, 3.0)], str(out), task=task)
        assert task._file and task._seconds == pytest.approx(3.0)
    assert [f.name for f in tmp_path.iterdir() if "tmp_" in f.name] == []  # the progress file is gone too
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=20).stdout)
    assert 2.8 < dur < 3.3
    levels = pauses.audio_levels(str(src), 0.0, 2.0)
    assert len(levels) == 2 * R and max(levels) > -40


def test_smooth_joins_keep_the_timing():
    segs = [(0.0, 1.0), (2.0, 4.0), (4.1, 5.0)]
    fc = pauses.concat_filter(segs, True)
    assert "xfade" not in pauses.concat_filter([(0.0, 1.0), (1.02, 2.0)], True)  # gap too small
    # each join borrows at most half of its gap: 0.08 s of the 1 s gap, 0.04 s of the 0.1 s one
    assert fc.count("xfade=") == 2 and fc.count("acrossfade=") == 2 and "[cv]" in fc and "[ca]" in fc
    assert "trim=start=0.000:end=1.080" in fc and "trim=start=1.920:end=4.040" in fc and "duration=0.080" in fc
    # 0.08 s borrowed from each side of the 1 s gap: the second part still starts right after the first
    assert "offset=0.920" in fc
    assert "xfade" not in pauses.concat_filter(segs, True, smooth=0)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_smooth_join_renders_with_the_same_length(tmp_path):
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    segs = [(0.0, 1.0), (2.0, 4.0)]
    out = tmp_path / "smooth.mp4"
    proc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex", pauses.concat_filter(segs, True),
                           "-map", "[cv]", "-map", "[ca]", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-400:]
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=20).stdout)
    assert 2.9 < dur < 3.15


def test_tempo_keep_and_preview(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], [], "uk"))
    # 20 s clip: speech, a 2 s pause, speech, a 0.5 s pause, speech
    monkeypatch.setattr(pauses, "audio_levels", lambda *a, **k: _levels((5, -20), (2, -60), (5, -20), (0.5, -60), (7.5, -20)))

    tempos = client.get(f"/api/projects/{pid}/clips/1/pauses/preview").json()["tempos"]
    assert set(tempos) == {"calm", "normal", "dense"}
    assert tempos["calm"]["count"] == 1 and tempos["dense"]["count"] == 2
    assert tempos["calm"]["removed_sec"] < tempos["normal"]["removed_sec"] < tempos["dense"]["removed_sec"]
    assert db.get_candidate_clips(pid)[0].get("cuts") in (None, [])  # the preview saves nothing

    # keep = silence left in place of the pause
    tight = client.post(f"/api/projects/{pid}/clips/1/pauses", json={"min_gap": 1.0, "keep": 0.1}).json()
    airy = client.post(f"/api/projects/{pid}/clips/1/pauses", json={"min_gap": 1.0, "keep": 0.4}).json()
    assert tight["removed_sec"] == pytest.approx(airy["removed_sec"] + 0.3, abs=0.02)
    assert client.post(f"/api/projects/{pid}/clips/1/pauses", json={"min_gap": 1.0, "keep": 0.9}).status_code == 422


def test_word_stretched_over_a_cut_pause_is_kept():
    # speech recognition put the start of «свого» into the silence that was cut; the word itself is after it
    cuts = [(2.0, 3.0)]
    words = [{"start": 1.5, "end": 1.9, "word": "а"}, {"start": 2.1, "end": 2.6, "word": "у паузі"},
             {"start": 2.05, "end": 4.0, "word": "свого"}, {"start": 4.1, "end": 4.5, "word": "житла"}]
    out = [(w["word"], w["start"], w["end"]) for w in pauses.remap_words(words, cuts)]
    assert out == [("а", 1.5, 1.9), ("свого", 2.0, 3.0), ("житла", 3.1, 3.5)]


# ─── A steady picture: no frame shown twice ───────────────────────────────────

def _ms_source(path, rate="30", seconds=8):
    """A video with frame times in whole milliseconds, like the ones from YouTube."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d={seconds}", "-f", "lavfi", "-i", f"sine=d={seconds}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-bf", "2", "-c:a", "flac", "-f", "matroska", str(path)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def _repeats(path):
    """How many frames after the first three are the same as the one before (a judder: many of them)."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=160:-2,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, timeout=60).stdout
    import numpy as np
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, timeout=30).stdout.strip().split(",")
    h = int(round(160 * int(size[1]) / int(size[0]) / 2) * 2)
    f = np.frombuffer(out, np.uint8).reshape(-1, h * 160).astype(np.int16)
    diff = np.abs(np.diff(f, axis=0)).mean(axis=1)[3:]
    return int((diff < np.median(diff) * 0.2).sum()), len(diff)


@pytest.mark.parametrize("rate", ["30", "30000/1001"])
@pytest.mark.parametrize("cuts", [[], [(3.05, 3.8)]])
def test_clip_from_half_a_frame_has_no_repeated_frames(tmp_path, rate, cuts):
    import vertical_render as vr
    src = tmp_path / "s.mkv"
    _ms_source(src, rate)
    assert pauses.steady_filter(str(src), 1.15, 5)
    clean = pauses.render_with_cuts(str(src), 1.15, 6.15, cuts, str(tmp_path / "c.mp4"))
    tall = vr.render_vertical(str(src), 1.15, 6.15, str(tmp_path / "v.mp4"), vr.Layout("blur"), None,
                              cuts_rel=[(a - 1.15, b - 1.15) for a, b in cuts] or None)
    for f in (clean, tall):
        same, total = _repeats(f)
        assert total > 110 and same <= 2, (f, same, total)


def test_steady_filter_leaves_an_uneven_source_alone(tmp_path):
    src = tmp_path / "vfr.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=3", "-vf", "settb=1/1000,setpts='PTS+0.012*sin(N)/TB'",
                    "-fps_mode", "vfr", "-enc_time_base", "1/1000", "-c:v", "libx264", "-preset", "ultrafast", str(src)], capture_output=True, timeout=60)
    assert pauses.steady_filter(str(src), 0, 3) == "" and pauses.steady_filter(str(tmp_path / "none.mp4"), 0, 3) == ""
    assert pauses.on_grid("[0:v]null[v]", "") == "[0:v]null[v]"
