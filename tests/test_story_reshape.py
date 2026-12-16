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
    assert client.post("/api/projects/p_r/clips/1/split", json={"at": [102.0]}).status_code == 400  # a 2 s piece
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


def test_far_clips_are_not_neighbours_but_can_be_glued_by_choice():
    _project()
    assert db.merge_neighbour(db.get_candidate_clips("p_r"), db.get_candidate_clips("p_r")[1], True) is None  # 130 s away
    # a chosen far clip: the video between them is cut out, the two play one after another
    r = client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 3})
    assert r.status_code == 200, r.text
    m = r.json()["clip"]
    assert (m["start_sec"], m["end_sec"]) == (100.0, 430.0)
    assert [220.0, 400.0] in m["cuts"] and [110.0, 111.0] in m["cuts"]  # own cuts stay, the gap is cut out
    assert m["kind"] == "story"  # 120 + 30 s played
    # the later clip may be the one that is open
    _project("p_r2")
    r = client.post("/api/projects/p_r2/clips/3/merge", json={"with_index": 2})
    assert r.status_code == 200 and r.json()["clip"]["clip_index"] == 2 and r.json()["clip"]["end_sec"] == 430.0


def test_merge_limits_and_bad_requests():
    _project()
    assert client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 1}).status_code == 400  # itself
    assert client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 99}).status_code == 404
    far = {"start_sec": 3000.0, "end_sec": 3030.0}
    near = {"start_sec": 100.0, "end_sec": 130.0}
    assert "забагато" in db.merge_problem(near, far)
    assert "понад 4 хв" in db.merge_problem({"start_sec": 0.0, "end_sec": 200.0}, {"start_sec": 205.0, "end_sec": 300.0})
    assert db.merge_problem({"start_sec": 0.0, "end_sec": 200.0}, {"start_sec": 900.0, "end_sec": 930.0}) is None  # gap cut out: 230 s


def test_pieces_share_a_group_and_titles_follow_the_order():
    _project()
    pieces = client.post("/api/projects/p_r/clips/1/split", json={"at": [140.0, 180.0]}).json()["clips"]
    assert {p["story_group"] for p in pieces} == {1}
    assert [p["title"] for p in pieces] == ["Історія · 1/3", "Історія · 2/3", "Історія · 3/3"]
    # glue the first two: two pieces are left, renumbered; the other clips never get a group
    client.post("/api/projects/p_r/clips/1/merge", json={"with_index": pieces[1]["clip_index"]})
    left = [c for c in db.get_candidate_clips("p_r") if c["story_group"]]
    assert [c["title"] for c in sorted(left, key=lambda c: c["start_sec"])] == ["Історія · 1/2", "Історія · 2/2"]
    # one more glue: the group dissolves and the title is plain again
    client.post("/api/projects/p_r/clips/1/merge", json={"with_index": left[-1]["clip_index"] if left[-1]["clip_index"] != 1 else left[0]["clip_index"]})
    assert [c["story_group"] for c in db.get_candidate_clips("p_r")] == [None, None, None][:len(db.get_candidate_clips("p_r"))]
    assert db.get_candidate_clips("p_r")[0]["title"] == "Історія"


def test_moving_a_seam_changes_both_neighbours_and_keeps_them_long_enough():
    _project()
    a, b = client.post("/api/projects/p_r/clips/1/split", json={"at": [160.0]}).json()["clips"]
    r = client.post(f"/api/projects/p_r/clips/{a['clip_index']}/seam", json={"next_index": b["clip_index"], "at": 150.5})
    assert r.status_code == 200
    got = {c["clip_index"]: c for c in r.json()["clips"]}
    assert got[a["clip_index"]]["end_sec"] == 150.5 and got[b["clip_index"]]["start_sec"] == 150.5
    assert got[a["clip_index"]]["duration"] == 50.5 and got[b["clip_index"]]["duration"] == 69.5
    for at in (102.0, 218.0):  # a piece would get shorter than 5 s
        assert client.post(f"/api/projects/p_r/clips/{a['clip_index']}/seam",
                           json={"next_index": b["clip_index"], "at": at}).status_code == 400


def test_clip_rows_snapshot_restores_a_glue_and_a_split():
    _project()
    before = client.get("/api/projects/p_r/clip-rows").json()["rows"]
    client.post("/api/projects/p_r/clips/1/merge", json={})
    after = client.get("/api/projects/p_r/clip-rows").json()["rows"]
    assert len(before) == 3 and len(after) == 2
    r = client.post("/api/projects/p_r/clip-rows", json={"rows": before})
    assert r.status_code == 200 and 1 in r.json()["changed"] and 2 in r.json()["changed"]
    assert client.get("/api/projects/p_r/clip-rows").json()["rows"] == before
    assert [c["clip_index"] for c in db.get_candidate_clips("p_r")] == [1, 2, 3]
    client.post("/api/projects/p_r/clip-rows", json={"rows": after})  # redo
    assert client.get("/api/projects/p_r/clip-rows").json()["rows"] == after
    # a split: back to one clip, the group is gone again
    client.post("/api/projects/p_r/clip-rows", json={"rows": before})
    client.post("/api/projects/p_r/clips/1/split", json={"parts": 2})
    client.post("/api/projects/p_r/clip-rows", json={"rows": before})
    assert [c["story_group"] for c in db.get_candidate_clips("p_r")] == [None, None, None]
    assert client.post("/api/projects/p_r/clip-rows", json={"rows": [{"x": 1}]}).status_code == 400
    assert client.get("/api/projects/nope/clip-rows").status_code in (400, 404)


