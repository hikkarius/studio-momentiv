"""The clean 16:9 clip starts exactly at the chosen start, not at the key frame before it, so its SRT matches the voice."""
import re
import subprocess
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from backend import db, server
from backend.server import app

client = TestClient(app)
START, END = 14.3, 19.8


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """Key frames only every 10 s; silent until 14.8 s, a tone after it."""
    f = tmp_path_factory.mktemp("exact") / "talk.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=30",
                    "-f", "lavfi", "-i", "sine=d=30,volume=0:enable='lt(t,14.8)'", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "250", "-keyint_min", "250", "-sc_threshold", "0", "-c:a", "aac", str(f)], check=True, timeout=60)
    return f


@pytest.fixture
def pid(video):
    pid = f"test_exact_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Моє відео 1.mp4", str(video), 30)
    db.save_candidate_clips(pid, [{"start": START, "end": END, "title": "Момент", "score": 90}])
    db.update_clip_fields(pid, 1, review_status="keep")
    return pid


def _length(f):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                                capture_output=True, text=True, timeout=20).stdout)


def test_the_clip_starts_at_the_chosen_start(pid, tmp_path):
    res = client.get(f"/api/projects/{pid}/clips/1/download")
    assert res.status_code == 200
    f = tmp_path / "clip.mp4"
    f.write_bytes(res.content)
    assert _length(f) == pytest.approx(END - START, abs=0.1)
    out = subprocess.run(["ffmpeg", "-i", str(f), "-af", "silencedetect=n=-50dB:d=0.2", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=30).stderr
    assert float(re.search(r"silence_end: ([\d.]+)", out)[1]) == pytest.approx(14.8 - START, abs=0.1)


def test_original_without_cuts_stays_a_stream_copy(pid, monkeypatch):
    monkeypatch.setattr(server.pauses, "render_with_cuts", lambda *a, **k: pytest.fail("re-encoded"))
    assert client.get(f"/api/projects/{pid}/clips/1/download?raw=1").status_code == 200


def test_zip_name_has_no_leftover_of_the_file_extension(pid):
    job = client.post(f"/api/projects/{pid}/export-zip", json={"clips": [1]}).json()
    for _ in range(600):
        now = client.get(f"/api/vertical-jobs/{job['id']}").json()
        if now["status"] != "running":
            break
        time.sleep(0.05)
    assert now["status"] == "completed"
    assert now["filename"] == "Моє_відео_1_1_clips.zip"
