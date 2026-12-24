"""bounds_refine.py — «Точніші межі для інтерв'ю»: which edges move, and that any failure leaves the clips alone."""
import json
from unittest.mock import MagicMock

import pytest

import bounds_refine
from constants import FilterMode

LINES = [(0.0, "Розкажи про свою роботу."), (20.0, "Коли ти зрозумів, що гроші не головне?"),
         (26.0, "Ну, десь після другого інфаркту."), (31.0, "Я лежав у лікарні й думав про друзів."),
         (40.0, "І тоді продав усе."), (70.0, "А тепер про музику.")]


def _talk():
    words, segments = [], []
    for s, text in LINES:
        parts = text.split()
        words += [{"start": s + k * 0.4, "end": s + k * 0.4 + 0.35, "word": w} for k, w in enumerate(parts)]
        segments.append({"start": s, "end": s + len(parts) * 0.4, "text": text})
    return words, segments


CLIP = {"start": 25.9, "end": 34.0, "title": "Лікарня", "score": 80, "hook_text": "Ну, десь", "unclear": {"at": 25.9}}


def _refine(clips, answer, min_len=5, max_len=60):
    out = bounds_refine.refine_bounds(clips, *_talk(), min_len, max_len, 2.0, ask=lambda p: answer)
    return [{k: v for k, v in c.items() if k != "refined"} for c in out]


def test_prompt_shows_the_talk_on_both_sides():
    seen = []
    bounds_refine.refine_bounds([CLIP], *_talk(), 15, 60, ask=lambda p: seen.append(p) or [])
    assert " [1] 19.9–" in seen[0] and "*[2] 25.9–" in seen[0] and "*[3]" in seen[0] and " [4] 39.9–" in seen[0]
    assert "від 15 до 60 секунд" in seen[0]


def test_both_edges_move_to_the_chosen_phrases():
    out = _refine([CLIP], [{"n": 1, "why": "", "first": 1, "last": 4}])[0]
    assert (out["start"], out["end"]) == (19.88, pytest.approx(41.9))
    assert out["hook_text"].startswith("Коли ти зрозумів") and "unclear" not in out
    assert CLIP["start"] == 25.9  # the given clips are not changed


def test_same_phrases_keep_the_exact_bounds():
    assert _refine([CLIP], [{"n": 1, "why": "", "first": 2, "last": 3}]) == [CLIP]


@pytest.mark.parametrize("answer", [
    None, {}, [{"n": 5, "first": 1, "last": 2}], [{"n": 1, "first": 3, "last": 2}], [{"n": 1, "first": -1, "last": 2}],
    [{"n": 1, "first": 1, "last": 99}], [{"n": "x"}], [{"n": 1, "first": 5, "last": 5}],  # the last one is another moment
])
def test_nonsense_changes_nothing(answer):
    assert _refine([CLIP], answer) == [CLIP]


def test_an_edge_that_runs_into_a_neighbour_stays_and_the_other_moves():
    other = {"start": 19.0, "end": 25.0, "title": "Б", "score": 10}
    clip, neighbour = _refine([CLIP, other], [{"n": 1, "first": 1, "last": 4}])
    assert clip["start"] == 25.9 and clip["end"] == pytest.approx(41.9) and "unclear" in clip
    assert neighbour == other


def test_length_limits_hold():
    out = _refine([CLIP], [{"n": 1, "first": 0, "last": 4}], max_len=30)[0]
    assert out["end"] - out["start"] <= 31


def test_only_the_best_clips_are_sent(monkeypatch):
    monkeypatch.setattr(bounds_refine, "TOP_CLIPS", 1)
    low = {"start": 39.9, "end": 46.0, "title": "Б", "score": 10}
    seen = []
    bounds_refine.refine_bounds([low, CLIP], *_talk(), 5, 60, ask=lambda p: seen.append(p) or [])
    assert "КЛІП 1 (8 с)" in seen[0] and "КЛІП 2" not in seen[0]


def _gemini(monkeypatch, *results):
    import ai_selector
    calls = []

    def generate(client, model, *a, **k):
        calls.append((model, k["thinking_level"]))
        r = results[len(calls) - 1]
        if isinstance(r, Exception):
            raise r
        return MagicMock(text=json.dumps(r))

    monkeypatch.setattr(ai_selector, "get_gemini_client", lambda *a, **k: object())
    monkeypatch.setattr(ai_selector, "_exhausted_today", lambda *a: set())
    monkeypatch.setattr(ai_selector, "_generate", generate)
    return calls


