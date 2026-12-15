"""
mixed_language.py — interviews where one person speaks Ukrainian and the other Russian.

Whisper is told one language for the whole video, and with Ukrainian forced a Russian answer turns into a
half-Russian, half-Ukrainian mush (and whole sentences vanish). Here the language is chosen per phrase:
  1. the speech is cut into regions at pauses of 150 ms (Silero VAD, ≤ 28 s each);
  2. each region gets the probabilities of Ukrainian vs Russian from Whisper's language detector (in batches);
  3. a region that is shorter than 1.5 s, or where the two languages are close, takes the language of the nearest
     confident neighbour (a one-word reply cannot be detected reliably);
  4. neighbours of the same language are merged (≤ 28 s) and every chunk is recognised in its own language.
The Ukrainian spelling hint («без русизмів») is given only to Ukrainian chunks.
The transcript is reported as Ukrainian ("uk"), so Gemini prompts, titles and subtitles stay Ukrainian-oriented.
Measured on a Ukrainian + Russian interview: see docs/DEVELOPMENT.md.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

import numpy as np

from languages import INITIAL_PROMPTS

log = logging.getLogger("shorts_core")

SAMPLE_RATE = 16000
LANGS = ("uk", "ru")
VAD_GAP_MS = 150          # pause that cuts speech into regions (the usual 400 ms glues quick replies together)
VAD_PAD_MS = 100
MAX_CHUNK_S = 28.0        # Whisper looks at 30 s at a time
MIN_CONFIDENT_S = 1.5     # shorter regions do not decide their language themselves
MIN_MARGIN = 0.25         # |P(uk) − P(ru)| must be at least this, else the neighbour decides
MAX_JOIN_GAP_S = 2.0      # same-language regions further apart than this are not merged
DETECT_BATCH = 16
CLIP_PAD_S = 0.2


def label_regions(regions: list[dict], min_len: float = MIN_CONFIDENT_S, margin: float = MIN_MARGIN) -> list[dict]:
    """Sets region["lang"] ("uk"/"ru") from region["uk"], region["ru"] (probabilities already normalised to the two
    languages) and region["s"], region["e"] (seconds). Unsure regions take the nearest sure neighbour's language."""
    for r in regions:
        r["conf"] = (r["e"] - r["s"] >= min_len) and abs(r["uk"] - r["ru"]) >= margin
        r["lang"] = "uk" if r["uk"] >= r["ru"] else "ru"
    for i, r in enumerate(regions):
        if r["conf"]:
            continue
        prev = next((regions[j] for j in range(i - 1, -1, -1) if regions[j]["conf"]), None)
        nxt = next((regions[j] for j in range(i + 1, len(regions)) if regions[j]["conf"]), None)
        if prev and nxt:
            r["lang"] = prev["lang"] if r["s"] - prev["e"] <= nxt["s"] - r["e"] else nxt["lang"]
        elif prev or nxt:
            r["lang"] = (prev or nxt)["lang"]
    return regions


def merge_chunks(regions: list[dict], max_chunk: float = MAX_CHUNK_S, max_gap: float = MAX_JOIN_GAP_S) -> list[dict]:
    """Joins neighbouring regions of the same language into chunks of at most max_chunk seconds."""
    chunks: list[dict] = []
    for r in regions:
        last = chunks[-1] if chunks else None
        if last and last["lang"] == r["lang"] and r["e"] - last["s"] <= max_chunk and r["s"] - last["e"] < max_gap:
            last["e"] = r["e"]
        else:
            chunks.append({"s": r["s"], "e": r["e"], "lang": r["lang"]})
    return chunks


def _two_language_probs(all_probs: list[tuple[str, float]]) -> tuple[float, float]:
    d = dict(all_probs)
    pu, pr = d.get("uk", 0.0), d.get("ru", 0.0)
    z = pu + pr
    return (0.5, 0.5) if z <= 0 else (pu / z, pr / z)


