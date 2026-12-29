"""
transcription.py — Whisper model singleton, audio extraction, caching, and transcription pipeline.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
import time
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Optional

import name_fixer
import pauses
import timings
from config_loader import CONFIG
from languages import AUTO, INITIAL_PROMPTS, MIXED_UK_RU, language_label, vad_parameters
from utils import extract_audio

log = logging.getLogger("shorts_core")

from state import app_state


def get_whisper():
    """Delegates to thread-safe AppState singleton."""
    return app_state.get_whisper()


# ─── Transcript caching ───────────────────────────────────────────────────────

def transcript_cache_dir() -> Path:
    """Folder of the Whisper transcript cache. The disk cleanup reads it from here too; tests replace it."""
    return Path(CONFIG["cache"]["dir"])


def _cache_path(video_path: str) -> Path:
    """
    Computes a fast, collision-resistant fingerprint cache path based on
    file size and SHA-256 of boundary samples (1 MB head + 1 MB middle + 1 MB tail).
    Avoids reading entire multi-gigabyte video files while guaranteeing cache validity
    across uploads into different temporary directories.
    """
    h = hashlib.sha256()
    stat = os.stat(video_path)
    file_size = stat.st_size
    h.update(f"size_{file_size}".encode("utf-8"))

    sample_size = 1024 * 1024  # 1 MB boundary sample
    with open(video_path, "rb") as f:
        # Head sample
        h.update(f.read(sample_size))
        # Middle sample
        if file_size > sample_size * 3:
            f.seek(file_size // 2 - sample_size // 2, os.SEEK_SET)
            h.update(f.read(sample_size))
        # Tail sample
        if file_size > sample_size * 2:
            f.seek(-sample_size, os.SEEK_END)
            h.update(f.read(sample_size))

    cache_dir = transcript_cache_dir()
    cache_dir.mkdir(exist_ok=True)
    # The Whisper model is part of the key: switching models re-transcribes instead of reusing
    # a transcript made by a weaker model. "small" keeps the old file names (no cache loss).
    model = str(CONFIG.get("whisper", {}).get("model", "small"))
    suffix = "" if model == "small" else "_" + re.sub(r"[^A-Za-z0-9.-]+", "-", model)
    return cache_dir / f"{h.hexdigest()}{suffix}.json"


def _find_cache(video_path: str, any_model: bool) -> Optional[Path]:
    """The video's cache file; any_model=True also accepts one made by another Whisper model (newest first)."""
    p = _cache_path(video_path)
    if p.exists():
        return p
    others = _cache_siblings(p) if any_model else []
    return others[0] if others else None


def _cache_siblings(p: Path) -> list[Path]:
    """Transcripts of the same video made by any Whisper model, newest first."""
    digest = p.stem.split("_")[0]
    return sorted(p.parent.glob(f"{digest}*.json"), key=lambda f: f.stat().st_mtime, reverse=True)


def _with_names(data: dict) -> tuple[list, list, str]:
    """(segments, words, lang) of a cache file with the author's name corrections put in."""
    segments, words = data["segments"], data["words"]
    if data.get("names"):
        segments, words = name_fixer.apply(segments, words, data["names"])
    return segments, words, data["lang"]


_names_lock = threading.Lock()


def load_name_fixes(video_path: str) -> Dict[str, str]:
    """Corrections of the video («Виправити імʼя в усьому відео»): {spelling Whisper heard: right spelling}."""
    try:
        p = _find_cache(video_path, any_model=True)
        return dict(json.loads(p.read_text(encoding="utf-8")).get("names") or {}) if p else {}
    except (OSError, ValueError) as e:
        log.warning(f"Name corrections not read: {e}")
        return {}


def save_name_fixes(video_path: str, change: Callable[[Dict[str, str]], Dict[str, str]]) -> tuple[dict, dict]:
    """Replaces the corrections with change(saved ones); returns (before, after). The heard words stay in the file."""
    with _names_lock:
        p = _find_cache(video_path, any_model=True)
        if p is None:
            raise FileNotFoundError("no transcript")
        data = json.loads(p.read_text(encoding="utf-8"))
        before = dict(data.get("names") or {})
        after = change(before)
        data["names"] = after
        tmp = p.with_suffix(".tmp")  # a transcript costs minutes of Whisper: never leave half a file
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return before, after


