"""Friends' choices for statistics: the problem report carries bare numbers, scripts/choice_stats.py adds the reports up."""
import importlib.util
import json
import os
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend import app_update, db, server, settings_routes
from backend.support_report import CHOICES_FILE

spec = importlib.util.spec_from_file_location("choice_stats", Path(__file__).resolve().parent.parent / "scripts" / "choice_stats.py")
choice_stats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(choice_stats)

client = TestClient(server.app)


def _report(monkeypatch, path: Path) -> Path:
    monkeypatch.setattr(app_update, "_fetch_latest", lambda repo: (None, None))
    monkeypatch.setattr(settings_routes, "_log_file_path", lambda: path.parent / "none.log")
    r = client.get("/api/support-report")
    assert r.status_code == 200
    path.write_bytes(r.content)
    return path


def _video(pid: str):
    db.create_project(pid, "Таємна назва", f"/v/{pid}.mp4", 600)
    db.save_candidate_clips(pid, [{"start": 10, "end": 28, "title": "Секретний заголовок", "hook": "слова з розмови", "score": 70},
                                  {"start": 60, "end": 100, "title": "Другий", "score": 90}])


def test_report_has_numbers_without_titles_and_talk(monkeypatch, tmp_path):
    _video("2026_taiemna_nazva")
    _video("untouched")
    db.update_clip_fields("2026_taiemna_nazva", 1, review_status="drop")
    db.update_clip_fields("2026_taiemna_nazva", 2, review_status="done", cuts=[[70, 72]])
    db.update_clip_bounds("2026_taiemna_nazva", 2, 55, 100)
    with zipfile.ZipFile(_report(monkeypatch, tmp_path / "a.zip")) as z:
        text = z.read(CHOICES_FILE).decode("utf-8")
    [v] = json.loads(text)["videos"]
    assert [c["status"] for c in v["clips"]] == ["drop", "done"]
    assert (v["clips"][1]["found_start"], v["clips"][1]["start"], v["clips"][1]["cut_sec"]) == (60, 55, 2.0)
    for secret in ("назва", "taiemna", "заголовок", "слова", ".mp4"):
        assert secret not in text


def test_nothing_marked_means_no_choices_file(monkeypatch, tmp_path):
    _video("plain")
    with zipfile.ZipFile(_report(monkeypatch, tmp_path / "a.zip")) as z:
        assert CHOICES_FILE not in z.namelist()


def test_reports_add_up_and_the_newest_wins(monkeypatch, tmp_path):
    _video("one")
    db.update_clip_fields("one", 1, review_status="keep")
    old = _report(monkeypatch, tmp_path / "old.zip")
    os.utime(old, (1, 1))
    db.update_clip_fields("one", 1, review_status="drop")
    db.update_clip_fields("one", 2, review_status="done")
    db.update_clip_bounds("one", 2, 55, 100)
    client.delete("/api/projects/one")  # deleted videos count too
    _report(monkeypatch, tmp_path / "new.zip")
    (tmp_path / "broken.zip").write_bytes(b"not a zip")
    videos, sources = choice_stats.gather([tmp_path])
    assert dict(sources) == {"old.zip": 1, "new.zip": 1, "broken.zip": 0}
    r = choice_stats.collect(videos)
    assert (r["videos"], r["fair"], r["taken"], r["marked"]) == (1, 1, 1, 2)
    assert r["length"] == [("15–20", 0, 1), ("45–60", 1, 1)]
    assert r["found_length"] == [("15–20", 0, 1), ("30–45", 1, 1)]
    assert r["edges"] == {"clips": 1, "earlier": 1, "later": 0, "longer_end": 0, "shorter_end": 0}
    assert choice_stats.gather([Path(db.DB_PATH)])[0] == videos
