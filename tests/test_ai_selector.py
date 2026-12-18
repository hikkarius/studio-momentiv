"""
tests/test_ai_selector.py — Unit tests for AI clip selection, context protection, and chunking (R-6).
"""
from unittest.mock import MagicMock, patch

import pytest
from ai_selector import (
    _MAX_TRANSCRIPT_CHARS,
    GeminiUnavailableError,
    _parse_clips_json,
    analyze_and_find_clips,
    validate_clips,
)
from config_loader import CANDIDATE_MODELS


def test_parse_clips_json_fences():
    text = '```json\n[{"start": 10.0, "end": 30.0, "title": "TEST", "score": 90}]\n```'
    clips = _parse_clips_json(text)
    assert len(clips) == 1
    assert clips[0]["title"] == "TEST"


def test_parse_clips_json_wrapped_dict():
    text = '{"highlights": [{"start": 5.0, "end": 25.0, "title": "WRAP", "score": 85}]}'
    clips = _parse_clips_json(text)
    assert len(clips) == 1
    assert clips[0]["title"] == "WRAP"


def test_parse_clips_json_invalid_raises():
    with pytest.raises(RuntimeError):
        _parse_clips_json("This is not JSON at all")


def test_empty_segments_returns_empty_list():
    assert analyze_and_find_clips(client=MagicMock(), segments=[]) == []


def test_large_transcript_smart_chunking():
    """Simulates a 3-hour video with >100,000 characters of transcript."""
    # Create segments that exceed _MAX_TRANSCRIPT_CHARS
    sample_text = "Це довгий текст транскрипції, який повторюється для симуляції великого відеоподкасту. " * 5
    segments = [
        {"start": i * 30, "end": (i + 1) * 30, "text": f"{sample_text} Segment #{i}"}
        for i in range(300)
    ]

    mock_client = MagicMock()
    mock_resp = MagicMock()
    # Mock model response returning 2 clips per window
    mock_resp.text = '[{"start": 10.0, "end": 35.0, "title": "CLIP A", "score": 95}, {"start": 50.0, "end": 80.0, "title": "CLIP B", "score": 80}]'
    mock_client.models.generate_content.return_value = mock_resp

    clips = analyze_and_find_clips(
        client=mock_client,
        segments=segments,
        count=3,
    )

    # Must call generate_content more than once (proving chunking across multiple windows)
    assert mock_client.models.generate_content.call_count >= 2
    # Must return exactly the requested count
    assert len(clips) == 3


@pytest.fixture
def no_sleep(monkeypatch):
    """Records retry back-off pauses instead of really sleeping."""
    sleeps: list[float] = []
    monkeypatch.setattr("ai_selector.time.sleep", lambda s: sleeps.append(s))
    return sleeps


def _resp(text):
    r = MagicMock()
    r.text = text
    return r


def test_all_models_503_raises_gemini_unavailable_without_fake_clips(no_sleep):
    segments = [
        {"start": 0.0, "end": 15.0, "text": "Вступна частина відео"},
        {"start": 15.0, "end": 35.0, "text": "Головна ідея та інсайти"},
        {"start": 35.0, "end": 55.0, "text": "Висновки та підсумки"},
    ]
    mock_client = MagicMock()
    # Simulate all Gemini models throwing high demand 503 errors
    mock_client.models.generate_content.side_effect = Exception("503 UNAVAILABLE - High demand")

    with pytest.raises(GeminiUnavailableError) as exc:
        analyze_and_find_clips(
            client=mock_client,
            segments=segments,
            count=2,
            min_len=15,
            max_len=30,
        )
    assert "перевантажений" in str(exc.value)
    # at most 4 requests per window (the models in turn, a pause when the list starts over) and no second
    # round when Google answered nothing at all (the fallback model is for the stories search only)
    from ai_selector import MAX_ATTEMPTS_PER_WINDOW
    assert mock_client.models.generate_content.call_count == MAX_ATTEMPTS_PER_WINDOW
    assert no_sleep == [5.0] * (MAX_ATTEMPTS_PER_WINDOW // len(CANDIDATE_MODELS) - 1)


def test_recovers_on_second_pass(no_sleep):
    segments = [{"start": 0.0, "end": 60.0, "text": "Текст"}]
    mock_client = MagicMock()
    n_models = len(CANDIDATE_MODELS)
    good = _resp('[{"start": 5.0, "end": 35.0, "title": "ОК", "score": 90}]')
    mock_client.models.generate_content.side_effect = (
        [Exception("503 UNAVAILABLE")] * n_models + [good]
    )

    clips = analyze_and_find_clips(client=mock_client, segments=segments, count=1)
    assert len(clips) == 1
    assert clips[0]["title"] == "ОК"
    assert no_sleep == [5.0]


def test_json_parse_failure_tries_next_model(no_sleep):
    segments = [{"start": 0.0, "end": 60.0, "text": "Текст"}]
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        _resp("це не JSON"),
        _resp('[{"start": 1.0, "end": 30.0, "title": "ДРУГА МОДЕЛЬ", "score": 80}]'),
    ]
    clips = analyze_and_find_clips(client=mock_client, segments=segments, count=1)
    assert clips[0]["title"] == "ДРУГА МОДЕЛЬ"
    assert mock_client.models.generate_content.call_count == 2
    assert no_sleep == []


