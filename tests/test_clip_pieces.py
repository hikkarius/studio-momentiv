"""Cutting a clip into pieces and deleting one (S, Del): stored apart from the pauses, always out of the finished clip."""
import json
import zipfile

import pauses
import subtitles_generator
from backend import choice_archive, db, server
from fastapi.testclient import TestClient

from .test_story_reshape import _project, _words

client = TestClient(server.app)
URL = "/api/projects/p_r/clips/1"


def _clip(i=1):
    return next(c for c in db.get_candidate_clips("p_r") if c["clip_index"] == i)


def _patch(**fields):
    return client.patch(URL, json=fields)


def test_deleted_piece_is_cut_even_with_pauses_off_but_not_from_the_original():
    _project()
    r = _patch(splits=[150.0, 130.0], removed=[[130.0, 150.0]])
    assert r.status_code == 200, r.text
    c = r.json()["clip"]
    assert c["splits"] == [130.0, 150.0] and c["removed"] == [[130.0, 150.0]]
    assert c["cuts"] == [[110.0, 111.0], [200.0, 201.0]]  # the pauses are a list of their own
    assert server._clip_cuts(c) == [(110.0, 111.0), (130.0, 150.0), (200.0, 201.0)]
    c = _patch(cuts_off=True).json()["clip"]
    assert server._clip_cuts(c) == [(130.0, 150.0)]
    assert db.seam_cuts(c) == []  # 20 s long, still not the seam of a glued clip


def test_new_tempo_keeps_deleted_pieces_and_ignores_pauses_inside_them(monkeypatch):
    _project()
    _patch(removed=[[130.0, 150.0]])
    monkeypatch.setattr(server, "_clip_sound", lambda p, i: (100.0, 220.0, [], []))
    monkeypatch.setattr(pauses, "find_pauses", lambda *a, **k: [(120.0, 121.0), (140.0, 141.0), (149.0, 152.0)])
    d = client.post(URL + "/pauses", json={}).json()
    assert d["cuts"] == [[120.0, 121.0], [150.0, 152.0]] and d["removed_sec"] == 3.0
    assert _clip()["removed"] == [[130.0, 150.0]]


def test_whole_clip_cannot_be_deleted():
    _project()
    assert _patch(removed=[[100.0, 219.8]]).status_code == 400
    assert _clip()["removed"] == []


def test_parts_and_glue_carry_pieces():
    _project()
    _patch(splits=[120.0, 180.0], removed=[[150.0, 170.0]])
    pieces = client.post(URL + "/split", json={"at": [160.0]}).json()["clips"]  # right inside the deleted piece
    a, b = sorted(pieces, key=lambda c: c["start_sec"])
    assert (a["splits"], a["removed"]) == ([120.0], [[150.0, 160.0]])
    assert (b["splits"], b["removed"]) == ([180.0], [[160.0, 170.0]])
    # not a frame of the deleted piece stays at the border
    assert server._clip_cuts(a)[-1] == (150.0, 160.0) and server._clip_cuts(b)[0] == (160.0, 170.0)
    a, b = db.move_seam("p_r", a["clip_index"], b["clip_index"], 140.0)
    assert (a["removed"], server._clip_cuts(b)[0]) == ([], (150.0, 170.0))  # the border passed the piece: still deleted
    glued = db.merge_clips("p_r", a["clip_index"], b["clip_index"])
    assert glued["splits"] == [120.0, 180.0]
    assert server._clip_cuts(glued)[1:-1] == [(150.0, 170.0)]


def test_part_that_would_be_empty_is_refused():
    _project()
    _patch(removed=[[100.0, 130.0]])
    assert client.post(URL + "/split", json={"at": [115.0]}).status_code == 400


def test_part_of_a_story_gets_its_side_of_the_piece(monkeypatch):
    _project()
    _patch(removed=[[150.0, 170.0]])
    monkeypatch.setattr(server, "_story_split", lambda proj, clip: 160.0)
    c = _clip()
    assert server._part_clip({}, c, 1)["removed"] == [[150.0, 160.0]]
    assert server._part_clip({}, c, 2)["removed"] == [[160.0, 170.0]]


def test_subtitles_zip_and_choice_statistics(monkeypatch, tmp_path):
    _project()
    _patch(removed=[[130.0, 150.0]], cuts_off=True)
    words = _words(100.0, 220.0)
    for w in words:
        if 130 < w["start"] < 149:
            w["word"] = "зайве"
    monkeypatch.setattr(subtitles_generator, "load_transcript_cache", lambda *a, **k: ([], words, "uk"))
    out = subtitles_generator.create_all_subtitles_zip("p_r", "x", "v.mp4", [_clip()], str(tmp_path / "s.zip"))
    text = zipfile.ZipFile(out).read(zipfile.ZipFile(out).namelist()[0]).decode()
    assert "зайве" not in text and "слово" in text and "00:01:4" not in text  # 100 s are left, not 120
    row = next(r for r in db.dump_clip_rows("p_r") if r["clip_index"] == 1)
    n = choice_archive._clip_numbers(row)
    assert (n["cuts"], n["removed"], n["removed_sec"]) == (0, 1, 20.0)
    assert json.loads(row["removed"]) == [[130.0, 150.0]]
