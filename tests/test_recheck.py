"""Step 3 «Доперевірка»: Gemini is asked only about places without a clip, and a find becomes a clip only on «В роботі»."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from ai_selector import GeminiIncompleteError, GeminiQuotaError
from backend import db, recheck
from backend.server import app

client = TestClient(app)
PID = "proj_recheck1"


def _segs(minutes, step=10):
    return [{"start": float(t), "end": float(t + step), "text": f"Репліка номер {t} про те, як це було насправді."}
            for t in range(0, minutes * 60, step)]


@pytest.fixture
def video(monkeypatch):
    """20 minutes of talk with clips at 1:40–2:20 and 10:00–10:50."""
    db.create_project(PID, "Розмова", "talk.mp4", 1200.0)
    db.save_candidate_clips(PID, [{"start": 100, "end": 140, "title": "А", "score": 80}, {"start": 600, "end": 650, "title": "Б", "score": 70}])
    db.update_project_status(PID, "ready")
    segs = _segs(20)
    words = [{"start": s["start"] + i, "end": s["start"] + i + 0.9, "word": w + ("." if i == 7 else "")}
             for s in segs for i, w in enumerate("раз два три чотири п'ять шість сім вісім".split())]
    monkeypatch.setattr(recheck, "load_transcript_cache", lambda *a, **k: (segs, words, "uk"))
    monkeypatch.setattr(recheck.job_runner, "_find_webcam_once", lambda *a: False)
    return segs


def _cand(start, end, title="Нове", n=7):
    return {"start": start, "end": end, "title": title, "reason": "Сильно", "category": "content",
            "hook": n, "emotion": n, "standalone": n, "value": n}


def _gemini(monkeypatch, answer):
    calls = []

    def fake(**kw):
        calls.append(kw)
        out = answer(kw) if callable(answer) else answer
        if isinstance(out, Exception):
            raise out
        return [dict(c) for c in out]

    monkeypatch.setattr(recheck, "analyze_and_find_clips", fake)
    return calls


def _wait(status=("completed", "failed", "cancelled")):
    for _ in range(200):
        d = client.get(f"/api/projects/{PID}/recheck").json()
        if d["job"] and d["job"]["status"] in status:
            return d
        time.sleep(0.02)
    raise AssertionError(f"the search never ended: {d}")


def _run():
    assert client.post(f"/api/projects/{PID}/recheck").status_code == 200
    return _wait()


def test_free_spans():
    assert recheck.free_spans([(100, 140), (150, 200)], 300) == [(0.0, 100), (200, 300.0)]
    assert recheck.free_spans([(0, 290), (50, 60)], 300) == []       # nested clips, a short tail
    assert recheck.free_spans([], 300) == [(0.0, 300.0)]


def test_nothing_before_the_first_search(video):
    assert client.get(f"/api/projects/{PID}/recheck").json() == {"finds": [], "job": None}


def test_gemini_reads_only_places_without_clips(video, monkeypatch):
    calls = _gemini(monkeypatch, [_cand(300, 330, "Слабше", 5), _cand(800, 840, "Сильніше", 9), _cand(105, 135, "Повтор")])
    d = _run()
    assert d["job"]["status"] == "completed"
    asked = calls[0]["segments"]
    assert not [s for s in asked if 100 <= s["start"] and s["end"] <= 140]
    assert not [s for s in asked if 600 <= s["start"] and s["end"] <= 650]
    assert [f["title"] for f in d["finds"]] == ["Сильніше", "Слабше"]      # best first, the repeat is gone
    assert len(db.get_candidate_clips(PID)) == 2                            # steps 1 and 2 do not change


def test_second_search_skips_shown_and_rejected(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330), _cand(800, 840)])
    a, b = _run()["finds"]
    assert client.post(f"/api/projects/{PID}/recheck/{a['id']}/drop").status_code == 200
    calls = _gemini(monkeypatch, [_cand(300, 330), _cand(800, 840), _cand(1000, 1030, "Ще")])
    finds = _run()["finds"]
    assert sorted(f["title"] for f in finds) == ["Нове", "Ще"]
    for f in (a, b):
        mid = (f["start_sec"] + f["end_sec"]) / 2
        assert not [s for s in calls[0]["segments"] if s["start"] <= mid < s["end"]]


def test_nothing_new_is_an_honest_answer(video, monkeypatch):
    _gemini(monkeypatch, [])
    d = _run()
    assert d["job"]["status"] == "completed" and d["finds"] == [] and "не знайшлось" in d["job"]["message"]


def test_no_request_when_everything_is_covered(video, monkeypatch):
    db.save_candidate_clips(PID, [{"start": 0, "end": 1195, "title": "Усе", "score": 80}])
    calls = _gemini(monkeypatch, [])
    assert _run()["job"]["status"] == "completed" and not calls


def test_limit_is_said_and_answered_parts_are_kept(video, monkeypatch):
    _gemini(monkeypatch, GeminiIncompleteError("Ліміт ключа на сьогодні вичерпано.", {"w1": [_cand(300, 330)]}, 2, GeminiQuotaError("x", daily=True)))
    d = _run()
    assert d["job"]["status"] == "failed" and "Ліміт" in d["job"]["error"] and "не загубиться" in d["job"]["error"]
    assert db.get_project(PID)["status"] == "ready"                          # the video itself is fine
    calls = _gemini(monkeypatch, [_cand(300, 330)])
    assert len(_run()["finds"]) == 1
    assert "w1" in calls[0]["done_windows"]
    assert recheck._load_windows(PID) == {}


def test_try_again_asks_google_for_real_after_a_daily_limit(video, monkeypatch, tmp_path):
    import json
    import time
    import ai_selector
    state = tmp_path / "quota.json"
    state.write_text(json.dumps({"some-model": time.time() + 3600}), encoding="utf-8")
    monkeypatch.setattr(ai_selector, "QUOTA_STATE_PATH", state)
    _gemini(monkeypatch, [])
    _run()
    assert "some-model" not in json.loads(state.read_text(encoding="utf-8"))


def test_take_makes_one_clip_in_work_and_undo_removes_it(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330)])
    f = _run()["finds"][0]
    url = f"/api/projects/{PID}/recheck/{f['id']}"
    for _ in range(2):  # a double click
        idx = client.post(f"{url}/take").json()["find"]["clip_index"]
    clips = db.get_candidate_clips(PID)
    new = [c for c in clips if c["clip_index"] == idx]
    assert len(clips) == 3 and new[0]["review_status"] == "keep" and not new[0]["reserve"] and new[0]["title"] == "Нове"
    assert (new[0]["start_sec"], new[0]["end_sec"]) == (f["start_sec"], f["end_sec"])
    assert client.get(f"/api/projects/{PID}/recheck").json()["finds"] == []
    assert client.post(f"{url}/undo").status_code == 200
    assert len(db.get_candidate_clips(PID)) == 2
    assert len(client.get(f"/api/projects/{PID}/recheck").json()["finds"]) == 1


def test_undo_never_deletes_a_clip_the_author_worked_on(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330)])
    f = _run()["finds"][0]
    url = f"/api/projects/{PID}/recheck/{f['id']}"
    idx = client.post(f"{url}/take").json()["find"]["clip_index"]
    db.update_clip_fields(PID, idx, title="Моя назва")
    assert client.post(f"{url}/undo").status_code == 409
    assert len(db.get_candidate_clips(PID)) == 3


def test_bounds_can_be_moved_before_taking(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330)])
    f = _run()["finds"][0]
    url = f"/api/projects/{PID}/recheck/{f['id']}"
    assert client.put(url, json={"start": 295.5, "end": 341.25}).json()["find"]["start_sec"] == 295.5
    assert client.put(url, json={"start": 300, "end": 300.5}).status_code == 400
    client.post(f"{url}/take")
    c = db.get_candidate_clips(PID)[-1]
    assert (c["start_sec"], c["end_sec"], c["duration"]) == (295.5, 341.25, 45.75)


def test_second_press_joins_the_running_search_and_cancel_stops_it(video, monkeypatch):
    go = threading.Event()

    def slow(kw):
        go.wait(5)
        return [_cand(300, 330)]

    _gemini(monkeypatch, slow)
    a = client.post(f"/api/projects/{PID}/recheck").json()["job_id"]
    assert client.post(f"/api/projects/{PID}/recheck").json()["job_id"] == a
    assert client.delete(f"/api/projects/{PID}/recheck").json() == {"cancelled": True}
    go.set()
    d = _wait()
    assert d["job"]["status"] == "cancelled" and d["finds"] == []
    assert not recheck.job_runner._analyze_lock.locked()


def test_deleting_the_video_deletes_its_finds(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330)])
    _run()
    db.delete_project(PID)
    assert recheck.all_finds(PID) == []


def test_unknown_find_and_video(video):
    assert client.post(f"/api/projects/{PID}/recheck/999/take").status_code == 404
    assert client.get("/api/projects/nope12345/recheck").status_code == 404


@pytest.fixture
def spanish(video, monkeypatch, tmp_path):
    """The same talk, but in Spanish. Returns the requests for a translation."""
    import translation
    from backend import server
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: (video, [], "es"))
    calls = []
    monkeypatch.setattr(translation, "translate_texts", lambda items, lang, what, client=None: (calls.append(list(items)) or [f"uk:{t}" for t in items]))
    return calls


@pytest.mark.parametrize("status", ["", "keep", "done"])
def test_a_find_takes_any_status_and_can_come_back(video, monkeypatch, status):
    _gemini(monkeypatch, [_cand(300, 330)])
    f = _run()["finds"][0]
    url = f"/api/projects/{PID}/recheck/{f['id']}"
    idx = client.post(f"{url}/take", json={"status": status}).json()["find"]["clip_index"]
    clip = next(c for c in db.get_candidate_clips(PID) if c["clip_index"] == idx)
    assert clip["review_status"] == status and not clip["reserve"]
    assert client.post(f"{url}/undo").status_code == 200
    assert len(db.get_candidate_clips(PID)) == 2


def test_undo_keeps_a_clip_with_another_status_since(video, monkeypatch):
    _gemini(monkeypatch, [_cand(300, 330)])
    url = f"/api/projects/{PID}/recheck/{_run()['finds'][0]['id']}"
    assert client.post(f"{url}/take", json={"status": "drop"}).status_code == 422  # that is what /drop is for
    idx = client.post(f"{url}/take", json={"status": ""}).json()["find"]["clip_index"]
    db.update_clip_fields(PID, idx, review_status="keep")
    assert client.post(f"{url}/undo").status_code == 409


def test_titles_come_together_and_the_text_of_one_find_on_demand(video, monkeypatch, spanish):
    _gemini(monkeypatch, [_cand(300, 330, "Uno"), _cand(800, 830, "Dos")])
    _run()
    url = f"/api/projects/{PID}/recheck/translate"
    finds = client.post(url, json={}).json()["finds"]
    assert [sorted(c) for c in spanish] == [["Dos", "Uno"]] and [set(f["uk"]) for f in finds] == [{"title"}, {"title"}]
    client.post(url, json={})
    assert len(spanish) == 1
    f = finds[0]
    after = {x["id"]: x for x in client.post(url, json={"find_id": f["id"]}).json()["finds"]}
    lines = after[f["id"]]["uk"]["lines"]
    assert lines[0]["start"] < f["start_sec"] and lines[-1]["end"] > f["end_sec"]  # a little before and after too
    assert all(ln["uk"] == "uk:" + ln["text"] for ln in lines)
    import translation
    monkeypatch.setattr(translation, "translate_texts", lambda items, *a, **k: [f"інше:{t}" for t in items])
    same = next(x for x in client.post(url, json={"find_id": f["id"]}).json()["finds"] if x["id"] == f["id"])["uk"]
    assert same["title"] == f["uk"]["title"] and same["lines"][0]["uk"].startswith("інше:")  # the title on the screen stays
    assert len(spanish) == 2 and "lines" not in after[finds[1]["id"]]["uk"]
    client.put(f"/api/projects/{PID}/recheck/{f['id']}", json={"start": f["start_sec"], "end": f["end_sec"] + 40})
    again = client.post(url, json={"find_id": f["id"]}).json()["finds"]
    assert next(x for x in again if x["id"] == f["id"])["uk"]["lines"][-1]["end"] > f["end_sec"] + 40


def test_the_translation_goes_to_step_1_with_the_clip_and_leaves_with_it(video, monkeypatch, spanish):
    _gemini(monkeypatch, [_cand(300, 330, "Uno")])
    f = _run()["finds"][0]
    client.post(f"/api/projects/{PID}/recheck/translate", json={"find_id": f["id"]})
    url = f"/api/projects/{PID}/recheck/{f['id']}"
    key = str(client.post(f"{url}/take").json()["find"]["clip_index"])
    tr = client.get(f"/api/projects/{PID}/translation").json()
    assert tr["titles"][key] == "uk:Uno" and tr["clips"][key]
    client.post(f"{url}/undo")
    tr = client.get(f"/api/projects/{PID}/translation").json()
    assert key not in tr["titles"] and key not in tr["clips"]
    assert client.get(f"/api/projects/{PID}/recheck").json()["finds"][0]["uk"]["title"] == "uk:Uno"  # not asked for again


def test_translation_says_why_it_is_not_there(video, monkeypatch, spanish):
    import translation
    from backend import server
    _gemini(monkeypatch, [_cand(300, 330)])
    _run()
    def limit(*a, **k):
        raise translation.TranslationError("Ліміт")
    monkeypatch.setattr(translation, "translate_texts", limit)
    r = client.post(f"/api/projects/{PID}/recheck/translate", json={})
    assert r.status_code == 503 and "Ліміт" in r.json()["detail"]
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: (video, [], "uk"))
    assert client.post(f"/api/projects/{PID}/recheck/translate", json={}).status_code == 400


def test_a_find_pulled_onto_a_clip_stays_and_is_translated(video, monkeypatch, spanish):
    _gemini(monkeypatch, [_cand(560, 590)])
    f = _run()["finds"][0]
    url = f"/api/projects/{PID}/recheck"
    for end in (620, 640):  # the clip there begins at 600
        client.put(f"{url}/{f['id']}", json={"start": f["start_sec"], "end": end})
        assert [x["end_sec"] for x in client.get(url).json()["finds"]] == [end]
    uk = client.post(f"{url}/translate", json={"find_id": f["id"]}).json()["finds"][0]["uk"]
    assert uk["lines"][-1]["end"] >= 640
    db.save_candidate_clips(PID, [{"start": 555, "end": 595, "title": "В", "score": 80}])  # a clip on the found place still hides it
    assert client.get(url).json()["finds"] == []
