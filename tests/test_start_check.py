"""start_check.py — «Без початку незрозуміло»: which clips get the label, and that a failure changes nothing."""
from unittest.mock import MagicMock

import pytest

import start_check
from constants import FilterMode


def _talk():
    lines = [(0.0, "Розкажи про свою роботу."), (20.0, "Коли ти зрозумів, що гроші не головне?"),
             (26.0, "Ну, десь після другого інфаркту."), (31.0, "Я лежав у лікарні й думав про друзів."),
             (70.0, "А тепер про музику.")]
    words, segments = [], []
    for s, text in lines:
        parts = text.split()
        words += [{"start": s + k * 0.4, "end": s + k * 0.4 + 0.35, "word": w} for k, w in enumerate(parts)]
        segments.append({"start": s, "end": s + len(parts) * 0.4, "text": text})
    return words, segments


CLIP = {"start": 25.9, "end": 45.0, "title": "Лікарня"}


def test_prompt_shows_the_talk_before_the_clip_apart_from_the_clip():
    phrases = start_check.split_phrases(*_talk())
    prompt = start_check.build_prompt([CLIP], phrases)
    assert " [1] Коли ти зрозумів, що гроші не головне?" in prompt
    assert "*[2] Ну, десь після другого інфаркту." in prompt
    assert "*[3]" in prompt and "музику" not in prompt  # nothing after the clip


def test_unclear_clip_gets_the_reason_and_the_earlier_start():
    ask = lambda prompt: [{"n": 1, "lost": 2, "missing": "не чути питання ведучого.", "first": 1}]
    out = start_check.mark_unclear([CLIP], *_talk(), ask=ask)
    assert out[0]["unclear"] == {"missing": "не чути питання ведучого", "at": 25.9, "start": 19.88}
    assert (out[0]["start"], out[0]["end"]) == (25.9, 45.0)  # the studio never moves the bounds itself


@pytest.mark.parametrize("answer", [
    [{"n": 1, "lost": 1, "missing": "", "first": 1}],   # clears up by itself
    [{"n": 7, "lost": 3, "missing": "х", "first": 0}],  # no such clip
    [{"n": "?"}], {"oops": 1}, None,
])
def test_clear_clip_or_nonsense_answer_gives_no_label(answer):
    assert start_check.mark_unclear([CLIP], *_talk(), ask=lambda p: answer) == [CLIP]


@pytest.mark.parametrize("first", [2, 3, 99, -1])
def test_label_without_button_when_the_phrase_is_not_earlier(first):
    out = start_check.mark_unclear([CLIP], *_talk(), ask=lambda p: [{"n": 1, "lost": 3, "missing": "хто він", "first": first}])
    assert out[0]["unclear"] == {"missing": "хто він", "at": 25.9}


def test_far_away_start_is_not_offered():
    out = start_check.mark_unclear([{**CLIP, "start": 30.9}], *_talk(),
                                   ask=lambda p: [{"n": 1, "lost": 2, "missing": "тема", "first": 0}])
    assert "start" not in out[0]["unclear"]


def test_failed_batch_keeps_its_clips_and_the_order(monkeypatch):
    monkeypatch.setattr(start_check, "BATCH", 1)
    late, early = {**CLIP, "start": 30.9, "title": "пізній"}, CLIP

    def ask(prompt):
        if "*[2]" in prompt:
            raise RuntimeError("503")
        return [{"n": 1, "lost": 2, "missing": "хто", "first": 1}]
    out = start_check.mark_unclear([late, early], *_talk(), ask=ask)
    assert [c["title"] for c in out] == ["пізній", "Лікарня"]
    assert "missing" in out[0]["unclear"] and out[1]["unclear"] == {"skipped": 25.9}


def test_request_asks_for_high_thinking(monkeypatch):
    import ai_selector
    seen = {}
    monkeypatch.setattr(ai_selector, "get_gemini_client", lambda: MagicMock())
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1"])

    def generate(client, model, prompt, schema, temperature, **kw):
        seen.update(kw)
        return MagicMock(text='[{"n": 1, "lost": 2, "missing": "хто", "first": 1}]')
    monkeypatch.setattr(ai_selector, "_generate", generate)
    assert start_check.mark_unclear([CLIP], *_talk())[0]["unclear"]["missing"] == "хто"
    assert seen["thinking_level"] == "HIGH"


def test_label_is_saved_with_the_clip():
    from backend import db
    db.create_project("unclear1", "Т", "v.mp4", 100.0)
    note = {"missing": "не чути питання", "at": 25.9, "start": 19.9}
    db.save_candidate_clips("unclear1", [{**CLIP, "unclear": note}, {"start": 50, "end": 70, "title": "Б"}])
    assert [c["unclear"] for c in db.get_candidate_clips("unclear1")] == [note, {}]


