"""«Скасувати» while a clip is being made: ffmpeg stops at once, nothing half-made is left, the next start works."""
import subprocess
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import hwdec
import vertical_render
from backend import activity, db, prepare, server
from backend.server import app

client = TestClient(app)


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    f = tmp_path_factory.mktemp("cancel") / "talk.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=30", "-f", "lavfi", "-i", "sine=d=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(f)], check=True, timeout=60)
    return f


@pytest.fixture
def pid(video):
    pid = f"test_cancel_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Подкаст", str(video), 30)
    db.save_candidate_clips(pid, [{"start": 0.0, "end": 20.0, "title": "Момент", "score": 90}])
    # a cut pause: the 16:9 clip is encoded too
    db.update_clip_fields(pid, 1, review_status="keep", cuts=[[5.0, 6.0]], vertical_opts=vertical_render.normalize_opts({"frame": "blur"}))
    return pid


@pytest.fixture
def slow(monkeypatch):
    """ffmpeg reads the video at the speed of watching it: 20 seconds for this clip."""
    real = hwdec.decode_tries
    monkeypatch.setattr(hwdec, "decode_tries", lambda *a, **k: [["-re"]])
    return lambda: monkeypatch.setattr(hwdec, "decode_tries", real)


def _start(call):
    got = {}
    t = threading.Thread(target=lambda: got.update(r=call()))
    t.start()
    return t, got


def _working(kind):
    for _ in range(200):
        if any(i["kind"] == kind for i in activity.snapshot()):
            time.sleep(0.5)  # ffmpeg is running by now
            return
        time.sleep(0.05)
    raise AssertionError("nothing was started")


def _files(pid):
    return [f.name for f in server._safe_project_output_dir(pid).rglob("*") if f.suffix in (".mp4", ".zip", ".progress")]


@pytest.mark.parametrize("kind, method, link", [("render", "POST", "vertical?subs=false"), ("cut", "GET", "download?part=0")])
def test_a_clip_is_stopped_in_the_middle_and_made_again(pid, slow, kind, method, link):
    url = f"/api/projects/{pid}/clips/1/{link}"
    t, got = _start(lambda: client.request(method, f"{url}&job=one_{kind}"))
    _working(kind)
    before = time.time()
    assert client.post(f"/api/renders/one_{kind}/cancel").status_code == 200
    t.join(10)
    assert time.time() - before < 2 and got["r"].status_code == 409
    assert not _files(pid) and not activity.snapshot() and not prepare._asked
    assert not db.get_candidate_clips(pid)[0]["downloads"]
    assert client.request(method, f"{url}&job=one_{kind}").status_code == 409  # a late request of the same download starts nothing
    slow()
    assert client.request(method, f"{url}&job=two").status_code == 200


def test_a_clip_waiting_for_its_turn_is_stopped(pid):
    with vertical_render.RENDER_LOCK:
        t, got = _start(lambda: client.post(f"/api/projects/{pid}/clips/1/vertical?subs=false&job=wait"))
        time.sleep(1)
        client.post("/api/renders/wait/cancel")
        t.join(3)
        assert got["r"].status_code == 409
    assert not vertical_render.RENDER_LOCK.locked()


@pytest.mark.parametrize("path, kind", [("export-vertical-zip", "render"), ("export-zip", "cut")])
def test_an_archive_stops_in_the_middle_of_a_clip(pid, slow, path, kind):
    job = client.post(f"/api/projects/{pid}/{path}", json={}).json()
    _working(kind)
    client.post(f"/api/vertical-jobs/{job['id']}/cancel")
    for _ in range(40):
        if client.get(f"/api/vertical-jobs/{job['id']}").json()["status"] != "running":
            break
        time.sleep(0.05)
    got = client.get(f"/api/vertical-jobs/{job['id']}").json()
    assert got["status"] == "cancelled" and got["failed"] == [] and not _files(pid)


def test_stopping_what_is_not_there_is_harmless():
    assert client.post("/api/renders/nobody/cancel").status_code == 200
