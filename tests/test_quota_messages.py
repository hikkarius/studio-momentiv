"""A used-up daily limit, a per-minute one and a slow Google are three different things: each has its own words."""
from types import SimpleNamespace

import pytest

import ai_selector
import ban_risk
import subtitle_cleaner
import title_ideas
import translation

DAY = "429 RESOURCE_EXHAUSTED. {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}"
MINUTE = "429 RESOURCE_EXHAUSTED. {'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier', 'retryDelay': '27s'}"
SLOW = "504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.'}}"


def _client(errors):
    """Each model answers with its own error."""
    def generate_content(model, **kw):
        raise RuntimeError(errors[model])
    return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))


def _ask(module, client):
    if module is title_ideas:
        return title_ideas.suggest_titles("слова", "НАЗВА", client=client)
    if module is ban_risk:
        return ban_risk.assess("слова", "З", "О", [], "uk", {}, client=client)
    if module is translation:
        return translation.translate_texts(["hola"], "es", "рядки", client)
    return subtitle_cleaner.ask_gemini(b"x", "p", models=["m1", "m2"], client=client)


@pytest.fixture(autouse=True)
def two_models(monkeypatch):
    for m in (title_ideas, ban_risk, translation, ai_selector):
        monkeypatch.setattr(m, "CANDIDATE_MODELS", ["m1", "m2"])
    monkeypatch.setattr(ai_selector, "_RETRY_PASS_DELAYS", (0.0, 0.0))


@pytest.mark.parametrize("module", [title_ideas, ban_risk, translation, subtitle_cleaner])
def test_the_message_names_the_limit(module):
    minute = subtitle_cleaner.MINUTE_MESSAGE if module is subtitle_cleaner else module.QUOTA_MINUTE_MESSAGE
    for errors, message in (({"m1": DAY, "m2": DAY}, module.QUOTA_DAY_MESSAGE),
                            ({"m1": DAY, "m2": MINUTE}, minute), ({"m1": MINUTE, "m2": MINUTE}, minute)):
        with pytest.raises(RuntimeError) as e:
            _ask(module, _client(errors))
        assert str(e.value) == message


def test_a_slow_google_is_not_a_used_up_limit():
    assert ai_selector._gemini_error_kind(SLOW) == "other"
    assert ai_selector._gemini_error_kind(DAY) == ai_selector._gemini_error_kind(MINUTE) == "quota"
    with pytest.raises(title_ideas.TitleIdeasError) as e:
        _ask(title_ideas, _client({"m1": SLOW, "m2": SLOW}))
    assert str(e.value) == title_ideas.BUSY_MESSAGE


def _search(errors):
    segs = [{"start": 0.0, "end": 30.0, "text": "привіт"}]
    ai_selector._call_gemini_single_window(_client(errors), segs, 3, 15, 60, "Viral Hooks", "uk", 30.0)


def test_search_waits_a_minute_when_only_one_model_is_out_for_the_day():
    with pytest.raises(ai_selector.GeminiQuotaError) as e:
        _search({"m1": DAY, "m2": MINUTE})
    assert e.value.daily is False and e.value.retry_after == 27.0


def test_search_says_overloaded_when_google_is_slow():
    with pytest.raises(ai_selector.GeminiUnavailableError) as e:
        _search({"m1": SLOW, "m2": SLOW})
    assert not isinstance(e.value, ai_selector.GeminiQuotaError)
