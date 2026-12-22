"""
«Авто» reuses a transcript made for a chosen language when the video really sounds like it,
instead of running Whisper on the whole video again.
"""
import json
from unittest.mock import MagicMock

import numpy as np
import pytest

import transcription
from config_loader import CONFIG
from languages import MIXED_UK_RU
from state import app_state
from transcription import cached_for_auto, load_transcript_cache_for, save_transcript_cache

SEGS = [{"start": 0, "end": 1, "text": "hola"}]
WORDS = [{"start": 0, "end": 1, "word": "hola"}]


@pytest.fixture(autouse=True)
def _cache_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setitem(CONFIG["cache"], "dir", str(tmp_path / "cache"))
    monkeypatch.setitem(CONFIG["cache"], "enabled", True)


def _video(tmp_path, requested="es", lang="es"):
    path = tmp_path / "v.mp4"
    path.write_bytes(b"video bytes")
    save_transcript_cache(str(path), SEGS, WORDS, lang, requested=requested)
    return str(path)


def _hears(monkeypatch, found):
    check = MagicMock(return_value=found)
    monkeypatch.setattr(transcription, "_sample_language", check)
    return check


def test_same_language_reuses_text_and_is_remembered(tmp_path, monkeypatch):
    path = _video(tmp_path)
    check = _hears(monkeypatch, ("es", 0.99))
    monkeypatch.setattr(transcription, "transcribe_media", MagicMock(side_effect=AssertionError("Whisper ran")))

    assert transcription.transcribe_video(path, language="auto") == (SEGS, WORDS, "es", True)
    assert transcription.transcribe_video(path, language="auto") == (SEGS, WORDS, "es", True)
    check.assert_called_once()
    assert load_transcript_cache_for(path, "es") is not None
    assert load_transcript_cache_for(path, "uk") is None


@pytest.mark.parametrize("found", [("uk", 0.99), ("es", 0.5), None])
def test_other_language_or_unsure_transcribes_again(tmp_path, monkeypatch, found):
    path = _video(tmp_path)
    _hears(monkeypatch, found)
    assert cached_for_auto(path) is None
    assert load_transcript_cache_for(path, "auto") is None


def test_failed_check_transcribes_again(tmp_path, monkeypatch):
    path = _video(tmp_path)
    monkeypatch.setattr(transcription, "_sample_language", MagicMock(side_effect=RuntimeError("no ffmpeg")))
    assert cached_for_auto(path) is None


def test_mixed_uk_ru_text_never_serves_auto(tmp_path, monkeypatch):
    path = _video(tmp_path, requested=MIXED_UK_RU, lang="uk")
    check = _hears(monkeypatch, ("uk", 0.99))
    assert cached_for_auto(path) is None
    check.assert_not_called()

    # even a stray mark in the file must not let it through
    cache = transcription._cache_path(path)
    cache.write_text(json.dumps(json.loads(cache.read_text(encoding="utf-8")) | {"auto_lang": "uk"}), encoding="utf-8")
    assert load_transcript_cache_for(path, "auto") is None


def test_sample_takes_the_start_of_a_short_video_and_frees_the_model(monkeypatch):
    starts, lengths = [], iter([0, 30 * 16000])
    monkeypatch.setattr(transcription.subprocess, "run", lambda cmd, **kw: starts.append(cmd[cmd.index("-ss") + 1]))
    monkeypatch.setattr("faster_whisper.audio.decode_audio", lambda *a, **kw: np.zeros(next(lengths), np.float32))
    model = MagicMock()
    model.detect_language.return_value = ("es", 0.97, [])
    monkeypatch.setattr(transcription, "get_whisper", lambda: model)
    monkeypatch.setattr(app_state, "_whisper_engine", "faster_whisper")
    busy = app_state._whisper_busy

    assert transcription._sample_language("v.mp4") == ("es", 0.97)
    assert starts == ["120", "0"]
    assert app_state._whisper_busy == busy
    from faster_whisper.vad import VadOptions
    assert isinstance(model.detect_language.call_args.kwargs["vad_parameters"], VadOptions)


def test_old_engine_is_not_asked(monkeypatch):
    monkeypatch.setattr(transcription.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr("faster_whisper.audio.decode_audio", lambda *a, **kw: np.zeros(30 * 16000, np.float32))
    model = MagicMock()
    monkeypatch.setattr(transcription, "get_whisper", lambda: model)
    monkeypatch.setattr(app_state, "_whisper_engine", "openai_whisper")

    assert transcription._sample_language("v.mp4") is None
    model.detect_language.assert_not_called()
