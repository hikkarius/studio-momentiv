"""The search prompt: one hook rule, the punchline."""
import json

import ai_selector
from ai_selector import extend_to_payoff
from constants import FILTER_INSTRUCTIONS, FilterMode


class _Resp:
    def __init__(self, text):
        self.text = text


def _prompt(monkeypatch):
    seen = {}

    def generate(client, model, prompt, schema, temperature):
        seen["prompt"] = prompt
        return _Resp(json.dumps([{"start": 0, "end": 20, "title": "T", "category": "content", "hook": 5, "emotion": 5, "standalone": 5,
                                  "value": 5, "reason": "r", "hook_text": "h", "caption": "c", "hashtags": []}]))
    monkeypatch.setattr(ai_selector, "_generate", generate)
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m"])
    clips = ai_selector.analyze_and_find_clips(client=object(), segments=[{"start": 0.0, "end": 30.0, "text": "Привіт"}],
                                               count=1)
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
