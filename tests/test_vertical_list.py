"""Step 2, several clips: named templates, archives of 9:16, clips made in advance (backend/prepare.py)."""
import sys
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import vertical_render
from backend import db, prepare, server
from backend.server import app

client = TestClient(app)


def _project(n=3):
    pid = f"test_vlist_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Подкаст", "/tmp/none.mp4", 600)
    db.save_candidate_clips(pid, [{"start": i * 40.0, "end": i * 40.0 + 25, "title": f"К{i}", "score": 90 - i} for i in range(n)])
    for i in range(1, n + 1):
        db.update_clip_fields(pid, i, review_status="keep")
    return pid


def test_template_keeps_clip_own_words_and_title():
    own = {"style": "kar", "hook": True, "hook_text": "Мій гачок", "edits": {"12.30": {"w": "слово"}}, "size": 1.2}
    tpl = vertical_render.template_of({"style": "one", "color": "FF4D4D", "hook": False, "hook_text": "чужий", "edits": {"1.00": {"w": "x"}}})
    assert "hook_text" not in tpl and "edits" not in tpl
    out = vertical_render.apply_template(own, tpl)
    assert out["style"] == "one" and out["color"] == "FF4D4D" and out["hook"] is False and out["size"] == 1.0
    assert out["hook_text"] == "Мій гачок" and out["edits"] == {"12.30": {"w": "слово"}}


def test_templates_save_overwrite_delete():
    r = client.put("/api/vertical-templates", json={"name": "  Подкаст  ", "opts": {"style": "hl", "color": "FF4D4D", "edits": {"1.00": {"w": "x"}}}})
    assert r.status_code == 200
    t = r.json()["templates"]
    assert [x["name"] for x in t] == ["Подкаст"] and t[0]["opts"]["color"] == "FF4D4D" and "edits" not in t[0]["opts"]
    client.put("/api/vertical-templates", json={"name": "Подкаст", "opts": {"style": "min"}})
    assert client.get("/api/vertical-templates").json()["templates"][0]["opts"]["style"] == "min"
    assert client.put("/api/vertical-templates", json={"name": "a/b", "opts": {}}).status_code == 422
    assert client.delete("/api/vertical-templates/Подкаст").json()["templates"] == []
    assert client.delete("/api/vertical-templates/Подкаст").status_code == 404


def test_template_copy_and_rename_keep_stored_look():
    client.put("/api/vertical-templates", json={"name": "Один", "opts": {"style": "one"}})
    r = client.post("/api/vertical-templates/Один/copy", json={"name": "Один копія"})
    names = [x["name"] for x in r.json()["templates"]]
    assert names == ["Один", "Один копія"]
    r = client.post("/api/vertical-templates/Один копія/copy", json={"name": "Два", "move": True})
    t = {x["name"]: x for x in r.json()["templates"]}
    assert sorted(t) == ["Два", "Один"] and t["Два"]["opts"] == t["Один"]["opts"]
    assert client.post("/api/vertical-templates/Нема/copy", json={"name": "X"}).status_code == 404
    assert client.post("/api/vertical-templates/Два/copy", json={"name": "a/b"}).status_code == 422
    client.delete("/api/vertical-templates/Два")
    client.delete("/api/vertical-templates/Один")


def test_apply_template_to_all_kept():
    pid = _project()
    db.update_clip_fields(pid, 2, vertical_opts=vertical_render.normalize_opts({"hook": True, "hook_text": "Гачок 2"}))
    db.update_clip_fields(pid, 3, review_status="drop")
    client.put("/api/vertical-templates", json={"name": "Стрім", "opts": {"style": "one", "hook": True}})
    r = client.post(f"/api/projects/{pid}/apply-template", json={"name": "Стрім", "clips": []})
    assert r.status_code == 200 and len(r.json()["clips"]) == 2  # the dropped clip is left alone
    clips = {c["clip_index"]: c for c in db.get_candidate_clips(pid)}
    assert clips[1]["vertical_opts"]["style"] == "one" and clips[2]["vertical_opts"]["hook_text"] == "Гачок 2"
    assert clips[3]["vertical_opts"] == {}
    assert client.post(f"/api/projects/{pid}/apply-template", json={"name": "Нема", "clips": []}).status_code == 404


def test_template_never_turns_stream_mode_on_other_videos():
    tpl = vertical_render.template_of({"frame": "stream", "style": "one"})
    assert "frame" not in tpl and tpl["style"] == "one"
    assert vertical_render.apply_template({"frame": "blur"}, tpl)["frame"] == "blur"


