"""«Архів вибору»: the author's marks, bounds, downloads and the talk stay after the video is deleted."""
import sqlite3
import time

from fastapi.testclient import TestClient

import transcription
from backend import backup, choice_archive, db, server

client = TestClient(server.app)
WORDS = [{"start": 1.0, "end": 1.4, "word": "Привіт"}]
SEGMENTS = [{"start": 1.0, "end": 4.0, "text": "Привіт усім."}]


def _video(pid: str, touched: bool = True):
    src = server.UPLOADS_DIR / f"{pid}.mp4"
    src.write_bytes(pid.encode() * 100)
    db.create_project(pid, f"Відео {pid}", str(src), 600)
    db.save_candidate_clips(pid, [{"start": 10, "end": 40, "title": "Перший"}, {"start": 60, "end": 90, "title": "Другий"}])
    transcription.save_transcript_cache(str(src), SEGMENTS, WORDS, "uk")
    if touched:
        db.update_clip_fields(pid, 1, review_status="done", cuts=[[15, 17]])
        db.update_clip_fields(pid, 2, review_status="drop")
        db.update_clip_bounds(pid, 1, 6, 42)
    return src


def _archive():
    with db.get_db() as conn:
        return choice_archive.load(conn)


def test_choices_and_talk_stay_after_the_video_is_deleted():
    src = _video("p_arch")
    assert client.delete("/api/projects/p_arch").status_code == 200
    assert not src.exists() and db.get_project("p_arch") is None and db.get_candidate_clips("p_arch") == []
    [v] = _archive()
    assert (v["title"], v["duration"]) == ("Відео p_arch", 600)
    first, second = v["clips"]
    assert (first["review_status"], second["review_status"]) == ("done", "drop")
    assert (first["found_start_sec"], first["start_sec"], first["found_end_sec"], first["end_sec"]) == (10, 6, 40, 42)
    assert first["cuts"] == "[[15.0, 17.0]]"
    assert v["transcript"] == {"lang": "uk", "segments": SEGMENTS, "words": WORDS}


def test_untouched_video_is_not_kept():
    _video("p_plain", touched=False)
    client.delete("/api/projects/p_plain")
    assert _archive() == []


def test_a_broken_archive_never_blocks_deleting(monkeypatch):
    _video("p_err")

    def fail(*a, **k):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(choice_archive, "save", fail)
    assert client.delete("/api/projects/p_err").status_code == 200
    assert db.get_project("p_err") is None


def test_download_is_remembered_and_counts_as_a_choice(monkeypatch, tmp_path):
    _video("p_dl", touched=False)
    made = tmp_path / "a.mp4"
    made.write_bytes(b"x")
    monkeypatch.setattr(server, "_ensure_clip_file", lambda *a, **k: (str(made), "a.mp4"))
    monkeypatch.setattr(server, "_ensure_vertical", lambda *a, **k: (str(made), "a.mp4"))
    assert client.get("/api/projects/p_dl/clips/2/download").status_code == 200
    assert client.get("/api/projects/p_dl/clips/2/vertical").status_code == 200
    client.delete("/api/projects/p_dl")
    [v] = _archive()
    assert v["clips"][0]["downloads"] == "{}"
    assert '"16x9"' in v["clips"][1]["downloads"] and '"9x16"' in v["clips"][1]["downloads"]


def test_archive_download_marks_only_the_clips_inside(monkeypatch, tmp_path):
    _video("p_zip")
    made = tmp_path / "a.mp4"
    made.write_bytes(b"x")

    def entries(pid, proj, c, job):
        if c["clip_index"] == 2:
            raise RuntimeError("no")
        return [("a.mp4", made)]

    monkeypatch.setattr(server, "_clean_zip_entries", entries)
    job = client.post("/api/projects/p_zip/export-zip", json={"clips": [1, 2]}).json()
    for _ in range(100):
        if client.get(f"/api/vertical-jobs/{job['id']}").json()["status"] != "running":
            break
        time.sleep(0.05)
    assert [c["downloads"] for c in db.get_candidate_clips("p_zip")] == [{}, {}]  # made, not taken yet
    assert client.get(f"/api/vertical-jobs/{job['id']}/file").status_code == 200
    first, second = db.get_candidate_clips("p_zip")
    got = first["downloads"]["16x9"]
    assert (got["start"], got["end"]) == (6, 42) and abs(got["at"] - time.time()) < 60
    assert second["downloads"] == {}


def test_restoring_a_copy_keeps_the_archive_and_does_not_count_twice():
    _video("p_old")
    _video("p_new")
    copy = backup.create_backup("manual")
    client.delete("/api/projects/p_old")
    client.delete("/api/projects/p_new")
    assert len(_archive()) == 2
    backup.restore_backup(copy["name"])
    assert db.get_project("p_old") and _archive() == []  # both videos are back
    client.delete("/api/projects/p_new")
    assert [v["project_id"] for v in _archive()] == ["p_new"]
    with db.get_db() as conn:
        assert len(choice_archive.raw_rows(conn)) == 2


def test_a_piece_cut_off_a_clip_has_no_found_bounds():
    _video("p_split", touched=False)
    db.split_clip("p_split", 1, [25.0])
    piece = [c for c in db.get_candidate_clips("p_split") if c["clip_index"] == 3][0]
    assert piece["found_start_sec"] is None and piece["found_end_sec"] is None