def test_seam_of_a_glued_clip_survives_pauses_off_and_returned_and_unglue_splits_it():
    _project()
    client.patch("/api/projects/p_r/clips/1", json={"cuts": [[150.0, 151.0]]})
    glued = client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 3}).json()["clip"]
    assert any(b - a > 100 for a, b in glued["cuts"])
    seam = next([a, b] for a, b in glued["cuts"] if b - a > 10)
    # «Усі паузи повернуто» sends no cuts: the seam stays (it is the clip's shape, not a pause)
    c = client.patch("/api/projects/p_r/clips/1", json={"cuts": []}).json()["clip"]
    assert c["cuts"] == [seam]
    # pauses switched off: the seam is still cut in what is rendered
    client.patch("/api/projects/p_r/clips/1", json={"cuts": [[150.0, 151.0]]})
    c = client.patch("/api/projects/p_r/clips/1", json={"cuts_off": True}).json()["clip"]
    assert server._clip_cuts(c) == [tuple(seam)]
    # «Розʼєднати тут»: two independent clips again, each with its own pauses
    r = client.post("/api/projects/p_r/clips/1/unglue", json={"at": (seam[0] + seam[1]) / 2})
    assert r.status_code == 200
    a, b = sorted(r.json()["clips"], key=lambda x: x["start_sec"])
    assert (a["start_sec"], a["end_sec"], b["start_sec"], b["end_sec"]) == (100.0, seam[0], seam[1], 430.0)
    assert a["cuts"] == [[150.0, 151.0]] and b["cuts"] == [] and not b["story_group"]
    assert client.post("/api/projects/p_r/clips/1/unglue", json={"at": 160.0}).status_code == 400  # no seam there


def test_cut_pauses_on_a_glued_clip_keeps_the_seam_and_skips_the_video_between(monkeypatch):
    _project()
    glued = client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 3}).json()["clip"]
    seam = next([a, b] for a, b in glued["cuts"] if b - a > 10)
    words = _words(100.0, 430.0, pause_at=300.0)  # long pauses also inside the cut-out video (≈300 s)
    monkeypatch.setattr(server, "_clip_sound", lambda pid, i: (100.0, 430.0, None, words))
    r = client.post("/api/projects/p_r/clips/1/pauses", json={"min_gap": 0.5, "keep": 0.2})
    assert r.status_code == 200
    cuts = r.json()["clip"]["cuts"]
    assert seam in cuts and all(not (seam[0] < a < seam[1]) for a, b in cuts if [a, b] != seam)
    prev = client.get("/api/projects/p_r/clips/1/pauses/preview").json()["tempos"]
    assert all(t["removed_sec"] < 60 for t in prev.values())  # not the minutes between the pieces


def test_drop_one_piece_of_a_glued_clip():
    _project()
    client.patch("/api/projects/p_r/clips/3", json={"cuts": [[410.0, 411.0]]})
    client.post("/api/projects/p_r/clips/1/merge", json={"with_index": 3})
    r = client.post("/api/projects/p_r/clips/1/drop-piece", json={"piece": 1})
    assert r.status_code == 200
    c = r.json()["clip"]
    assert (c["start_sec"], c["end_sec"], c["cuts"]) == (400.0, 430.0, [[410.0, 411.0]])  # only the far piece is left
    assert client.post("/api/projects/p_r/clips/1/drop-piece", json={"piece": 1}).status_code == 400  # not glued any more
    _project("p_r3")
    client.post("/api/projects/p_r3/clips/1/merge", json={"with_index": 3})
    c = client.post("/api/projects/p_r3/clips/1/drop-piece", json={"piece": 2}).json()["clip"]
    assert (c["start_sec"], c["end_sec"]) == (100.0, 220.0) and all(b - a < 10 for a, b in c["cuts"])


def test_glue_a_third_far_clip_counts_only_what_plays_and_a_clip_inside_the_gap_gets_its_own_piece():
    pid = "p_r4"
    src = server.UPLOADS_DIR / "r4.mp4"
    Path(src).write_bytes(b"\0" * 2048)
    db.create_project(pid, "Відео", str(src), 3000.0)
    db.save_candidate_clips(pid, [
        {"start": 100.0, "end": 130.0, "title": "A", "score": 90},
        {"start": 400.0, "end": 430.0, "title": "B", "score": 80},
        {"start": 700.0, "end": 730.0, "title": "C", "score": 70},
        {"start": 250.0, "end": 270.0, "title": "D", "score": 60},
    ])
    assert client.post(f"/api/projects/{pid}/clips/1/merge", json={"with_index": 2}).status_code == 200
    # the glued clip spans 330 s but plays 60 s: a third far clip still fits under 4 min
    r = client.post(f"/api/projects/{pid}/clips/1/merge", json={"with_index": 3})
    assert r.status_code == 200, r.json()
    c = r.json()["clip"]
    assert [x for x in c["cuts"] if x[1] - x[0] > 10] == [[130.0, 400.0], [430.0, 700.0]]
    # a clip lying inside a seam becomes a piece of its own, the seam splits around it
    c = client.post(f"/api/projects/{pid}/clips/1/merge", json={"with_index": 4}).json()["clip"]
    assert [x for x in c["cuts"] if x[1] - x[0] > 10] == [[130.0, 250.0], [270.0, 400.0], [430.0, 700.0]]
    assert sum(y - x for x, y in db.glue_layout(c, c)) == 110.0