def _wait(job_id):
    for _ in range(100):
        if server._vjobs[job_id]["status"] != "running":
            break
        time.sleep(0.05)
    return server._vjobs[job_id]


def _ensure_failing_on(bad: int, made: list):
    from fastapi import HTTPException

    def fake_ensure(project_id, proj, clip, subs, job=None):
        if clip["clip_index"] == bad:
            raise HTTPException(status_code=500, detail="ffmpeg впав")
        path, name = server._vertical_target(project_id, clip, subs), server._vertical_name(project_id, clip, subs)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        made.append(clip["clip_index"])
        return str(path), name
    return fake_ensure


def test_zip_leaves_out_a_failed_clip_and_lists_it(monkeypatch):
    import zipfile
    pid = _project()
    made = []
    monkeypatch.setattr(server, "_ensure_vertical", _ensure_failing_on(3, made))
    job = _wait(client.post(f"/api/projects/{pid}/export-vertical-zip", json={"subs": True}).json()["id"])
    assert job["status"] == "completed" and sorted(made) == [1, 2]
    assert [f["clip_index"] for f in job["failed"]] == [3]
    with zipfile.ZipFile(job["file"]) as zf:
        assert len(zf.namelist()) == 2
    assert not any(c["downloads"] for c in db.get_candidate_clips(pid))  # made, not taken yet
    assert client.get(f"/api/vertical-jobs/{job['id']}/file").status_code == 200
    marks = {c["clip_index"]: c["downloads"] for c in db.get_candidate_clips(pid)}
    assert marks[1]["9x16"]["at"] and marks[2]["9x16"]["end"] and marks[3] == {}  # only the clips inside
    r = client.get(f"/api/vertical-jobs/{job['id']}")
    assert r.json()["failed"][0]["error"] == "ffmpeg впав"


def test_zip_of_chosen_clips_can_be_stopped(monkeypatch):
    pid = _project()
    made = []

    def stop_after_first(project_id, proj, clip, subs, title_only=False, job=None):
        made.append(clip["clip_index"])
        job_id = next(k for k, j in server._vjobs.items() if j["project_id"] == pid and j["status"] == "running")
        assert client.post(f"/api/vertical-jobs/{job_id}/cancel").status_code == 200
        path, name = server._vertical_target(project_id, clip, subs), server._vertical_name(project_id, clip, subs)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        return str(path), name

    monkeypatch.setattr(server, "_ensure_vertical", stop_after_first)
    job = _wait(client.post(f"/api/projects/{pid}/export-vertical-zip", json={"subs": True, "clips": [1, 3]}).json()["id"])
    assert job["status"] == "cancelled" and len(made) == 1 and not job["file"]
    assert not list(server._safe_project_output_dir(pid).glob("*.zip"))
    assert client.get(f"/api/vertical-jobs/{job['id']}/file").status_code == 404
    assert client.post("/api/vertical-jobs/nope/cancel").status_code == 404


def test_zip_with_no_clip_made_fails_honestly(monkeypatch):
    pid = _project(1)
    monkeypatch.setattr(server, "_ensure_vertical", _ensure_failing_on(1, []))
    job = _wait(client.post(f"/api/projects/{pid}/export-vertical-zip", json={"subs": True}).json()["id"])
    assert job["status"] == "failed" and job["error"] == "ffmpeg впав" and not job.get("file")


def test_own_quick_looks_are_kept_per_framing_without_the_clip_s_own_things():
    opts = {"style": "gold", "frame": "blur", "hook": True, "hook_text": "Мій", "edits": {"1.00": {"w": "x"}}, "size": 0.6}
    looks = client.put("/api/quick-looks/blur/talk", json={"opts": opts}).json()["looks"]
    assert list(looks) == ["blur:talk"] and looks["blur:talk"]["style"] == "gold" and looks["blur:talk"]["size"] == 0.6
    assert not {"frame", "mode", "music", "hook_text", "edits"} & set(looks["blur:talk"])
    assert client.put("/api/quick-looks/blur/nope", json={"opts": {}}).status_code == 422
    assert client.put("/api/quick-looks/center/talk", json={"opts": {}}).status_code == 422
    assert client.delete("/api/quick-looks/blur/talk").json()["looks"] == {} == client.get("/api/quick-looks").json()["looks"]


# ─── 9:16 made in advance ───

@pytest.fixture
def ahead(monkeypatch):
    monkeypatch.setattr(prepare, "RETRY_SEC", 0.01)
    monkeypatch.setattr(prepare, "_lines", {})
    yield
    prepare._lines.clear()
    _idle()


def _idle():
    for _ in range(300):
        if not prepare._working:
            return
        time.sleep(0.02)
    raise AssertionError("still at work")


