"""
tests/test_mixed_language.py — «Українська + російська»: the language is chosen per phrase.
The model is mocked: only the smoothing / merging rules and the wiring are checked here.
"""
from unittest.mock import MagicMock, patch

from languages import MIXED_UK_RU, is_supported, language_choices, language_label
import mixed_language as ml
from transcription import load_transcript_cache_for, save_transcript_cache


import pytest


@pytest.fixture(autouse=True)
def _own_cache(tmp_path, monkeypatch):
    from config_loader import CONFIG
    monkeypatch.setitem(CONFIG["cache"], "dir", str(tmp_path / "cache"))
    monkeypatch.setitem(CONFIG["cache"], "enabled", True)


def R(s, e, uk):
    return {"s": s, "e": e, "uk": uk, "ru": 1 - uk}


def test_confident_regions_keep_their_own_language():
    regs = ml.label_regions([R(0, 5, 0.95), R(5.2, 10, 0.05)])
    assert [r["lang"] for r in regs] == ["uk", "ru"]


def test_short_region_takes_the_language_of_the_nearer_neighbour():
    # a 0.5 s «так» detected as Russian between a Ukrainian question and a Russian answer
    regs = ml.label_regions([R(0, 6, 0.97), R(6.2, 6.7, 0.1), R(6.8, 14, 0.03)])
    assert [r["lang"] for r in regs] == ["uk", "ru", "ru"]   # closer to the Russian answer (0.1 s) than to the question (0.2 s)


def test_close_probabilities_do_not_decide():
    regs = ml.label_regions([R(0, 6, 0.99), R(6.1, 12, 0.4), R(12.1, 18, 0.99)])
    assert [r["lang"] for r in regs] == ["uk", "uk", "uk"]


def test_only_one_confident_neighbour_is_enough():
    regs = ml.label_regions([R(0, 0.6, 0.2), R(0.8, 8, 0.02)])
    assert [r["lang"] for r in regs] == ["ru", "ru"]


def test_all_unsure_falls_back_to_the_more_likely_language():
    regs = ml.label_regions([R(0, 1, 0.6), R(1.1, 2, 0.3)])
    assert [r["lang"] for r in regs] == ["uk", "ru"]


def test_merge_joins_same_language_and_respects_the_limit():
    regs = [{"s": 0, "e": 10, "lang": "uk"}, {"s": 10.2, "e": 20, "lang": "uk"}, {"s": 20.2, "e": 35, "lang": "uk"},
            {"s": 35.5, "e": 40, "lang": "ru"}]
    ch = ml.merge_chunks(regs)
    assert [(c["s"], c["e"], c["lang"]) for c in ch] == [(0, 20, "uk"), (20.2, 35, "uk"), (35.5, 40, "ru")]


def test_merge_does_not_bridge_a_long_silence():
    regs = [{"s": 0, "e": 5, "lang": "uk"}, {"s": 9, "e": 12, "lang": "uk"}]
    assert len(ml.merge_chunks(regs)) == 2


def test_two_language_probabilities_ignore_other_languages():
    assert ml._two_language_probs([("en", 0.9), ("uk", 0.06), ("ru", 0.02)]) == (0.75, 0.25)
    assert ml._two_language_probs([("en", 1.0)]) == (0.5, 0.5)


def test_ukrainian_spelling_hint_goes_only_to_ukrainian_chunks():
    base = {"word_timestamps": True, "vad_filter": True, "vad_parameters": {}, "language": "uk-ru", "beam_size": 5}
    uk, ru = ml._kwargs_for("uk", base), ml._kwargs_for("ru", base)
    assert uk["language"] == "uk" and "русизмів" in uk["initial_prompt"]
    assert ru["language"] == "ru" and "initial_prompt" not in ru
    assert "vad_filter" not in uk and uk["beam_size"] == 5


def test_language_is_offered_and_counts_as_supported():
    assert is_supported(MIXED_UK_RU)
    assert MIXED_UK_RU in [c["value"] for c in language_choices()]
    assert "змішана" in language_label(MIXED_UK_RU)


def _word(s, e, w):
    return MagicMock(start=s, end=e, word=w)


def test_sequential_pass_shifts_times_and_uses_each_chunks_language():
    model = MagicMock()
    calls = []

    def fake_transcribe(piece, **kw):
        calls.append(kw["language"])
        seg = MagicMock(end=1.0, words=[_word(0.0, 1.0, " слово ")])
        return iter([seg]), MagicMock()

    model.transcribe.side_effect = fake_transcribe
    chunks = [{"s": 2.0, "e": 4.0, "lang": "uk"}, {"s": 6.0, "e": 9.0, "lang": "ru"}]
    audio = MagicMock()
    audio.__len__ = lambda s: 16000 * 12
    audio.__getitem__ = lambda s, k: b""
    with patch.object(ml, "plan_chunks", return_value=chunks):
        words, _ = ml.mixed_pass(model, audio, {"beam_size": 5}, None, 0)
    assert calls == ["uk", "ru"]
    assert [round(w["start"], 1) for w in words] == [1.8, 5.8]   # chunk start minus the 0.2 s pad


def test_cache_of_mixed_transcript_does_not_serve_plain_ukrainian(tmp_path):
    path = str(tmp_path / "v.mp4")
    (tmp_path / "v.mp4").write_bytes(b"x" * 100)
    save_transcript_cache(path, [{"start": 0, "end": 1, "text": "привет"}], [], "uk", requested=MIXED_UK_RU)
    assert load_transcript_cache_for(path, MIXED_UK_RU) is not None
    assert load_transcript_cache_for(path, "uk") is None
    assert load_transcript_cache_for(path, "auto") is None


def test_loop_of_one_repeated_word_is_found():
    ws = [{"start": i * 0.5, "end": i * 0.5 + 0.4, "word": w} for i, w in enumerate(
        ["Ну", "смотри,", "два", "-два", "-два", "-два", "-два", "-два", "-два.", "Потім"])]
    assert ml.find_loops(ws) == [(1.0, 4.4)]
    assert ml.find_loops(ws[:6]) == []           # four repeats are still speech


def test_looped_chunk_is_recognised_again_with_a_repetition_penalty():
    model = MagicMock()
    seen = {}

    def fake_transcribe(piece, **kw):
        seen.update(kw)
        return iter([MagicMock(end=1.0, words=[_word(0.0, 1.0, " сколько ")])]), MagicMock()

    model.transcribe.side_effect = fake_transcribe
    audio = MagicMock()
    audio.__len__ = lambda s: 16000 * 30
    audio.__getitem__ = lambda s, k: b""
    loop = [{"start": 5 + i * 0.3, "end": 5.2 + i * 0.3, "word": "два"} for i in range(8)]
    out = ml._redo_loops(model, audio, [{"s": 4.0, "e": 12.0, "lang": "ru"}], loop, {"beam_size": 5}, None, "x")
    assert seen["repetition_penalty"] == ml.LOOP_REPETITION_PENALTY and seen["language"] == "ru"
    assert [w["word"] for w in out] == ["сколько"] and out[0]["start"] == 3.8