def detect_batch(model, pieces: list[np.ndarray]) -> list[tuple[float, float]]:
    """(P(uk), P(ru)) for each audio piece, one encoder pass per batch of up to DETECT_BATCH pieces."""
    from faster_whisper.audio import pad_or_trim

    out: list[tuple[float, float]] = []
    n_frames = model.feature_extractor.nb_max_frames
    for i in range(0, len(pieces), DETECT_BATCH):
        feats = np.stack([
            pad_or_trim(model.feature_extractor(p[: model.feature_extractor.n_samples]), n_frames)
            for p in pieces[i:i + DETECT_BATCH]
        ])
        results = model.model.detect_language(model.encode(feats))
        for res in results:
            out.append(_two_language_probs([(tok[2:-2], prob) for tok, prob in res]))
    return out


def find_regions(audio: np.ndarray) -> list[dict]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    opts = VadOptions(min_silence_duration_ms=VAD_GAP_MS, speech_pad_ms=VAD_PAD_MS, max_speech_duration_s=MAX_CHUNK_S)
    return [{"s": c["start"] / SAMPLE_RATE, "e": c["end"] / SAMPLE_RATE} for c in get_speech_timestamps(audio, opts)]


def plan_chunks(model, audio: np.ndarray, status_cb: Optional[Callable] = None) -> list[dict]:
    """Speech chunks with their language: [{"s", "e", "lang"}]."""
    regions = find_regions(audio)
    if not regions:
        return []
    # Whisper's encoder always looks at a full 30 s window, so each detection costs the same ~0.3 s: regions that are
    # too short to decide anyway (they take the neighbour's language) are not sent to it at all.
    todo = [r for r in regions if r["e"] - r["s"] >= MIN_CONFIDENT_S]
    for r in regions:
        r["uk"], r["ru"] = 0.5, 0.5
    done = 0
    for i in range(0, len(todo), DETECT_BATCH * 4):
        part = todo[i:i + DETECT_BATCH * 4]
        for r, (pu, pr) in zip(part, detect_batch(model, [audio[int(r["s"] * SAMPLE_RATE):int(r["e"] * SAMPLE_RATE)] for r in part])):
            r["uk"], r["ru"] = pu, pr
        done += len(part)
        _report(status_cb, 0.1 * done / len(todo), f"Визначаю мову фраз: {100 * done // len(todo)}%")
    chunks = merge_chunks(label_regions(regions))
    n_ru = sum(1 for c in chunks if c["lang"] == "ru")
    log.info(f"Mixed uk+ru: {len(regions)} speech regions → {len(chunks)} chunks ({n_ru} Russian)")
    return chunks


def _report(status_cb, pct: float, msg: str) -> None:
    if not status_cb:
        return
    try:
        status_cb(pct, msg)
    except TypeError:
        status_cb(msg)


def _kwargs_for(lang: str, kwargs: dict) -> dict:
    kw = {k: v for k, v in kwargs.items()
          if k not in ("vad_filter", "vad_parameters", "language", "initial_prompt")}
    kw["language"] = lang
    if lang in INITIAL_PROMPTS:
        kw["initial_prompt"] = INITIAL_PROMPTS[lang]
    return kw