def load_transcript_cache(video_path: str, any_model: bool = False) -> tuple[list, list, str] | None:
    """
    Returns (segments, words, lang) from cache, or None on miss / disabled.
    any_model=True also accepts a transcript made by another Whisper model (newest first);
    used for reading (subtitles, clip text), never to skip a re-transcription.
    """
    if not CONFIG["cache"]["enabled"]:
        return None
    try:
        p = _find_cache(video_path, any_model)
        if p:
            data = json.loads(p.read_text(encoding="utf-8"))
            log.info(f"Cache HIT → {p.name}")
            return _with_names(data)
    except Exception as e:
        log.warning(f"Cache read error: {e}")
    return None


def load_transcript_cache_for(video_path: str, language: str) -> tuple[list, list, str] | None:
    """
    The cached transcript, but only if it was made for this language choice: a video first
    transcribed as Ukrainian must be redone when the user says it is English (and the reverse).
    Old cache files have no "requested" field; the language Whisper used stands in for it.
    """
    if not CONFIG["cache"]["enabled"]:
        return None
    try:
        p = _cache_path(video_path)
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        requested = data.get("requested") or data["lang"]
        # «auto» already checked against this transcript's language (see cached_for_auto)
        auto_ok = language == AUTO and data.get("auto_lang") == data["lang"] and requested != MIXED_UK_RU
        # a «Ukrainian + Russian» transcript is saved as "uk" but must not serve the plain Ukrainian choice
        if not auto_ok and requested != language and not (
            language != AUTO and data["lang"] == language and requested != MIXED_UK_RU
        ):
            log.info(f"Cache {p.name} is for language {requested!r}, need {language!r}: transcribing again")
            return None
        log.info(f"Cache HIT → {p.name}")
        return _with_names(data)
    except Exception as e:
        log.warning(f"Cache read error: {e}")
    return None


def save_transcript_cache(
    video_path: str, segments: list, words: list, lang: str, requested: Optional[str] = None
) -> None:
    """Persists transcription result to disk cache (requested = the language choice it was made for)."""
    if not CONFIG["cache"]["enabled"]:
        return
    try:
        p = _cache_path(video_path)
        data = {"segments": segments, "words": words, "lang": lang, "requested": requested or lang}
        if names := load_name_fixes(video_path):  # transcribed again: the author's corrections stay
            data["names"] = names
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        log.info(f"Transcript cached → {p.name}")
    except Exception as e:
        log.warning(f"Cache write error: {e}")


# ─── Faster-Whisper passes: batched on GPU, sequential otherwise ─────────────

SAMPLE_RATE = 16000
# Batched decoding merges speech into 30 s chunks; split the result back into sentence-sized
# segments like the sequential mode gives (median ~5 s, rarely over 12 s): Gemini prompts,
# clip refinement and SRT all expect that shape.
SPLIT_PAUSE_S = 0.6
SPLIT_MAX_S = 12.0
SPLIT_MIN_SENTENCE_S = 1.0
_CLOSERS = "\"'»”)\\]"
_SENTENCE_END_RE = re.compile(r"[.!?…]+[" + _CLOSERS + r"]*$")
_SOFT_BREAK_RE = re.compile(r"[,;:–—]+[" + _CLOSERS + r"]*$")
# A speech region (by VAD) that batched decoding left (almost) empty is decoded again sequentially.
GAP_MIN_S = 2.0
GAP_JOIN_S = 1.0
GAP_MAX_REGION_S = 30.0
GAP_MIN_COVERAGE = 0.2
OOM_FALLBACK_BATCH = 4


def whisper_batch_size(device: str) -> int:
    """Batch size for this device: batched decoding only on a GPU; 0 = the old sequential mode."""
    if device != "cuda":
        return 0
    try:
        return max(0, int(CONFIG.get("whisper", {}).get("batch_size", 8) or 0))
    except (TypeError, ValueError):
        return 0


def _is_oom(ex: Exception) -> bool:
    low = str(ex).lower()
    return "out of memory" in low or "cudaerrormemoryallocation" in low


def _report(status_cb, pct: float, msg: str) -> None:
    if not status_cb:
        return
    try:
        status_cb(pct, msg)
    except TypeError:
        status_cb(msg)