@pytest.mark.parametrize("mode,picked,on,checked", [
    ("Auto", FilterMode.VIRAL_HOOKS, True, True),
    ("Auto", FilterMode.SHOW_ROUND, True, False),
    ("Viral Hooks", FilterMode.VIRAL_HOOKS, True, True),
    ("Viral Hooks", FilterMode.EXPOSE, True, False),   # chosen by hand, but the video is a prank show
    ("Comedy", FilterMode.VIRAL_HOOKS, True, False),
    ("Auto", FilterMode.VIRAL_HOOKS, False, False),
])
def test_only_ordinary_talks_are_checked(monkeypatch, mode, picked, on, checked):
    from backend import job_runner
    from format_detect import Pick
    monkeypatch.setattr(job_runner, "pick_mode", lambda *a, **k: Pick(picked))
    monkeypatch.setattr(job_runner.app_config.gemini, "check_start", on)
    assert job_runner.is_ordinary_talk(mode, job_runner.resolve_filter_mode(mode) if mode != "Auto" else picked,
                                        [], 600.0) is checked


@pytest.mark.parametrize("is_talk,is_stream,labelled", [(True, False, True), (False, False, False), (True, True, False)])
def test_analysis_keeps_scores_and_adds_labels(monkeypatch, is_talk, is_stream, labelled):
    """The check runs next to the re-ranking pass: both results must end up on the same clip."""
    from backend import job_runner as jr
    clips = [{"start": 5.0, "end": 25.0, "title": "А", "score": 50}, {"start": 30.0, "end": 55.0, "title": "Б", "score": 60}]
    monkeypatch.setattr(jr, "_find_webcam_once", lambda *a: is_stream)
    monkeypatch.setattr(jr, "_reaction_hints", lambda *a: {})
    monkeypatch.setattr(jr, "analyze_and_find_clips", lambda **k: [dict(c) for c in clips])
    monkeypatch.setattr(jr, "refine_clips", lambda c, *a, **k: c)
    monkeypatch.setattr(jr, "_fill_gaps", lambda c, *a, **k: c)
    monkeypatch.setattr(jr, "rerank_clips", lambda c, **k: [{**x, "score": 90 - i} for i, x in enumerate(c)])
    monkeypatch.setattr(jr, "mark_unclear", lambda c, *a: [c[0], {**c[1], "unclear": {"at": 30.0, "missing": "хто"}}])
    monkeypatch.setattr(jr.app_config.gemini, "rerank", True)
    out = jr.find_clips_for("p", {"source_path": "v.mp4", "duration": 100.0}, [], [], "uk", 2, FilterMode.VIRAL_HOOKS, is_talk=is_talk)
    assert [c["score"] for c in out] == [90, 89]
    assert [("unclear" in c) for c in out] == [False, labelled]


def test_found_start_stays_when_the_author_moves_the_start():
    from backend import db
    db.create_project("found1", "Т", "v.mp4", 100.0)
    db.save_candidate_clips("found1", [{**CLIP, "end": 60.0}])
    db.update_clip_bounds("found1", 1, 20.0, 60.0)
    c = db.get_candidate_clips("found1")[0]
    assert (c["start_sec"], c["found_start_sec"]) == (20.0, 25.9)
    pieces = db.split_clip("found1", 1, [40.0])
    assert [p["found_start_sec"] for p in pieces] == [25.9, None]  # the second piece was not found by the AI


def test_clips_gemini_did_not_answer_about_say_so():
    def ask(prompt):
        raise RuntimeError("503 UNAVAILABLE")
    out = start_check.mark_unclear([CLIP], *_talk(), ask=ask)
    assert out == [{**CLIP, "unclear": {"skipped": 25.9}}]  # neither «unclear» nor silently fine


@pytest.mark.parametrize("errors, asked, note", [
    (["503 UNAVAILABLE"], 2, "missing"), (["503 UNAVAILABLE"] * 2, 2, "skipped"),
    (["429 RESOURCE_EXHAUSTED"], 1, "skipped"), (["400 bad request"], 1, "skipped")])
def test_only_an_overloaded_gemini_is_asked_once_more(monkeypatch, errors, asked, note):
    monkeypatch.setattr(start_check, "RETRY_AFTER_SEC", 0)
    calls = []

    def ask(prompt):
        calls.append(prompt)
        if len(calls) <= len(errors):
            raise RuntimeError(errors[len(calls) - 1])
        return [{"n": 1, "lost": 2, "missing": "питання", "first": 1}]

    out = start_check.mark_unclear([CLIP], *_talk(), ask=ask)
    assert len(calls) == asked and note in out[0]["unclear"]