def test_a_busy_model_is_asked_again_and_never_replaced_by_a_light_one(monkeypatch):
    calls = _gemini(monkeypatch, RuntimeError("503 UNAVAILABLE"), [])
    assert bounds_refine._ask_strong("p", sleep=lambda s: None) == []
    assert calls == [("gemini-4-helium", "HIGH")] * 2
    calls = _gemini(monkeypatch, *[RuntimeError("503 UNAVAILABLE")] * 9)
    monkeypatch.setattr(bounds_refine.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        bounds_refine._ask_strong("p", sleep=lambda s: None)
    assert len(calls) == bounds_refine.MAX_TRIES


def test_daily_limit_is_remembered_and_not_asked_again(monkeypatch):
    import ai_selector
    calls, gone = _gemini(monkeypatch, *[RuntimeError("429 RESOURCE_EXHAUSTED PerDay")] * 9), set()
    monkeypatch.setattr(ai_selector, "mark_exhausted_today", gone.add)
    monkeypatch.setattr(ai_selector, "_exhausted_today", lambda *a: gone)
    with pytest.raises(RuntimeError):
        bounds_refine._ask_strong("p", sleep=lambda s: None)
    assert len(calls) == 1 and gone == {"gemini-4-helium"}


def test_no_new_try_when_the_time_is_up(monkeypatch):
    calls, now = _gemini(monkeypatch, *[RuntimeError("504 timeout")] * 9), iter([0.0, 0.0, 230.0])
    with pytest.raises(RuntimeError, match="504"):
        bounds_refine._ask_strong("p", clock=lambda: next(now), sleep=lambda s: None)
    assert len(calls) == 1


def test_a_failure_keeps_the_clips():
    def ask(prompt):
        raise RuntimeError("503")
    assert bounds_refine.refine_bounds([CLIP], *_talk(), 5, 60, ask=ask) == [
        {**CLIP, "refined": {"was": [25.9, 34.0], "failed": True}}]


def test_the_choice_is_remembered_after_the_author_moves_the_clip():
    from backend import db
    out = bounds_refine.refine_bounds([CLIP], *_talk(), 5, 60, ask=lambda p: [{"n": 1, "first": 1, "last": 4}])
    db.create_project("ref1", "Т", "v.mp4", 100.0)
    db.save_candidate_clips("ref1", out + [{"start": 60, "end": 80, "title": "Б"}])
    db.update_clip_bounds("ref1", 1, 19.0, 42.0)
    a, b = db.get_candidate_clips("ref1")
    assert a["refined"] == {"was": [25.9, 34.0], "now": [19.88, pytest.approx(41.9, abs=0.1)]} and b["refined"] == {}


def test_stats_count_kept_and_moved_edges(tmp_path):
    from scripts.bounds_stats import collect
    clip = lambda s, e, status="", refined=None: {  # noqa: E731
        "project_id": "p", "start_sec": s, "end_sec": e, "review_status": status, "refined": refined or {}, "kind": ""}
    r = collect([
        clip(10, 40, "keep", {"was": [15, 30], "now": [10, 40]}),   # both moved edges accepted
        clip(15, 40, "done", {"was": [15, 30], "now": [10, 40]}),   # start put back, end accepted
        clip(5, 30, "drop", {"was": [5, 30], "now": [5, 30]}),
        clip(50, 70, "keep", {"was": [50, 70], "failed": True}),
        clip(80, 99, "drop"),
    ])
    assert (r["asked"], r["failed"], r["videos"]) == (3, 1, 1)
    assert r["taken"] == {"refined": [2, 3], "other": [1, 2]}
    assert r["edges"] == {"accepted": 3, "back": 1, "elsewhere": 0}
    assert r["closer"] == {"now": 3, "was": 1, "same": 0}


@pytest.mark.parametrize("on,is_talk,is_stream,asked", [
    (False, True, False, False), (True, True, False, True), (True, False, False, False), (True, True, True, False)])
def test_analysis_refines_only_interviews_and_only_when_switched_on(monkeypatch, on, is_talk, is_stream, asked):
    from backend import job_runner as jr
    clips = [{"start": 5.0, "end": 25.0, "title": "А", "score": 50}]
    monkeypatch.setattr(jr, "_find_webcam_once", lambda *a: is_stream)
    monkeypatch.setattr(jr, "_reaction_hints", lambda *a: {})
    monkeypatch.setattr(jr, "analyze_and_find_clips", lambda **k: [dict(c) for c in clips])
    monkeypatch.setattr(jr, "refine_clips", lambda c, *a, **k: c)
    monkeypatch.setattr(jr, "_fill_gaps", lambda c, *a, **k: c)
    monkeypatch.setattr(jr, "mark_unclear", lambda c, *a: c)
    monkeypatch.setattr(jr, "refine_bounds", lambda c, *a: [{**x, "end": 30.0} for x in c])
    monkeypatch.setattr(jr.app_config.gemini, "refine_bounds", on)
    out = jr.find_clips_for("p", {"source_path": "v.mp4", "duration": 100.0}, [], [], "uk", 1, FilterMode.VIRAL_HOOKS, is_talk=is_talk)
    assert out[0]["end"] == (30.0 if asked else 25.0)


def test_switch_is_off_by_default_and_saved_from_the_settings_screen():
    from backend.settings_routes import _EDITABLE_SETTINGS
    from config_schema import GeminiConfig
    assert GeminiConfig().refine_bounds is False and "refine_bounds" in _EDITABLE_SETTINGS["gemini"]
