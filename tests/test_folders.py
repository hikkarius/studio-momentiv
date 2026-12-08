"""Home-page folders: one folder per video, unique names, deleting a folder keeps the videos."""
from fastapi.testclient import TestClient

from backend import db
from backend.server import app

client = TestClient(app)


def _video(pid):
    db.create_project(pid, f"{pid}.mp4", f"/nonexistent/{pid}.mp4", 100.0)


def _folder_of(pid):
    return db.get_project(pid)["folder_id"]


def test_new_video_has_no_folder():
    _video("fo_new")
    assert _folder_of("fo_new") == ""


def test_create_with_two_videos_and_move_back():
    _video("fo_a")
    _video("fo_b")
    r = client.post("/api/folders", json={"name": "  Стендап  ", "project_ids": ["fo_a", "fo_b"]})
    assert r.status_code == 200
    fid = r.json()["id"]
    assert r.json()["name"] == "Стендап"
    assert _folder_of("fo_a") == _folder_of("fo_b") == fid
    assert client.put("/api/projects/fo_a/folder", json={"folder_id": ""}).status_code == 200
    assert _folder_of("fo_a") == "" and _folder_of("fo_b") == fid


def test_names_are_unique_ignoring_case_and_not_empty():
    assert client.post("/api/folders", json={"name": "Львів"}).status_code == 200
    r = client.post("/api/folders", json={"name": "львів"})
    assert r.status_code == 400 and "вже є" in r.json()["detail"]
    assert client.post("/api/folders", json={"name": "   "}).status_code == 400
    assert client.post("/api/folders", json={"name": "x" * 61}).status_code == 400


def test_rename_and_delete_keep_videos():
    _video("fo_c")
    fid = client.post("/api/folders", json={"name": "Кіно", "project_ids": ["fo_c"]}).json()["id"]
    other = client.post("/api/folders", json={"name": "Одеса"}).json()["id"]
    assert client.patch(f"/api/folders/{fid}", json={"name": "одеса"}).status_code == 400
    assert client.patch(f"/api/folders/{fid}", json={"name": "Фільми"}).json()["name"] == "Фільми"
    assert client.delete(f"/api/folders/{fid}").status_code == 200
    assert db.get_project("fo_c") is not None and _folder_of("fo_c") == ""
    assert client.delete(f"/api/folders/{fid}").status_code == 404
    assert other in [f["id"] for f in client.get("/api/folders").json()["folders"]]


def test_unknown_folder_or_video_is_refused():
    _video("fo_d")
    assert client.put("/api/projects/fo_d/folder", json={"folder_id": "f_nope"}).status_code == 404
    assert client.put("/api/projects/nope_zzz/folder", json={"folder_id": ""}).status_code == 404
    assert _folder_of("fo_d") == ""


def test_project_list_carries_folder_id():
    _video("fo_e")
    fid = client.post("/api/folders", json={"name": "Список", "project_ids": ["fo_e"]}).json()["id"]
    got = db.list_recent_projects(limit=500, include_test=True)
    assert [p["folder_id"] for p in got if p["id"] == "fo_e"] == [fid]
