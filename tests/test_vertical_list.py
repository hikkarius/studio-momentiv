"""Step 2 «Усі разом»: named templates, which 9:16 files are ready, «Зробити незроблені» in the background."""
import time
import uuid

from fastapi.testclient import TestClient

import vertical_render
from backend import db, server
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


def test_apply_template_to_all_kept_and_status_shows_it():
    pid = _project()
    db.update_clip_fields(pid, 2, vertical_opts=vertical_render.normalize_opts({"hook": True, "hook_text": "Гачок 2"}))
    db.update_clip_fields(pid, 3, review_status="drop")
    client.put("/api/vertical-templates", json={"name": "Стрім", "opts": {"style": "one", "hook": True}})
    r = client.post(f"/api/projects/{pid}/apply-template", json={"name": "Стрім", "clips": []})
    assert r.status_code == 200 and len(r.json()["clips"]) == 2  # the dropped clip is left alone
    clips = {c["clip_index"]: c for c in db.get_candidate_clips(pid)}
    assert clips[1]["vertical_opts"]["style"] == "one" and clips[2]["vertical_opts"]["hook_text"] == "Гачок 2"
    assert clips[3]["vertical_opts"] == {}
    st = client.get(f"/api/projects/{pid}/vertical-status").json()
    assert [(c["clip_index"], c["ready"], c["template"]) for c in st["clips"]] == [(1, False, "Стрім"), (2, False, "Стрім")]
    assert st["job"] is None
    assert client.post(f"/api/projects/{pid}/apply-template", json={"name": "Нема", "clips": []}).status_code == 404


def test_batch_renders_only_missing_and_status_turns_ready(monkeypatch):
    pid = _project()
    made = []

    def fake_ensure(project_id, proj, clip, subs):
        path, name = server._vertical_target(project_id, clip, subs)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        made.append(clip["clip_index"])
        return str(path), name
    monkeypatch.setattr(server, "_ensure_vertical", fake_ensure)
    # clip 1 is already made with its current settings
    c1 = next(c for c in db.get_candidate_clips(pid) if c["clip_index"] == 1)
    fake_ensure(pid, None, c1, True)
    made.clear()
    job = client.post(f"/api/projects/{pid}/render-vertical", json={"clips": []}).json()
    assert job["total"] == 2 and job["kind"] == "batch"
    for _ in range(50):
        if server._vjobs[job["id"]]["status"] != "running":
            break
        time.sleep(0.05)
    assert server._vjobs[job["id"]]["status"] == "completed" and sorted(made) == [2, 3]
    st = client.get(f"/api/projects/{pid}/vertical-status").json()
    assert all(c["ready"] for c in st["clips"])
    r = client.post(f"/api/projects/{pid}/render-vertical", json={"clips": []})
    assert r.status_code == 400 and "вже зроблені" in r.json()["detail"]
    # a changed look makes the clip «Не зроблено» again
    db.update_clip_fields(pid, 2, vertical_opts=vertical_render.normalize_opts({"style": "min"}))
    st = {c["clip_index"]: c["ready"] for c in client.get(f"/api/projects/{pid}/vertical-status").json()["clips"]}
    assert st == {1: True, 2: False, 3: True}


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

    def fake_ensure(project_id, proj, clip, subs):
        if clip["clip_index"] == bad:
            raise HTTPException(status_code=500, detail="ffmpeg впав")
        path, name = server._vertical_target(project_id, clip, subs)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mp4")
        made.append(clip["clip_index"])
        return str(path), name
    return fake_ensure


def test_batch_goes_on_after_a_failed_clip_and_says_which(monkeypatch):
    pid = _project()
    made = []
    monkeypatch.setattr(server, "_ensure_vertical", _ensure_failing_on(2, made))
    job = _wait(client.post(f"/api/projects/{pid}/render-vertical", json={"clips": []}).json()["id"])
    assert job["status"] == "completed" and sorted(made) == [1, 3] and sorted(job["ready"]) == [1, 3]
    assert job["failed"] == [{"clip_index": 2, "title": "К1", "error": "ffmpeg впав"}]
    # the list hears about it once, then no more
    st = client.get(f"/api/projects/{pid}/vertical-status").json()
    assert st["job"]["status"] == "completed" and st["job"]["failed"][0]["clip_index"] == 2
    assert client.get(f"/api/projects/{pid}/vertical-status").json()["job"] is None
    assert {c["clip_index"]: c["ready"] for c in st["clips"]} == {1: True, 2: False, 3: True}


def test_batch_where_every_clip_fails_is_a_failure(monkeypatch):
    pid = _project(1)
    monkeypatch.setattr(server, "_ensure_vertical", _ensure_failing_on(1, []))
    job = _wait(client.post(f"/api/projects/{pid}/render-vertical", json={"clips": []}).json()["id"])
    assert job["status"] == "failed" and job["error"] == "ffmpeg впав"
    assert client.get(f"/api/projects/{pid}/vertical-status").json()["job"]["status"] == "failed"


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

    def stop_after_first(project_id, proj, clip, subs, title_only=False):
        made.append(clip["clip_index"])
        job_id = next(k for k, j in server._vjobs.items() if j["project_id"] == pid and j["status"] == "running")
        assert client.post(f"/api/vertical-jobs/{job_id}/cancel").status_code == 200
        path, name = server._vertical_target(project_id, clip, subs)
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
