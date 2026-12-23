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
    assert "unclear" in out[0] and "unclear" not in out[1]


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
    assert job_runner.wants_start_check(mode, job_runner.resolve_filter_mode(mode) if mode != "Auto" else picked,
                                        [], 600.0) is checked
