"""«Музика»: settings cleaning, the audio graph, a real mix with ffmpeg, the upload/list/delete routes."""
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import music
import vertical_render as vr
from backend import server


def _ffmpeg(*args, timeout=60):
    return subprocess.run(["ffmpeg", "-y", "-v", "error", *args], capture_output=True, text=True, timeout=timeout)


def _mean_db(path, start, dur):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(dur), "-i", str(path), "-vn", "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", p.stderr)
    return float(m.group(1)) if m and m.group(1) != "-inf" else -99.0


@pytest.fixture
def client():
    return TestClient(server.app)


def test_normalize_cleans_and_defaults():
    assert music.normalize(None) is None
    assert music.normalize("x") is None
    m = music.normalize({"on": True, "track": "lib:warm-wave", "vol": 500, "speed": 10, "start": -5})
    assert m == {"on": True, "track": "lib:warm-wave", "vol": 100, "speed": 50, "start": 0.0, "duck": True}
    # no track = nothing to play, however it is switched
    assert music.normalize({"on": True})["on"] is False
    # path tricks are dropped
    assert music.normalize({"on": True, "track": "up:../../secret.mp3"})["track"] is None
    assert music.normalize({"on": True, "track": "up:..\\evil.mp3"})["track"] is None
    assert not music.active(music.normalize({"track": "lib:a", "on": False}))


def test_untouched_clip_has_no_music_key_and_keeps_cache_key():
    assert "music" not in vr.normalize_opts({})
    a = vr.cache_key(0, 10, vr.normalize_opts({}), True)
    b = vr.cache_key(0, 10, vr.normalize_opts({"music": {"on": True, "track": "lib:warm-wave"}}), True)
    assert a != b


def test_template_carries_music_only_when_set():
    assert "music" not in vr.template_of({})
    t = vr.template_of({"music": {"on": True, "track": "lib:warm-wave", "vol": 30}})
    assert t["music"]["vol"] == 30
    merged = vr.apply_template({"style": "hl"}, t)
    assert merged["music"]["track"] == "lib:warm-wave"
    keep = vr.apply_template({"music": {"on": True, "track": "lib:tension"}}, vr.template_of({}))
    assert keep["music"]["track"] == "lib:tension"  # a template without music leaves the clip's own


def test_library_files_exist_and_resolve():
    lib = music.library()
    assert len(lib) >= 4
    for t in lib:
        assert t["license"] == "CC0" and t["mood"] in ("Бадьорі", "Спокійні", "Зворушливі", "Напружені")
        p = music.resolve(t["id"])
        assert p and p.is_file()
    assert music.resolve("lib:../../config") is None
    assert music.resolve("lib:nope") is None


def test_graph_shape():
    m = music.normalize({"on": True, "track": "lib:warm-wave", "vol": 20, "speed": 80, "duck": True})
    g = music.graph(m, 1, 20.0, "[sp]")
    assert "[1:a]" in g and "atempo=0.800" in g and "volume=0.200" in g and "sidechaincompress" in g and g.endswith("[aout]")
    assert "afade=t=out:st=18.50" in g
    plain = music.graph({**m, "duck": False, "speed": 100}, 2, 20.0, "[sp]")
    assert "sidechaincompress" not in plain and "atempo" not in plain
    assert music.graph(m, 1, 5.0, None).endswith("[mu]anull[aout]")


def test_real_mix_ducks_under_speech(tmp_path):
    # 8 s clip: a tone talks for the first 3 s, silence after
    src = tmp_path / "src.mp4"
    r = _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:d=8:r=30", "-f", "lavfi", "-i", "sine=f=300:d=8", "-af",
                "volume='if(lt(t,3),0.5,0.0)':eval=frame", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src))
    assert r.returncode == 0, r.stderr
    track = music.resolve("lib:warm-wave")
    out = tmp_path / "out.mp4"
    m = {**music.normalize({"on": True, "track": "lib:warm-wave", "vol": 60, "duck": True}), "path": str(track)}
    vr.render_vertical(str(src), 0, 8, str(out), vr.Layout("blur"), None, music=m)
    assert out.stat().st_size > 1000
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=30).stdout)
    assert 7.5 < dur < 8.5
    # the music is there after the speech stops, and it was pushed down while the voice was on
    after = _mean_db(out, 4.5, 2.5)
    assert after > -45
    no_duck = tmp_path / "nd.mp4"
    vr.render_vertical(str(src), 0, 8, str(no_duck), vr.Layout("blur"), None, music={**m, "duck": False})
    assert _mean_db(no_duck, 3.4, 1.0) - 0 > -45  # music plays during speech too when not ducked
    voice_only = tmp_path / "v.mp4"
    vr.render_vertical(str(src), 0, 8, str(voice_only), vr.Layout("blur"), None)
    assert _mean_db(voice_only, 4.5, 2.5) < -60  # without music the tail is silent


def test_mix_with_pauses_cut_and_mute(tmp_path):
    src = tmp_path / "src.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:d=8:r=30", "-f", "lavfi", "-i", "sine=f=300:d=8", "-shortest",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src))
    m = {**music.normalize({"on": True, "track": "lib:night-city"}), "path": str(music.resolve("lib:night-city"))}
    out = tmp_path / "o.mp4"
    vr.render_vertical(str(src), 0, 8, str(out), vr.Layout("blur"), None, cuts_rel=[(2.0, 4.0)],
                       mute_filter="volume=enable='between(t,1,1.5)':volume=0", music=m)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, timeout=30).stdout)
    assert 5.5 < dur < 6.6  # 8 s minus the 2 s cut


def test_routes_upload_list_delete(client, tmp_path):
    r = client.get("/api/music")
    assert r.status_code == 200 and len(r.json()["library"]) >= 4 and r.json()["mine"] == []
    wav = tmp_path / "my song.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=2", str(wav))
    up = client.post("/api/music/upload", files={"file": ("my song.wav", wav.read_bytes(), "audio/wav")})
    assert up.status_code == 200, up.text
    tid = up.json()["id"]
    assert tid.startswith("up:") and up.json()["name"] == "my song"
    assert [t["id"] for t in client.get("/api/music").json()["mine"]] == [tid]
    assert client.get("/api/music/file", params={"id": tid}).status_code == 200
    assert client.get("/api/music/file", params={"id": "up:../x.wav"}).status_code == 404
    bad = client.post("/api/music/upload", files={"file": ("a.exe", b"x" * 2000, "application/octet-stream")})
    assert bad.status_code == 400
    assert client.delete("/api/music/lib:warm-wave").status_code == 400
    d = client.delete("/api/music/" + tid)
    assert d.status_code == 200 and d.json()["mine"] == []
