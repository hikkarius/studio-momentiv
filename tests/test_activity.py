"""backend/activity.py: what the studio is doing right now (the line «Зараз: …»)."""
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

import vertical_render as vr
from backend import activity, server

client = TestClient(server.app, base_url="http://127.0.0.1:8000")


def test_work_is_listed_while_it_runs_and_gone_after_a_failure():
    assert activity.snapshot() == []
    with pytest.raises(RuntimeError):
        with activity.running("backup", "Роблю резервну копію бази"):
            now = client.get("/api/queue").json()["activity"]
            assert [(i["kind"], i["text"], i["percent"]) for i in now] == [("backup", "Роблю резервну копію бази", None)]
            raise RuntimeError("disk full")
    assert client.get("/api/queue").json()["activity"] == []


def test_percent_is_read_from_the_last_line_ffmpeg_wrote(tmp_path):
    f = tmp_path / "progress.txt"
    with activity.running("render", "Збираю", project_id="p", clip_index=3) as task:
        assert "-progress" in task.watch_ffmpeg(f, 20.0)
        assert task.percent() is None  # ffmpeg has not started yet
        f.write_text("frame=1\nout_time_us=N/A\nprogress=continue\n")
        assert task.percent() is None
        f.write_text("out_time_us=1000000\nprogress=continue\nout_time_us=5000000\nprogress=continue\n")
        assert activity.snapshot()[0] == {"kind": "render", "text": "Збираю", "percent": 25, "seconds": 0,
                                          "project_id": "p", "clip_index": 3}
        f.write_text("out_time_us=20500000\nprogress=end\n")
        assert task.percent() == 99


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_render_with_progress_gives_the_same_picture(tmp_path):
    src = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10", "-t", "3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src)], check=True, timeout=60)
    md5 = lambda p: subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "md5", "-"], capture_output=True, text=True,
                                   check=True, timeout=60).stdout
    vr.render_vertical(str(src), 0, 2, str(tmp_path / "a.mp4"), vr.Layout("blur"), None)
    seen = []

    class Spy(activity.Task):
        def watch_ffmpeg(self, progress_file, seconds):
            seen.append((progress_file, seconds))
            return super().watch_ffmpeg(progress_file, seconds)

    vr.render_vertical(str(src), 0, 2, str(tmp_path / "b.mp4"), vr.Layout("blur"), None, task=Spy("render", "x"))
    assert seen and seen[0][1] == 2
    assert md5(tmp_path / "a.mp4") == md5(tmp_path / "b.mp4")


def test_interface_errors_reach_the_log(caplog):
    with caplog.at_level("WARNING", logger="shorts_core"):
        assert client.post("/api/client-error", json={"text": "x is not a function\nat editor.js:10"}).status_code == 200
    assert "Interface: x is not a function | at editor.js:10" in caplog.text
    assert client.post("/api/client-error", json={"text": "x" * 3000}).status_code == 422