def _fake(made, bad=(), hold=None):
    def ensure(project_id, proj, clip, subs, title_only=False, job=None):
        assert job is not None and subs
        if hold:
            hold.wait(5)
        job.check()
        if clip["clip_index"] in bad:
            raise RuntimeError("ffmpeg впав")
        path, name = server._vertical_target(project_id, clip, subs, proj, title_only), server._vertical_name(project_id, clip, subs, title_only)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        made.append(clip["clip_index"])
        return str(path), name
    return ensure


def test_only_the_marked_clips_are_made_in_the_order_they_were_sent(ahead, monkeypatch):
    pid, made = _project(4), []
    url = f"/api/projects/{pid}/prepare"
    monkeypatch.setattr(server, "_ensure_vertical", _fake(made, bad=(2,)))
    assert client.get(url).json() == {"now": None, "wait": [], "total": 0, "failed": [], "percent": None, "ready": []}
    time.sleep(0.1)
    assert not made  # asking starts nothing
    assert client.post(url, json={"clips": []}).status_code == 422
    assert client.post(url, json={"clips": [3, 2, 1]}).json()["total"] == 3
    _idle()
    got = client.get(url).json()
    assert made == [3, 1] and sorted(got["ready"]) == [1, 3] and not got["wait"]
    assert got["failed"] == [{"clip_index": 2, "error": "ffmpeg впав"}]
    db.update_clip_fields(pid, 1, vertical_opts=vertical_render.normalize_opts({"style": "one", "size": 1.4}))
    assert client.get(url).json()["ready"] == [3]  # a changed clip is no longer ready, and is not made again by itself
    time.sleep(0.1)
    assert made == [3, 1]
    assert client.post(url, json={"clips": [3]}).json()["wait"] == []  # ready already


def test_the_line_can_be_stopped(ahead, monkeypatch):
    pid, made, hold = _project(3), [], threading.Event()
    url = f"/api/projects/{pid}/prepare"
    monkeypatch.setattr(server, "_ensure_vertical", _fake(made, hold=hold))
    client.post(url, json={"clips": [1, 2]})
    assert client.post(url, json={"clips": [2, 3]}).json()["total"] == 3  # more of them, none twice
    client.delete(url)
    hold.set()
    _idle()
    assert not made and client.get(url).json()["wait"] == []


def test_a_clip_stopped_by_a_download_is_made_after_it(ahead, monkeypatch, tmp_path):
    pid, made, hold = _project(1), [], threading.Event()
    url = f"/api/projects/{pid}/prepare"
    monkeypatch.setattr(server, "_ensure_vertical", _fake(made, hold=hold))
    client.post(url, json={"clips": [1]})
    for _ in range(100):
        if prepare.current() and prepare.current().paths:
            break
        time.sleep(0.02)
    with prepare.author(tmp_path / "other.mp4"):
        hold.set()
        time.sleep(0.2)
        assert not made and client.get(url).json()["wait"] == [1]
    _idle()
    assert made == [1]


def test_a_download_stops_the_render_made_in_advance(tmp_path):
    job = prepare.Job("p", 1, [tmp_path / "a.mp4"])
    said = []

    def work():
        try:
            job.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=60)
        except prepare.Cancelled:
            said.append("stopped")
    t = threading.Thread(target=work)
    prepare._job = job
    try:
        t.start()
        time.sleep(0.5)
        with prepare.author(tmp_path / "a.mp4"):  # this very file: let it finish
            assert not job.cancelled
        with prepare.author(tmp_path / "b.mp4"):
            assert job.cancelled
        t.join(5)
        assert said == ["stopped"]
    finally:
        prepare._job = None
    out = prepare.Job("p", 1, []).run([sys.executable, "-c", "print('ok')"], timeout=60, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "ok"


@pytest.mark.parametrize("opts,want", [
    ({"style": "hl", "hook": True}, (True, False)),
    ({"style": "none", "hook": True}, (False, True)),
    ({"style": "none", "fx": {"plate": {"on": True, "text": "Пісня", "color": "111111"}}}, (False, True)),
    ({"style": "none"}, (False, False)),
])
def test_no_subtitles_look_keeps_the_title_in_the_clip(opts, want):
    """«Вибрати кілька», the ZIP and «Підготувати» ask for the clip with subtitles; with «Без субтитрів» the title vanished from it."""
    import vertical_render
    assert server._text_kind(vertical_render.normalize_opts(opts), True, False) == want
    assert server._text_kind(vertical_render.normalize_opts(opts), False, False) == (False, False)  # «Чисте» stays clean
