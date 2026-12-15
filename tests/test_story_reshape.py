"""Splitting a clip into 2–3 and gluing neighbours back (right-button menu of a clip)."""
from pathlib import Path

from fastapi.testclient import TestClient

from backend import db, server
from backend.server import app
from clip_refiner import split_points

client = TestClient(app)


def _words(t0, t1, every=8.0, pause_at=None):
    out, t, n = [], t0, 0
    while t < t1 - 0.5:
        n += 1
        out.append({"word": "слово" + ("." if n % 5 == 0 else ""), "start": t, "end": t + 0.4})
        t += 0.5 if n % 5 else (1.6 if pause_at is not None and abs(t - pause_at) < 4 else 0.7)
    return out


def _project(pid="p_r"):
    src = server.UPLOADS_DIR / "r.mp4"
    Path(src).parent.mkdir(parents=True, exist_ok=True)
    Path(src).write_bytes(b"\0" * 2048)
    db.create_project(pid, "Відео", str(src), 600.0)
    db.save_candidate_clips(pid, [
        {"start": 100.0, "end": 220.0, "title": "Історія", "kind": "story", "score": 90},
        {"start": 225.0, "end": 270.0, "title": "Продовження", "score": 70},
        {"start": 400.0, "end": 430.0, "title": "Далеко", "score": 60},
    ])
    db.update_project_status(pid, "ready")
    db.update_clip_fields(pid, 1, review_status="keep", caption="підпис", cuts=[[110.0, 111.0], [200.0, 201.0]])


def test_split_points_land_on_pauses_and_keep_parts_long_enough():
    w = _words(100.0, 220.0, pause_at=140.0)
    cuts = split_points(100.0, 220.0, w, 3)
    assert len(cuts) == 2 and cuts[0] < cuts[1]
    edges = [100.0, *cuts, 220.0]
    assert all(b - a >= 15 for a, b in zip(edges, edges[1:]))
    assert split_points(100.0, 125.0, w, 2) is None  # 25 s cannot give two 15 s parts
    assert split_points(100.0, 220.0, None, 2) == [160.0]  # without words: the even position


def test_split_endpoint_makes_clips_keeping_state_and_cuts():
    _project()
    r = client.post("/api/projects/p_r/clips/1/split", json={"parts": 3})
    assert r.status_code == 200, r.text
    pieces = r.json()["clips"]
    assert [p["clip_index"] for p in pieces] == [1, 4, 5]
    assert all(p["review_status"] == "keep" and p["caption"] == "підпис" for p in pieces)
    assert pieces[0]["title"] == "Історія · 1/3" and pieces[2]["title"] == "Історія · 3/3"
    assert pieces[0]["start_sec"] == 100.0 and pieces[2]["end_sec"] == 220.0
    assert pieces[0]["end_sec"] == pieces[1]["start_sec"] and pieces[1]["end_sec"] == pieces[2]["start_sec"]
    assert [p["cuts"] for p in pieces] == [[[110.0, 111.0]], [], [[200.0, 201.0]]]
    assert all(p["kind"] == "" and p["story_view"] == "whole" for p in pieces)  # 40 s pieces are ordinary clips


def test_split_at_a_moment_and_bad_requests():
    _project()
    assert client.post("/api/projects/p_r/clips/1/split", json={"at": [105.0]}).status_code == 400  # a 5 s piece
    assert client.post("/api/projects/p_r/clips/1/split", json={}).status_code == 400
    assert client.post("/api/projects/p_r/clips/3/split", json={"parts": 3}).status_code == 400  # 30 s: no 3 × 15 s
    r = client.post("/api/projects/p_r/clips/3/split", json={"parts": 2})  # 15 + 15 fits
    assert r.status_code == 200 and len(r.json()["clips"]) == 2
    r = client.post("/api/projects/p_r/clips/1/split", json={"at": [170.0]})
    assert r.status_code == 200 and r.json()["clips"][0]["kind"] == "story" and r.json()["clips"][0]["duration"] == 70.0


def test_merge_glues_neighbours_into_one_and_split_merge_roundtrips():
    _project()
    assert client.post("/api/projects/p_r/clips/3/merge", json={}).status_code == 400  # nothing next to it
    r = client.post("/api/projects/p_r/clips/1/merge", json={})
    assert r.status_code == 200, r.text
    m = r.json()["clip"]
    assert (m["start_sec"], m["end_sec"], m["clip_index"]) == (100.0, 270.0, 1) and r.json()["removed"] == 2
    assert m["kind"] == "story" and m["review_status"] == "keep" and m["title"] == "Історія"
    assert [c["clip_index"] for c in db.get_candidate_clips("p_r")] == [1, 3]
    # split in 2, glue the second piece back to the first (from the second one's side)
    pieces = client.post("/api/projects/p_r/clips/1/split", json={"parts": 2}).json()["clips"]
    r = client.post(f"/api/projects/p_r/clips/{pieces[1]['clip_index']}/merge", json={"with_index": 1})
    assert r.status_code == 200 and r.json()["clip"]["clip_index"] == 1 and r.json()["clip"]["title"] == "Історія"
    assert (r.json()["clip"]["start_sec"], r.json()["clip"]["end_sec"]) == (100.0, 270.0)


def test_far_or_too_long_clips_do_not_merge():
    _project()
    assert db.merge_neighbour(db.get_candidate_clips("p_r"), db.get_candidate_clips("p_r")[1], True) is None  # 130 s away
    r = client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 3})
    assert r.status_code == 400