def mixed_pass(model, audio: np.ndarray, kwargs: dict, status_cb, batch_size: int, label: str = "Whisper"):
    """Recognises the audio chunk by chunk, each in its own language. Returns (words, chunks): words are
    {"start", "end", "word"} in the audio's own time, sorted. batch_size > 0 uses the batched pipeline."""
    chunks = plan_chunks(model, audio, status_cb)
    total = max(len(audio) / SAMPLE_RATE, 1e-6)
    words: list[dict] = []

    def take(stream, lo: float, hi: float) -> None:
        for seg in stream:
            pct = lo + (hi - lo) * min(1.0, seg.end / total)
            _report(status_cb, pct, f"Транскрипція аудіо ({label}): {int(pct * 100)}%")
            for w in seg.words or []:
                words.append({"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()})

    if batch_size > 0:
        from faster_whisper import BatchedInferencePipeline

        pipe = BatchedInferencePipeline(model)
        langs = [l for l in LANGS if any(c["lang"] == l for c in chunks)]
        for k, lang in enumerate(langs):
            clips = [{"start": max(0.0, c["s"] - CLIP_PAD_S), "end": min(total, c["e"] + CLIP_PAD_S)}
                     for c in chunks if c["lang"] == lang]
            stream, _info = pipe.transcribe(audio, batch_size=batch_size, clip_timestamps=clips, vad_filter=False,
                                            **_kwargs_for(lang, kwargs))
            take(stream, 0.1 + 0.9 * k / len(langs), 0.1 + 0.9 * (k + 1) / len(langs))
    else:
        for c in chunks:
            start = max(0.0, c["s"] - CLIP_PAD_S)
            piece = audio[int(start * SAMPLE_RATE):int(min(total, c["e"] + CLIP_PAD_S) * SAMPLE_RATE)]
            stream, _info = model.transcribe(piece, vad_filter=False, **_kwargs_for(c["lang"], kwargs))
            take((_Shifted(s, start) for s in stream), 0.1 + 0.9 * c["s"] / total, 0.1 + 0.9 * c["e"] / total)
    words = _redo_loops(model, audio, chunks, words, kwargs, status_cb, label)
    words.sort(key=lambda w: (w["start"], w["end"]))
    return words, chunks


LOOP_RUN = 6              # the same word this many times in a row is Whisper looping («два -два -два …»), not speech
LOOP_REPETITION_PENALTY = 1.1


def _norm_word(w: str) -> str:
    return w.strip(" -.,!?…«»\"'").lower()


def find_loops(words: list[dict], min_run: int = LOOP_RUN) -> list[tuple[float, float]]:
    """Time spans where one word repeats min_run or more times in a row."""
    spans: list[tuple[float, float]] = []
    i = 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and _norm_word(words[j + 1]["word"]) == _norm_word(words[i]["word"]) and _norm_word(words[i]["word"]):
            j += 1
        if j - i + 1 >= min_run:
            spans.append((words[i]["start"], words[j]["end"]))
        i = j + 1
    return spans


def _redo_loops(model, audio, chunks: list[dict], words: list[dict], kwargs: dict, status_cb, label: str) -> list[dict]:
    """A chunk where Whisper looped is recognised again, alone, with a penalty for repeats."""
    spans = find_loops(words)
    if not spans:
        return words
    total = len(audio) / SAMPLE_RATE
    for c in chunks:
        lo, hi = max(0.0, c["s"] - CLIP_PAD_S), min(total, c["e"] + CLIP_PAD_S)
        if not any(lo <= a < hi for a, _b in spans):
            continue
        piece = audio[int(lo * SAMPLE_RATE):int(hi * SAMPLE_RATE)]
        kw = _kwargs_for(c["lang"], dict(kwargs, repetition_penalty=LOOP_REPETITION_PENALTY))
        stream, _info = model.transcribe(piece, vad_filter=False, **kw)
        fresh: list[dict] = []
        for seg in (_Shifted(s, lo) for s in stream):
            fresh += [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()} for w in seg.words]
        log.info(f"Mixed uk+ru: Whisper looped in {lo:.0f}-{hi:.0f} s, recognised that chunk again ({len(fresh)} words)")
        words = [w for w in words if not (lo <= w["start"] < hi)] + fresh
    return words


class _Shifted:
    """A Whisper segment with its times moved by `offset` seconds (a chunk is transcribed on its own slice)."""

    def __init__(self, seg, offset: float):
        self.end = seg.end + offset
        self.words = [type("W", (), {"start": w.start + offset, "end": w.end + offset, "word": w.word})
                      for w in (seg.words or [])]

