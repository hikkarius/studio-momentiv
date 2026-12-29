"""A used-up daily limit, a per-minute one and a slow Google are three different things: each has its own words."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import ai_selector
import ban_risk
import config_loader
import subtitle_cleaner
import title_ideas
import translation
from backend import db, server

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


# ─── The remembered daily limit ───────────────────────────────────────────────

def test_a_new_key_does_not_inherit_the_limit_of_the_old_one(monkeypatch, tmp_path):
    monkeypatch.setattr(config_loader, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("GEMINI_API_KEY", "a" * 39)
    ai_selector.mark_exhausted_today("m1")
    ai_selector._save_no_thinking("m2")
    config_loader.save_gemini_api_key("a" * 39)
    assert ai_selector._exhausted_today() == {"m1"}  # the same key saved again: the limit is still used up
    config_loader.save_gemini_api_key("b" * 39)
    assert ai_selector._exhausted_today() == set() and ai_selector._load_no_thinking() == {"m2"}


def test_try_now_really_asks_google(monkeypatch):
    client = TestClient(server.app)
    ai_selector.mark_exhausted_today("m1")
    assert client.post("/api/queue/nope/resume").status_code == 409
    assert ai_selector._exhausted_today() == {"m1"}
    db.add_queue_item("q1", source_url="https://youtu.be/x", title="x")
    db.pause_queue_item("q1", 9e9, True, "ліміт")
    assert client.post("/api/queue/q1/resume").status_code == 200
    assert ai_selector._exhausted_today() == set()
    ai_selector.mark_exhausted_today("m1")
    db.update_queue_item("q1", status="failed", error="ліміт")
    assert client.post("/api/queue/q1/retry").status_code == 200
    assert ai_selector._exhausted_today() == set()