def consume_segments(raw_stream, total_duration: float, status_cb=None, label: str = "Whisper"):
    """Reads a lazy Whisper segment stream into plain dicts, reporting progress."""
    segs: list[dict] = []
    wrds: list[dict] = []
    for seg in raw_stream:
        if total_duration > 0:
            pct = min(1.0, seg.end / total_duration)
            _report(status_cb, pct, f"Транскрипція аудіо ({label}): {int(pct * 100)}%")
        segs.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip()})
        for w in seg.words or []:
            wrds.append({"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()})
    return segs, wrds


def _open_stream(transcribe, source, kwargs: dict, cfg_lang: str, status_cb):
    """Starts a transcription; with language «auto» pins the detected one and restarts
    (the stream is lazy, so nothing is decoded yet). Mutates kwargs. Returns (stream, info, lang)."""
    stream, info = transcribe(source, **kwargs)
    lang = info.language
    log.info(f"Detected language (faster-whisper): {lang} (p={getattr(info, 'language_probability', '?')})")
    if cfg_lang == AUTO:
        kwargs["language"] = lang
        kwargs["vad_parameters"] = vad_parameters(lang)
        if lang in INITIAL_PROMPTS:
            kwargs["initial_prompt"] = INITIAL_PROMPTS[lang]
        if lang in INITIAL_PROMPTS or kwargs["vad_parameters"] != vad_parameters(AUTO):
            stream, info = transcribe(source, **kwargs)
    if status_cb:
        status_cb(f"Мова відео: {language_label(lang)}")
    return stream, info, lang


LANG_PROBE_STEPS_S = (240, 900)  # how much of the start to listen to when detecting the language, then all of it
LANG_PROBE_SPEECH_S = 35.0  # speech needed before the cut-off: Whisper looks at the first 30 s of it


def _vad_options(vad_params: Optional[dict]):
    """The VadOptions the batched pipeline builds itself (speech pieces up to the 30 s chunk length)."""
    from faster_whisper.vad import VadOptions

    params = dict(vad_params or {})
    params.pop("max_speech_duration_s", None)
    return VadOptions(**params, max_speech_duration_s=30)


def detect_language_quick(model, audio, vad_params: Optional[dict]) -> tuple[str, float]:
    """Language of the video without a pass over all of it: runs the VAD on the first minutes only and
    asks Whisper about the first 30 s of speech, the same audio the full pipeline would have used.
    Listens to more of the start (up to everything) while there is not enough speech yet."""
    import numpy as np
    from faster_whisper.vad import collect_chunks, get_speech_timestamps

    opts = _vad_options(vad_params)
    total = audio.shape[0]
    steps = [int(s * SAMPLE_RATE) for s in LANG_PROBE_STEPS_S if s * SAMPLE_RATE < total] + [total]
    for n in steps:
        sub = audio[:n]
        chunks = get_speech_timestamps(sub, opts)
        if n < total:  # a piece near the cut-off may be cut in the middle
            chunks = [c for c in chunks if c["end"] <= n - 2 * SAMPLE_RATE]
            if sum(c["end"] - c["start"] for c in chunks) / SAMPLE_RATE < LANG_PROBE_SPEECH_S:
                continue
        if not chunks:
            break
        audio_chunks, _meta = collect_chunks(sub, chunks, max_duration=30)
        fe = model.feature_extractor
        feats = [fe(c)[..., :-1] for c in audio_chunks]
        feats.append(np.full((model.model.n_mels, 1), -1.5, dtype="float32"))
        lang, prob, _all = model.detect_language(features=np.concatenate(feats, axis=1))
        return lang, prob
    # no speech found: let Whisper look at the very beginning, as it would have done anyway
    lang, prob, _all = model.detect_language(audio=audio)
    return lang, prob


def _pin_language(model, audio, kwargs: dict, cfg_lang: str, status_cb) -> str:
    """With language «auto»: detects it once, quickly, and sets it (with its VAD settings and prompt) in
    kwargs, so the transcription starts once and the VAD runs once. Otherwise returns the chosen language."""
    if cfg_lang != AUTO:
        return cfg_lang
    with timings.step("language"):
        lang, prob = detect_language_quick(model, audio, vad_parameters(AUTO))
    log.info(f"Detected language (faster-whisper): {lang} (p={prob:.2f})")
    kwargs["language"] = lang
    kwargs["vad_parameters"] = vad_parameters(lang)
    if lang in INITIAL_PROMPTS:
        kwargs["initial_prompt"] = INITIAL_PROMPTS[lang]
    return lang


@contextmanager
def _vad_memo():
    """Within the block the VAD of faster-whisper remembers its answer for the same audio and settings:
    the pipeline and the search for unheard speech then share one pass over the audio."""
    import copy

    import faster_whisper.transcribe as fwt

    real = fwt.get_speech_timestamps
    memo: dict = {}

    def cached(audio, options=None, **kw):
        key = (id(audio), getattr(audio, "shape", None), repr(options), repr(sorted(kw.items())))
        if key not in memo:
            memo[key] = real(audio, options, **kw)
        return copy.deepcopy(memo[key])

    fwt.get_speech_timestamps = cached
    try:
        yield cached
    finally:
        fwt.get_speech_timestamps = real


def _duration(info) -> float:
    try:
        return float(getattr(info, "duration", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def split_segments_from_words(
    words: list[dict],
    pause: float = SPLIT_PAUSE_S,
    max_len: float = SPLIT_MAX_S,
    min_sentence: float = SPLIT_MIN_SENTENCE_S,
) -> list[dict]:
    """Builds natural segments from word timestamps: a new one after a pause, after the end of a
    sentence, or before it grows past max_len (then at the last comma if there is one)."""
    segments: list[dict] = []

    def emit(ws: list[dict]) -> None:
        if ws:
            segments.append({
                "start": ws[0]["start"],
                "end": ws[-1]["end"],
                "text": " ".join(w["word"] for w in ws if w["word"]).strip(),
            })

    cur: list[dict] = []
    for w in words:
        if cur:
            last = cur[-1]
            gap = w["start"] - last["end"]
            sentence_done = (bool(_SENTENCE_END_RE.search(last["word"]))
                             and last["end"] - cur[0]["start"] >= min_sentence)
            if gap >= pause or sentence_done:
                emit(cur)
                cur = []
            elif w["end"] - cur[0]["start"] > max_len:
                # break at the last comma in the second half, else right here
                cut = next(
                    (i for i in range(len(cur) - 1, len(cur) // 2 - 1, -1)
                     if _SOFT_BREAK_RE.search(cur[i]["word"])),
                    len(cur) - 1,
                )
                emit(cur[: cut + 1])
                cur = cur[cut + 1:]
        cur.append(w)
    emit(cur)
    return segments


def find_unheard_regions(
    speech: list[tuple[float, float]],
    words: list[dict],
    min_len: float = GAP_MIN_S,
    join_gap: float = GAP_JOIN_S,
    max_region: float = GAP_MAX_REGION_S,
    min_coverage: float = GAP_MIN_COVERAGE,
) -> list[tuple[float, float]]:
    """Speech regions (seconds) at least min_len long that decoding left (almost) without words.
    A VAD piece counts as unheard when words cover less than min_coverage of its time; neighbouring
    unheard pieces (gap <= join_gap) are joined, up to max_region seconds each."""
    ws = sorted(words, key=lambda w: w["start"])
    starts = [w["start"] for w in ws]

    def coverage(s: float, e: float) -> float:
        covered = 0.0
        for w in ws[bisect.bisect_left(starts, s - 5.0): bisect.bisect_right(starts, e)]:
            covered += max(0.0, min(e, w["end"]) - max(s, w["start"]))
        return covered / max(1e-6, e - s)

    regions: list[list[float]] = []
    prev_unheard = False
    for s, e in sorted(speech):
        unheard = coverage(s, e) < min_coverage
        if unheard and prev_unheard and s - regions[-1][1] <= join_gap and e - regions[-1][0] <= max_region:
            regions[-1][1] = e
        elif unheard:
            regions.append([s, e])
        prev_unheard = unheard
    return [(round(s, 2), round(e, 2)) for s, e in regions if e - s >= min_len]


def merge_refilled_words(words: list[dict], refills: dict) -> list[dict]:
    """Puts re-decoded words into their regions (replacing the stray words batched decoding left
    there when the new pass heard more) and returns all words in time order."""
    out = list(words)
    for (s, e), new in refills.items():
        # only words that start inside the region; neighbours heard right at its edge stay
        inside = [w for w in out if s <= w["start"] < e]
        if len(new) > len(inside):
            out = [w for w in out if not (s <= w["start"] < e)] + new
    out.sort(key=lambda w: (w["start"], w["end"]))
    return out


def _speech_regions(audio, vad_parameters: Optional[dict]) -> list[tuple[float, float]]:
    import faster_whisper.transcribe as fwt  # its get_speech_timestamps is the one _vad_memo remembers

    return [(c["start"] / SAMPLE_RATE, c["end"] / SAMPLE_RATE)
            for c in fwt.get_speech_timestamps(audio, _vad_options(vad_parameters))]


def _refill_gaps(model, audio, gaps, kwargs: dict) -> dict:
    """Decodes each gap region again with the sequential decoder (it falls back to higher
    temperatures, which batched decoding never does)."""
    kw = {k: v for k, v in kwargs.items() if k not in ("vad_filter", "vad_parameters")}
    kw["vad_filter"] = False
    refills = {}
    for s, e in gaps:
        piece = audio[int(s * SAMPLE_RATE): int(e * SAMPLE_RATE)]
        stream, _info = model.transcribe(piece, **kw)
        _segs, ws = consume_segments(stream, 0.0)
        refills[(s, e)] = [
            {"start": round(w["start"] + s, 2), "end": round(w["end"] + s, 2), "word": w["word"]} for w in ws
        ]
    return refills


def _batched_pass(model, audio, kwargs: dict, cfg_lang: str, status_cb, batch_size: int, label: str):
    from faster_whisper import BatchedInferencePipeline

    pipe = BatchedInferencePipeline(model)
    cfg_lang = _pin_language(model, audio, kwargs, cfg_lang, status_cb)
    with _vad_memo():
        stream, info, lang = _open_stream(
            lambda src, **kw: pipe.transcribe(src, batch_size=batch_size, **kw), audio, kwargs, cfg_lang, status_cb
        )
        _segs, words = consume_segments(stream, _duration(info), status_cb, label)
        gaps = find_unheard_regions(_speech_regions(audio, kwargs.get("vad_parameters")), words)
    if gaps:
        refills = _refill_gaps(model, audio, gaps, kwargs)
        before = len(words)
        words = merge_refilled_words(words, refills)
        log.info(
            f"Batched Whisper left {len(gaps)} speech region(s) unheard "
            f"({', '.join(f'{s:.0f}-{e:.0f}s' for s, e in gaps[:10])}); "
            f"re-decoded them: {before} → {len(words)} words"
        )
    else:
        log.info("Batched Whisper: no unheard speech regions")
    return split_segments_from_words(words), words, lang


def _mixed_pass(model, audio_path: str, kwargs: dict, status_cb, batch_size: int, label: str):
    """«Ukrainian + Russian»: the language is chosen per phrase (see mixed_language.py). Returns (segments,
    words, "uk"): the transcript counts as Ukrainian for Gemini, titles and translation."""
    import mixed_language
    from faster_whisper.audio import decode_audio

    audio = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
    if status_cb:
        status_cb("Мова відео: українська + російська (визначаю по фразах)")
    ladder = [batch_size] + ([OOM_FALLBACK_BATCH] if batch_size > OOM_FALLBACK_BATCH else []) if batch_size > 0 else [0]
    for b in ladder:
        try:
            words, _chunks = mixed_language.mixed_pass(model, audio, kwargs, status_cb, b, label)
            return split_segments_from_words(words), words, "uk"
        except Exception as ex:
            if b == 0 or not _is_oom(ex):
                raise
            log.warning(f"Mixed-language pass (batch {b}) ran out of video memory: {ex}")
    words, _chunks = mixed_language.mixed_pass(model, audio, kwargs, status_cb, 0, label)
    return split_segments_from_words(words), words, "uk"


def faster_whisper_pass(model, audio_path: str, kwargs: dict, cfg_lang: str, status_cb,
                        batch_size: int = 0, device: str = "cpu"):
    """One Faster-Whisper transcription. batch_size > 0: batched decoding (several 30 s chunks at
    once, ~2.5x faster on a GPU); on CUDA out-of-memory retries with a smaller batch, then sequential.
    Returns (segments, words, detected_lang)."""
    kwargs = dict(kwargs)
    label = "CUDA" if device == "cuda" else "Whisper"
    if cfg_lang == MIXED_UK_RU:
        return _mixed_pass(model, audio_path, kwargs, status_cb, batch_size, label)
    source = audio_path
    if batch_size > 0:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
        source = audio
        ladder = [batch_size] + ([OOM_FALLBACK_BATCH] if batch_size > OOM_FALLBACK_BATCH else [])
        for b in ladder:
            try:
                return _batched_pass(model, audio, dict(kwargs), cfg_lang, status_cb, b, label)
            except Exception as ex:
                if not _is_oom(ex):
                    raise
                log.warning(f"Batched Whisper (batch {b}) ran out of video memory: {ex}")
                if status_cb:
                    status_cb("Забракло відеопам'яті, розпізнаємо меншими порціями...")
        log.warning("Batched Whisper does not fit in video memory; using the sequential mode")

    if cfg_lang == AUTO:
        from faster_whisper.audio import decode_audio

        if isinstance(source, str):
            source = decode_audio(source, sampling_rate=SAMPLE_RATE)
        cfg_lang = _pin_language(model, source, kwargs, cfg_lang, status_cb)
    stream, info, lang = _open_stream(model.transcribe, source, kwargs, cfg_lang, status_cb)
    segments, words = consume_segments(stream, _duration(info), status_cb, label)
    return segments, words, lang


def resolve_language(language: Optional[str] = None) -> str:
    """The language choice for Whisper: the one given, else the one from the settings."""
    return (language or CONFIG.get("whisper", {}).get("language") or AUTO).strip().lower()


def _gemini_json(prompt: str) -> list[dict]:
    """One JSON answer from the first Gemini model that gives one (the usual candidates, in order)."""
    import json as _json
    import ai_selector as ai

    client = ai.get_gemini_client()
    last = ""
    for model_name in available_models_for_fix():
        try:
            response = ai._generate(client, model_name, prompt, ai.transcript_fix_schema(), temperature=0.0)
            data = _json.loads(ai._strip_fences((response.text or "").strip()))
            if isinstance(data, dict):
                data = next((v for v in data.values() if isinstance(v, list)), [])
            return data
        except Exception as ex:
            last = f"{model_name}: {ex}"
            if ai._gemini_error_kind(str(ex)) == "quota" and ai._is_daily_quota(str(ex)):
                ai.mark_exhausted_today(model_name)
    raise RuntimeError(last or "no Gemini model available")


def available_models_for_fix() -> list[str]:
    import ai_selector as ai
    return ai.available_models()


def fix_with_gemini(segments: list[dict], words: list[dict], lang: str, status_cb=None):
    """Spanish only (a bench showed ~10 % word errors, mostly names): Gemini corrects misheard words
    without moving any timing. Off with whisper.fix_with_gemini: false; failures keep Whisper's text."""
    cfg = CONFIG.get("whisper", {})
    if (lang or "").split("-")[0] != "es" or not cfg.get("fix_with_gemini", True) or not words:
        return segments, words
    try:
        from transcript_fixer import fix_words, rebuild_segments

        if status_cb:
            status_cb("Gemini перевіряє написання слів у транскрипції...")
        with timings.step("es_fix", f"{len(words)} words"):
            fixed, changed = fix_words(words, language_name_for_fix(lang), _gemini_json, str(cfg.get("fix_names") or ""),
                                       workers=_fix_workers())
        log.info(f"Gemini transcript fix: {changed} of {len(words)} words corrected")
        if changed:
            segments = rebuild_segments(segments, words, fixed)
            words = fixed
    except Exception as ex:
        log.warning(f"Gemini transcript fix skipped ({ex})")
    return segments, words


def _fix_workers() -> int:
    """Chunks of the word fix asked at once: the same as the analysis windows (gemini.parallel_windows)."""
    import ai_selector as ai
    return ai._parallel_windows()


def language_name_for_fix(lang: str) -> str:
    from languages import language_name
    return language_name(lang)


def transcribe_video(
    video_path: str,
    status_cb: Optional[Callable[[str], None]] = None,
    language: Optional[str] = None,
) -> tuple[list[dict], list[dict], str, bool]:
    """
    High-level transcription entry point with caching.

    Returns:
        (segments, words, detected_lang, from_cache)
        from_cache=True means Whisper was skipped.

    status_cb(msg) is called with human-readable progress strings.
    language: Whisper code ("uk", "en", ...) or "auto"; None = the language from the settings.
    """
    cfg_lang = resolve_language(language)
    with timings.step("transcript_cache_read"):
        cached = load_transcript_cache_for(video_path, cfg_lang)
    if not cached and cfg_lang == AUTO:
        with timings.step("auto_language_check"):
            cached = cached_for_auto(video_path, status_cb)
    if cached:
        if status_cb:
            status_cb("✅ Транскрипцію знайдено у кеші — Whisper пропущено!")
        return (*cached, True)

    segments, words, detected_lang = transcribe_media(video_path, cfg_lang, status_cb)
    segments, words = fix_with_gemini(segments, words, detected_lang, status_cb)
    save_transcript_cache(video_path, segments, words, detected_lang, requested=cfg_lang)
    if names := load_name_fixes(video_path):
        segments, words = name_fixer.apply(segments, words, names)
    return segments, words, detected_lang, False


AUTO_CHECK_MIN_PROB = 0.8


def _sample_language(video_path: str) -> tuple[str, float] | None:
    """Language of a 60 s piece of the video (from the 2nd minute, or the start of a short one).
    Faster-Whisper only; None when it cannot tell."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav = tmp.name
    acquired = False
    try:
        from faster_whisper.audio import decode_audio

        for start in (120, 0):
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(start), "-i", video_path, "-t", "60",
                 "-vn", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", wav],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=120,
            )
            audio = decode_audio(wav, sampling_rate=SAMPLE_RATE)
            if len(audio) >= SAMPLE_RATE * 10:
                break
        if len(audio) < SAMPLE_RATE * 3:
            return None
        app_state.whisper_acquire()
        acquired = True
        model = get_whisper()
        if getattr(app_state, "_whisper_engine", "faster_whisper") != "faster_whisper":
            return None
        from faster_whisper.vad import VadOptions

        # detect_language takes VadOptions only: a plain dict raises inside faster-whisper 1.2.1
        lang, prob, _ = model.detect_language(
            audio, vad_filter=True, vad_parameters=VadOptions(**vad_parameters(AUTO)),
            language_detection_segments=2,
        )
        return lang, float(prob)
    finally:
        if acquired:
            app_state.whisper_release()
        try:
            os.unlink(wav)
        except OSError:
            pass


def cached_for_auto(video_path: str, status_cb=None) -> tuple[list, list, str] | None:
    """
    Language «auto», but the cached transcript was made for a chosen language (e.g. Spanish):
    listen to a minute of the video and reuse the transcript when it is the same language.
    A match is remembered in the cache file, so the next «auto» run skips the check.
    """
    if not CONFIG["cache"]["enabled"]:
        return None
    try:
        p = _cache_path(video_path)
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        requested = data.get("requested") or data["lang"]
        if requested in (AUTO, MIXED_UK_RU):
            return None
        if status_cb:
            status_cb("Перевіряю мову відео, щоб узяти готовий текст...")
        found = _sample_language(video_path)
        if not found:
            return None
        lang, prob = found
        if lang != data["lang"] or prob < AUTO_CHECK_MIN_PROB:
            log.info(f"Auto check: video sounds like {lang!r} (p={prob:.2f}), "
                     f"cache is {data['lang']!r}: transcribing again")
            return None
        data["auto_lang"] = lang
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        log.info(f"Auto check: video is {lang!r} (p={prob:.2f}) like cache {p.name} → reused")
        return _with_names(data)
    except Exception as e:
        log.warning(f"Auto language check failed ({e}); transcribing again")
    return None


def transcribe_media(
    video_path: str,
    cfg_lang: str,
    status_cb: Optional[Callable[[str], None]] = None,
) -> tuple[list[dict], list[dict], str]:
    """Whisper on any audio or video file, without the cache. Returns (segments, words, detected_lang)."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        audio_path = tmp.name
    acquired = False

    try:
        if status_cb:
            status_cb("Витяг аудіодоріжки...")
        log.info(f"Extracting audio from {video_path!r}")
        with timings.step("audio"):
            try:
                extract_audio(video_path, audio_path)
            except subprocess.CalledProcessError:
                if not pauses.has_audio(video_path):
                    raise RuntimeError("У цьому файлі немає звуку, тож студія не може знайти моменти. "
                                       "Додай відео зі звуком або встав посилання на нього.") from None
                raise

        if status_cb:
            status_cb("Транскрибація через Whisper...")
        log.info("Starting Whisper transcription")

        app_state.whisper_acquire()
        acquired = True
        with timings.step("whisper_load"):
            model = get_whisper()
        whisper_t0 = time.perf_counter()
        engine = getattr(app_state, "_whisper_engine", "faster_whisper")

        segments: list[dict] = []
        words: list[dict] = []
        detected_lang = cfg_lang

        if engine == "faster_whisper":
            beam_size = int(CONFIG.get("whisper", {}).get("beam_size", 5) or 5)
            transcribe_kwargs: dict = {
                "word_timestamps": True,
                "vad_filter": True,
                "vad_parameters": vad_parameters(cfg_lang),
                "condition_on_previous_text": False,
                "temperature": [0.0, 0.2, 0.4],
                "beam_size": beam_size,
            }
            if cfg_lang != AUTO:
                transcribe_kwargs["language"] = cfg_lang
                if cfg_lang in INITIAL_PROMPTS:
                    transcribe_kwargs["initial_prompt"] = INITIAL_PROMPTS[cfg_lang]

            device = getattr(app_state, "whisper_device", "cpu")
            try:
                segments, words, detected_lang = faster_whisper_pass(
                    model, audio_path, transcribe_kwargs, cfg_lang, status_cb,
                    batch_size=whisper_batch_size(device), device=device,
                )
            except Exception as ex:
                err_text = str(ex).lower()
                if any(k in err_text for k in ("cublas", "cuda", "out of memory", "dll", "not found")):
                    log.warning(
                        f"Faster-Whisper GPU execution failed ({ex}). "
                        "Transparently falling back to CPU multi-threaded int8..."
                    )
                    if status_cb:
                        status_cb("Перемикання на резервний CPU режим транскрипції...")
                    from faster_whisper import WhisperModel
                    cfg = CONFIG.get("whisper", {})
                    cpu_model = WhisperModel(
                        cfg.get("model", "small"),
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=cfg.get("cpu_threads", 8),
                    )
                    app_state.set_whisper_fallback(cpu_model, engine="faster_whisper")
                    segments, words, detected_lang = faster_whisper_pass(
                        cpu_model, audio_path, transcribe_kwargs, cfg_lang, status_cb, batch_size=0, device="cpu",
                    )
                else:
                    raise
        else:
            # openai-whisper format
            # the old engine cannot switch languages inside a video: «Ukrainian + Russian» becomes plain Ukrainian
            oai_lang = "uk" if cfg_lang == MIXED_UK_RU else cfg_lang
            oai_kwargs: dict = {
                "word_timestamps": True,
                "language": None if oai_lang == AUTO else oai_lang,
            }
            if oai_lang in INITIAL_PROMPTS:
                oai_kwargs["initial_prompt"] = INITIAL_PROMPTS[oai_lang]
            res = model.transcribe(audio_path, **oai_kwargs)
            detected_lang = res.get("language") or (oai_lang if oai_lang != AUTO else "uk")
            log.info(f"Detected language (openai-whisper): {detected_lang}")
            for seg in res.get("segments", []):
                segments.append({
                    "start": round(seg["start"], 2),
                    "end": round(seg["end"], 2),
                    "text": seg["text"].strip(),
                })
                if "words" in seg:
                    for w in seg["words"]:
                        words.append({
                            "start": round(w["start"], 2),
                            "end": round(w["end"], 2),
                            "word": w["word"].strip(),
                        })

        timings.record("whisper", time.perf_counter() - whisper_t0, f"{detected_lang}, {len(words)} words")
        return segments, words, detected_lang

    finally:
        if acquired:
            app_state.whisper_release()
        try:
            import os
            if os.path.exists(audio_path):
                os.remove(audio_path)
        except Exception:
            pass
