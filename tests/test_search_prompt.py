"""The search prompt: one hook rule, the punchline, laughter of the crowd, a mixed video."""
import json

import ai_selector
import reactions
from ai_selector import extend_to_payoff
from constants import FILTER_INSTRUCTIONS, FilterMode


class _Resp:
    def __init__(self, text):
        self.text = text


def _prompt(monkeypatch, segments=None, **kw):
    seen = {}

    def generate(client, model, prompt, schema, temperature):
        seen["prompt"] = prompt
        return _Resp(json.dumps([{"start": 0, "end": 20, "title": "T", "category": "content", "hook": 5, "emotion": 5, "standalone": 5,
                                  "value": 5, "reason": "r", "hook_text": "h", "caption": "c", "hashtags": []}]))
    monkeypatch.setattr(ai_selector, "_generate", generate)
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m"])
    clips = ai_selector.analyze_and_find_clips(client=object(), segments=segments or [{"start": 0.0, "end": 30.0, "text": "Привіт"}],
                                               count=1, **kw)
    assert clips[0]["start"] == 0  # an answer without payoff_end is fine
    return seen["prompt"]


def test_one_hook_rule_everywhere(monkeypatch):
    p = _prompt(monkeypatch)
    assert "хук у перші 3 секунди" in p and "перші 3 секунди змушують" in p
    assert "1-3 секунди" not in p and "3-5 секунд" not in p
    assert "перші 3 секунди" in FILTER_INSTRUCTIONS[FilterMode.VIRAL_HOOKS]


def test_clip_runs_on_to_its_punchline():
    clips = [{"start": 10, "end": 30, "payoff_end": 33.5},   # cut before the punchline
             {"start": 10, "end": 30, "payoff_end": 28},     # already inside
             {"start": 10, "end": 30, "payoff_end": 69.6},   # a second of air does not fit into max_len
             {"start": 10, "end": 30, "payoff_end": 95},     # out of reach: another moment, not this clip's end
             {"start": 10, "end": 30}, {"start": 10, "end": 30, "payoff_end": None}]
    assert [c["end"] for c in extend_to_payoff(clips, 60)] == [34.5, 30, 70, 30, 30, 30]
    assert clips[0]["end"] == 30  # the answer itself is not changed


def test_mixed_video_asks_for_the_second_kind_too(monkeypatch):
    assert "трапляється й інше: гумор" in _prompt(monkeypatch, also="гумор")
    assert "трапляється й інше" not in _prompt(monkeypatch)
    segs = [{"start": 0, "end": 5, "text": "a"}]
    key = lambda *also: ai_selector.window_key(segs, 1, 15, 60, "Comedy", "uk", None, *also)
    assert key() == key("") != key("гумор")  # an unfinished analysis is not mixed with another request


def test_laughter_is_loud_but_wordless():
    levels = [-20.0] * 60
    levels[40] = -45.0                                   # silence
    words = [{"start": s + 0.1, "end": s + 0.9, "word": "x"} for s in range(60) if s not in (20, 21, 40, 50)]
    words.append({"start": 49.5, "end": 51.0, "word": "x"})  # a word covers half of second 50
    assert [t for t, _ in reactions.laugh_moments(levels, words)] == [20.0]


def test_laugh_mark_follows_the_joke_and_is_explained(monkeypatch):
    segs = [{"start": 0.0, "end": 19.0, "text": "Жарт"}, {"start": 25.0, "end": 30.0, "text": "Далі"}]
    marked, n = reactions.mark_segments(segs, laughs=[(20.0, 0.0), (21.0, 0.0)])
    assert n == 1 and marked[0]["text"] == "Жарт [реакція: сміх або оплески залу]" and marked[1]["text"] == "Далі"
    p = _prompt(monkeypatch, segments=marked)
    assert "зал сміявся або аплодував" in p and "запис стріму" not in p
    loud, _ = reactions.mark_segments(segs, loud=[(20.0, 10.0)])
    assert "запис стріму" in _prompt(monkeypatch, segments=loud)
