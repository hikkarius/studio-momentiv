"""With studio.auto_pauses on (off by default) new clips come with their pauses already cut; reviewed clips and stories stay as they are."""
import pytest
from fastapi.testclient import TestClient

import pauses
from backend import db, job_runner
from backend.server import app
from config_schema import StudioConfig

R = pauses.LEVEL_RATE


def _levels(*parts):
    out = []
    for sec, v in parts:
        out += [float(v)] * int(round(sec * R))
    return out


def _words(a, b):
    return [{"start": t, "end": t + 0.4, "word": "слово"} for t in (x * 0.5 for x in range(int(a * 2), int(b * 2)))]


def test_default_is_off_and_validated():
    assert StudioConfig().auto_pauses == "off"
    with pytest.raises(ValueError):
        StudioConfig(auto_pauses="crazy")


@pytest.fixture()
def project(monkeypatch):
    db.create_project("p_auto", "v.mp4", "v.mp4", 600.0)
    db.save_candidate_clips("p_auto", [
        {"start": 100.0, "end": 130.0, "title": "a"},
        {"start": 200.0, "end": 230.0, "title": "b"},
        {"start": 300.0, "end": 400.0, "title": "story", "kind": "story", "split": 350.0},
    ])
    # a quiet lead-in (gives the clip its noise floor) and a 0.5 s pause: «щільно» (0.4) cuts it, «звичайно» (0.6) does not
    lv = _levels((3, -60), (7, -20), (0.5, -60), (19.5, -20))
    monkeypatch.setattr(job_runner, "_clip_levels", lambda pid, src, lo, hi: lv if hi - lo < 40 else [])
    return {"id": "p_auto", "source_path": "v.mp4"}


def test_dense_cuts_new_clips_not_stories(project):
    assert job_runner.apply_auto_pauses("p_auto", project, [], "dense") == 2
    clips = {c["title"]: c for c in db.get_candidate_clips("p_auto")}
    assert clips["a"]["cuts"] and not clips["a"]["cuts_off"]
    assert clips["story"]["cuts"] == []


def test_off_cuts_nothing_and_tempo_decides_how_much(project):
    assert job_runner.apply_auto_pauses("p_auto", project, [], "off") == 0
    assert all(c["cuts"] == [] for c in db.get_candidate_clips("p_auto"))
    job_runner.apply_auto_pauses("p_auto", project, [], "normal")
    normal = len(db.get_candidate_clips("p_auto")[0]["cuts"])
    db.update_clip_fields("p_auto", 1, cuts=[])
    job_runner.apply_auto_pauses("p_auto", project, [], "dense")
    assert len(db.get_candidate_clips("p_auto")[0]["cuts"]) == normal + 1  # the 0.5 s pause only «щільно» takes


def test_reviewed_and_already_cut_clips_keep_their_choice(project):
    clips = db.get_candidate_clips("p_auto")
    db.update_clip_fields("p_auto", clips[0]["clip_index"], review_status="done")
    db.update_clip_fields("p_auto", clips[1]["clip_index"], cuts=[(205.0, 206.0)])
    assert job_runner.apply_auto_pauses("p_auto", project, [], "dense") == 0
    after = db.get_candidate_clips("p_auto")
    assert after[0]["cuts"] == [] and after[1]["cuts"] == [[205.0, 206.0]]


def test_failure_never_breaks_the_analysis(project, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("ffmpeg gone")
    monkeypatch.setattr(job_runner, "_clip_levels", boom)
    assert job_runner.apply_auto_pauses("p_auto", project, [], "dense") == 0


def test_setting_is_editable_from_settings_screen():
    c = TestClient(app)
    assert c.post("/api/settings", json={"studio": {"auto_pauses": "calm"}}).status_code == 200
    assert c.get("/api/settings").json()["values"]["studio"]["auto_pauses"] == "calm"
    assert c.post("/api/settings", json={"studio": {"auto_pauses": "wild"}}).status_code == 400


def test_one_unreadable_clip_does_not_cost_the_others_their_cuts(project, monkeypatch):
    good = job_runner._clip_levels

    def levels(pid, src, lo, hi):
        if lo == 100.0:
            raise OSError("no sound")
        return good(pid, src, lo, hi)

    monkeypatch.setattr(job_runner, "_clip_levels", levels)
    assert job_runner.apply_auto_pauses("p_auto", project, [], "dense") == 1
    clips = {c["title"]: c for c in db.get_candidate_clips("p_auto")}
    assert clips["b"]["cuts"] and not clips["a"]["cuts"]