def _long_segments():
    sample_text = "Це довгий текст транскрипції для симуляції великого подкасту. " * 6
    return [
        {"start": i * 30, "end": (i + 1) * 30, "text": f"{sample_text} #{i}"}
        for i in range(300)
    ]


def test_chunked_keeps_clips_from_successful_windows(monkeypatch):
    import ai_selector

    calls = {"n": 0}

    def fake_window(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise GeminiUnavailableError("down")
        start = float(kwargs["segments"][0]["start"])
        return [{"start": start, "end": start + 30, "title": f"W{calls['n']}", "score": 90}]

    monkeypatch.setattr(ai_selector, "_call_gemini_single_window", fake_window)
    clips = analyze_and_find_clips(client=MagicMock(), segments=_long_segments(), count=3)
    assert calls["n"] >= 2
    assert len(clips) >= 1
    assert all(c["title"] != "W1" for c in clips)


def test_chunked_all_windows_fail_reraises(monkeypatch):
    import ai_selector

    def fake_window(**kwargs):
        raise GeminiUnavailableError(ai_selector.GEMINI_UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(ai_selector, "_call_gemini_single_window", fake_window)
    with pytest.raises(GeminiUnavailableError):
        analyze_and_find_clips(client=MagicMock(), segments=_long_segments(), count=3)


def test_heuristic_fallback_removed():
    import ai_selector
    assert not hasattr(ai_selector, "_fallback_heuristic_clips")


def test_prompt_contains_length_bounds_and_viral_instruction():
    segments = [{"start": 0.0, "end": 90.0, "text": "Історія"}]
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _resp('[{"start": 0.0, "end": 30.0, "title": "T", "score": 90}]')
    analyze_and_find_clips(client=mock_client, segments=segments, count=1, min_len=15, max_len=60)
    prompt = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert "від 15 до 60 секунд" in prompt
    assert "НАЙВІРУСНІШІ" in prompt
    assert "САМОДОСТАТНІМ" in prompt


def test_validate_clips_enforces_bounds_with_tolerance():
    clips = [
        {"start": 0.0, "end": 10.0, "title": "TOO SHORT"},     # 10s < 15-3 → dropped
        {"start": 20.0, "end": 33.0, "title": "SHORT OK"},     # 13s within tolerance → kept
        {"start": 40.0, "end": 140.0, "title": "TOO LONG"},    # 100s → trimmed to 60s
        {"start": 150.0, "end": 212.0, "title": "LONG OK"},    # 62s within tolerance → kept
    ]
    result = validate_clips(clips, 300.0, min_len=15, max_len=60)
    titles = [c["title"] for c in result]
    assert titles == ["SHORT OK", "TOO LONG", "LONG OK"]
    trimmed = result[1]
    assert trimmed["end"] - trimmed["start"] == pytest.approx(60.0)
    assert result[2]["end"] - result[2]["start"] == pytest.approx(62.0)


def test_filter_mode_alias_resolves_to_exact_instruction():
    """BUG-02: English UI filter aliases must resolve to exact Ukrainian FILTER_INSTRUCTIONS."""
    from constants import FILTER_INSTRUCTIONS, FilterMode

    segments = [{"start": 0.0, "end": 30.0, "text": "Історія про великий успіх"}]
    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.text = '[{"start": 0.0, "end": 25.0, "title": "ІСТОРІЯ", "score": 91}]'
    mock_client.models.generate_content.return_value = mock_resp

    analyze_and_find_clips(
        client=mock_client,
        segments=segments,
        count=1,
        filter_mode="Storytelling",
    )
    prompt_sent = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert FILTER_INSTRUCTIONS[FilterMode.STORYTELLING] in prompt_sent

    analyze_and_find_clips(
        client=mock_client,
        segments=segments,
        count=1,
        filter_mode="Actionable Advice",
    )
    prompt_sent_2 = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert FILTER_INSTRUCTIONS[FilterMode.ACTIONABLE_ADVICE] in prompt_sent_2



def test_rerank_blends_comparative_scores():
    from ai_selector import rerank_clips
    clips = [
        {"start": 0, "end": 20, "title": "A", "score": 60, "hook_text": "a", "reason": "r"},
        {"start": 30, "end": 50, "title": "B", "score": 60, "hook_text": "b", "reason": "r"},
    ]
    client = MagicMock()
    client.models.generate_content.return_value = _resp('[{"n": 1, "score": 100}, {"n": 2, "score": 20}]')
    out = rerank_clips(clips, client=client)
    assert out[0]["score"] == 80 and out[1]["score"] == 40


def test_rerank_failure_keeps_original_scores():
    from ai_selector import rerank_clips
    clips = [{"start": 0, "end": 20, "title": "A", "score": 70}, {"start": 30, "end": 50, "title": "B", "score": 65}]
    client = MagicMock()
    client.models.generate_content.side_effect = RuntimeError("503 UNAVAILABLE")
    out = rerank_clips(clips, client=client)
    assert [c["score"] for c in out] == [70, 65]


_SEGMENTS = [
    {"start": 0.0, "end": 15.0, "text": "Вступна частина відео"},
    {"start": 15.0, "end": 35.0, "text": "Головна ідея та інсайти"},
    {"start": 35.0, "end": 55.0, "text": "Висновки та підсумки"},
]


def test_free_key_quota_gets_its_own_message(no_sleep):
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = Exception(
        "429 RESOURCE_EXHAUSTED. You exceeded your current quota")
    with pytest.raises(GeminiUnavailableError) as exc:
        analyze_and_find_clips(client=mock_client, segments=_SEGMENTS, count=2, min_len=15, max_len=30)
    assert "Ліміт безкоштовного ключа" in str(exc.value)


def test_wrong_key_fails_fast_with_settings_hint(no_sleep):
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = Exception(
        "400 INVALID_ARGUMENT API key not valid. Please pass a valid API key. API_KEY_INVALID")
    with pytest.raises(GeminiUnavailableError) as exc:
        analyze_and_find_clips(client=mock_client, segments=_SEGMENTS, count=2, min_len=15, max_len=30)
    assert "Налаштування" in str(exc.value)
    assert no_sleep == []  # no pointless 25 s of retries for a wrong key


def test_mixed_errors_fall_back_to_overloaded_message(no_sleep):
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        Exception("429 RESOURCE_EXHAUSTED") if i % 2 else Exception("503 UNAVAILABLE") for i in range(40)
    ]
    with pytest.raises(GeminiUnavailableError) as exc:
        analyze_and_find_clips(client=mock_client, segments=_SEGMENTS, count=2, min_len=15, max_len=30)
    assert "перевантажений" in str(exc.value)


def test_gemini_calls_request_schema_json():
    """Both Gemini calls ask for schema-checked JSON, so a broken answer can't slip through."""
    from ai_selector import _CLIPS_SCHEMA, _RERANK_SCHEMA, rerank_clips

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _resp(
        '[{"start": 5.0, "end": 35.0, "title": "ОК", "score": 90}]'
    )
    analyze_and_find_clips(client=mock_client, segments=[{"start": 0.0, "end": 60.0, "text": "Т"}], count=1)
    cfg = mock_client.models.generate_content.call_args.kwargs["config"]
    assert cfg.response_mime_type == "application/json"
    assert cfg.response_json_schema == _CLIPS_SCHEMA
    assert cfg.automatic_function_calling.disable is True

    mock_client.models.generate_content.return_value = _resp('[{"n": 1, "score": 90}, {"n": 2, "score": 40}]')
    rerank_clips([{"start": 0, "end": 20, "score": 60}, {"start": 30, "end": 50, "score": 60}], client=mock_client)
    assert mock_client.models.generate_content.call_args.kwargs["config"].response_json_schema == _RERANK_SCHEMA


def test_default_models_have_no_dead_alias():
    """gemini-flash-lite-latest answers 404 on API v1 (SDK >= 3), so it only wastes a try."""
    from config_schema import GeminiConfig

    assert "gemini-flash-lite-latest" not in GeminiConfig().candidate_models
    assert "gemini-flash-lite-latest" not in CANDIDATE_MODELS


def test_gemini_timeout_is_long_enough():
    """45 s cut long transcript windows with 504 DEADLINE_EXCEEDED."""
    import state

    assert state.GEMINI_TIMEOUT_MS >= 90_000


def test_rerank_reads_the_whole_clip_text_when_given():
    from ai_selector import rerank_clips
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _resp('[{"n": 1, "score": 40}, {"n": 2, "score": 90}]')
    clips = [{"start": 0, "end": 20, "title": "A", "score": 70, "hook_text": "раз", "full_text": "А ти знаєш, чому так? Бо так."},
             {"start": 30, "end": 50, "title": "B", "score": 70, "hook_text": "два", "full_text": "Ну і от, далі було."}]
    out = rerank_clips(clips, client=mock_client)
    prompt = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert "А ти знаєш, чому так? Бо так." in prompt and "ЦІЛУ думку" in prompt
    assert out[1]["score"] > out[0]["score"]


def test_clip_text_takes_only_words_inside_the_clip():
    from clip_refiner import clip_text
    words = [{"start": 0.0, "end": 0.4, "word": "до"}, {"start": 1.0, "end": 1.4, "word": "в"},
             {"start": 1.5, "end": 1.9, "word": "кліпі"}, {"start": 3.0, "end": 3.4, "word": "після"}]
    assert clip_text({"start": 1.0, "end": 2.5}, words) == "в кліпі"


def test_rerank_shows_the_authors_taste_examples():
    from ai_selector import rerank_clips
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _resp('[{"n": 1, "score": 40}, {"n": 2, "score": 90}]')
    clips = [{"start": 0, "end": 20, "title": "A", "score": 70}, {"start": 30, "end": 50, "title": "B", "score": 70}]
    rerank_clips(clips, client=mock_client, taste={"taken": ["Хто насправді має гроші?"], "dropped": ["Дякуємо всім"]})
    prompt = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert "ВЗЯВ" in prompt and "Хто насправді має гроші?" in prompt and "Дякуємо всім" in prompt


def test_rerank_asks_the_given_stronger_models_first():
    from ai_selector import rerank_clips
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _resp('[{"n": 1, "score": 40}, {"n": 2, "score": 90}]')
    clips = [{"start": 0, "end": 20, "title": "A", "score": 70}, {"start": 30, "end": 50, "title": "B", "score": 70}]
    rerank_clips(clips, client=mock_client, models=["gemini-strong-test"])
    assert mock_client.models.generate_content.call_args.kwargs["model"] == "gemini-strong-test"


def test_spanish_analysis_prompt_asks_for_hook_titles_not_caps_labels():
    import ai_selector
    assert ai_selector.is_spanish("es") and ai_selector.is_spanish("es-MX") and not ai_selector.is_spanish("uk")
    assert "КАПСЛОКОМ" not in ai_selector.SPANISH_TITLE_RULE and "БЕЗ КАПСЛОКА" in ai_selector.SPANISH_TITLE_RULE
    assert "КАПСЛОКОМ" in ai_selector.DEFAULT_TITLE_RULE


def test_auto_count_is_one_per_40_s_with_longer_clips(monkeypatch):
    from backend import job_runner
    monkeypatch.setattr(job_runner.app_config.clips, "longer_auto", False)
    assert job_runner.auto_clips_count(1200) == 48
    monkeypatch.setattr(job_runner.app_config.clips, "longer_auto", True)
    assert job_runner.auto_clips_count(1200) == 30


# ─── Re-ranking never holds the analysis for minutes (audit step 2) ─────────

_TWO = [{"start": 0, "end": 20, "title": "A", "score": 70}, {"start": 30, "end": 50, "title": "B", "score": 70}]
_GOOD = '[{"n": 1, "score": 40}, {"n": 2, "score": 90}]'


def test_rerank_requests_have_their_own_short_timeout():
    import ai_selector
    client = MagicMock()
    client.models.generate_content.return_value = _resp(_GOOD)
    ai_selector.rerank_clips([dict(c) for c in _TWO], client=client, models=["gemini-strong-test"])
    cfg = client.models.generate_content.call_args.kwargs["config"]
    assert cfg.http_options.timeout == ai_selector.RERANK_REQUEST_TIMEOUT_MS <= 60_000


def test_rerank_skips_a_strong_model_that_was_overloaded_minutes_ago():
    import ai_selector
    asked = []
    client = MagicMock()

    def gen(model, contents, config):
        asked.append(model)
        if model == "gemini-strong-test":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return _resp(_GOOD)

    client.models.generate_content.side_effect = gen
    ai_selector.rerank_clips([dict(c) for c in _TWO], client=client, models=["gemini-strong-test"])
    assert asked == ["gemini-strong-test", ai_selector.CANDIDATE_MODELS[0]]
    asked.clear()
    out = ai_selector.rerank_clips([dict(c) for c in _TWO], client=client, models=["gemini-strong-test"])
    assert asked == [ai_selector.CANDIDATE_MODELS[0]]  # busy one not asked again
    assert [c["score"] for c in out] == [55, 80]


def test_rerank_stops_asking_strong_models_when_out_of_time(monkeypatch):
    import ai_selector
    clock = [1000.0]
    monkeypatch.setattr(ai_selector.time, "monotonic", lambda: clock[0])
    asked = []
    client = MagicMock()

    def gen(model, contents, config):
        asked.append(model)
        if model.startswith("gemini-strong"):
            clock[0] += 60  # each strong model hangs until its timeout
            raise RuntimeError("Read timed out")
        return _resp(_GOOD)

    client.models.generate_content.side_effect = gen
    out = ai_selector.rerank_clips([dict(c) for c in _TWO], client=client,
                                   models=["gemini-strong-1", "gemini-strong-2", "gemini-strong-3"])
    assert asked == ["gemini-strong-1", ai_selector.CANDIDATE_MODELS[0]]
    assert clock[0] - 1000 <= ai_selector.RERANK_STRONG_BUDGET_SEC
    assert [c["score"] for c in out] == [55, 80]


def test_rerank_out_of_time_still_tries_one_fast_model_then_keeps_scores(monkeypatch):
    import ai_selector
    clock = [0.0]
    monkeypatch.setattr(ai_selector.time, "monotonic", lambda: clock[0])
    asked = []
    client = MagicMock()

    def gen(model, contents, config):
        asked.append(model)
        clock[0] += 150
        raise RuntimeError("504 DEADLINE_EXCEEDED")

    client.models.generate_content.side_effect = gen
    out = ai_selector.rerank_clips([dict(c) for c in _TWO], client=client)
    assert asked == [ai_selector.CANDIDATE_MODELS[0]]
    assert [c["score"] for c in out] == [70, 70]


def test_a_model_without_thinking_level_is_remembered_after_restart(monkeypatch):
    import ai_selector
    monkeypatch.setattr(ai_selector.app_config.gemini, "thinking_level", "minimal")
    sent = []
    client = MagicMock()

    def gen(model, contents, config):
        sent.append(config.thinking_config)
        if config.thinking_config is not None:
            raise RuntimeError("400 INVALID_ARGUMENT: thinking_level is not supported")
        return _resp(_GOOD)

    client.models.generate_content.side_effect = gen
    ai_selector.rerank_clips([dict(c) for c in _TWO], client=client, models=["gemini-strong-test"])
    assert len(sent) == 2 and sent[1] is None
    # «restart»: memory gone, the state file stays
    monkeypatch.setattr(ai_selector, "_NO_THINKING_LEVEL", set())
    monkeypatch.setattr(ai_selector, "_no_thinking_loaded", False)
    sent.clear()
    ai_selector.rerank_clips([dict(c) for c in _TWO], client=client, models=["gemini-strong-test"])
    assert sent == [None]
    # the daily-limit notes in the same file still work and keep the thinking note
    ai_selector.mark_exhausted_today("gemini-3.1-flash-lite")
    assert "gemini-3.1-flash-lite" in ai_selector._exhausted_today()
    assert "gemini-strong-test" in ai_selector._load_no_thinking()
    assert "_no_thinking_level" not in ai_selector._exhausted_today()
def test_window_merge_drops_the_weakest_surplus_not_the_latest(monkeypatch):
    """Windows round their quota up, so together they can return more than asked: the surplus must be
    the weakest clips by their ratings, wherever they are, not the clips of the last window."""
    import ai_selector

    def fake_window(**kwargs):
        start = float(kwargs["segments"][0]["start"])
        r = 2 if start < 1.0 else 8  # the first window's only clip is weak, all the others are strong
        return [{"start": start + 5, "end": start + 35, "title": f"at {start:.0f}",
                 "hook": r, "emotion": r, "standalone": r, "value": r}]

    monkeypatch.setattr(ai_selector, "_call_gemini_single_window", fake_window)
    segments = _long_segments()  # 2.5 h: 8 windows of up to 20 min, one clip asked from each
    clips = analyze_and_find_clips(client=MagicMock(), segments=segments, count=7)
    starts = [c["start"] for c in clips]
    assert len(clips) == 7 and starts == sorted(starts)
    assert 5.0 not in starts  # the weak clip of the first window is the one dropped
    assert starts[-1] > 7900  # the last window (from ~2 h 13 min) kept its clip


def test_candidate_score_reads_the_rubric_first():
    import ai_selector
    assert ai_selector._candidate_score({"hook": 10, "emotion": 10, "standalone": 10, "value": 10}) == 100.0
    assert ai_selector._candidate_score({"score": 73}) == 73.0
    assert ai_selector._candidate_score({}) == 0.0
