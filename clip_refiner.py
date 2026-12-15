"""
clip_refiner.py — Deterministic post-processing of AI-proposed clips.

Gemini proposes rough moments; this module turns them into publishable clips:
  • snaps start/end to sentence boundaries using Whisper word timestamps,
  • enforces the configured length range (e.g. 15–60 s),
  • drops intros, outros and ad integrations flagged by the model,
  • removes overlaps between clips (the higher-scoring clip keeps the speech),
  • keeps the best `count` clips and returns them in chronological order.
"""
from __future__ import annotations

import logging
import re
from typing import Iterable

log = logging.getLogger("shorts_core")

# Small paddings so a cut never clips the first/last syllable
_START_PAD = 0.15
_END_PAD = 0.35

# How far a boundary may move when snapping to a sentence edge (seconds)
_START_SEARCH_BACK = 6.0
_START_SEARCH_FWD = 3.0
_END_SEARCH_BACK = 5.0
_SENTENCE_END_RE = re.compile(r"[.!?…]+[\"»”')\]]*$")

# Categories that are not worth publishing as a short
NON_CONTENT_CATEGORIES = {"intro", "outro", "ad", "sponsor", "promo", "реклама", "вступ", "прощання"}

# Rubric weights: criterion -> points at the maximum value 10 (sum = 100)
RUBRIC_WEIGHTS: dict[str, float] = {
    "hook": 3.0,
    "emotion": 2.5,
    "standalone": 2.5,
    "value": 2.0,
}


# ─── Words / sentences ───────────────────────────────────────────────────────

def _clean_words(words: Iterable[dict] | None) -> list[dict]:
    out: list[dict] = []
    for w in words or []:
        try:
            s = float(w["start"])
            e = float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        text = str(w.get("word", "")).strip()
        if not text:
            continue
        out.append({"start": s, "end": max(e, s), "word": text})
    out.sort(key=lambda w: w["start"])
    return out


def _is_sentence_end(word: str) -> bool:
    return bool(_SENTENCE_END_RE.search(word))


# Words a sentence almost never ends on (conjunctions, prepositions, fillers)
_NO_END_WORDS = {
    "і", "й", "та", "а", "але", "або", "чи", "що", "бо", "як", "щоб", "коли", "якщо", "тому",
    "в", "у", "з", "із", "зі", "на", "до", "від", "за", "по", "про", "для", "без", "під", "над",
    "от", "ну", "ось", "це", "той", "та", "the", "a", "and", "or", "to", "of", "in",
}


def _bare(word: str) -> str:
    return re.sub(r"[^\w'’-]+", "", word).lower()


def _starts_upper(word: str) -> bool:
    w = word.lstrip("«\"'(-–— ")
    return bool(w) and w[0].isupper()


def _end_flags(words: list[dict], segment_ends: list[float] | None = None) -> list[bool]:
    """
    flags[i] is True when a sentence plausibly ends after word i. Whisper large-v3-turbo often
    drops the period and simply starts the next sentence with a capital letter, so besides
    punctuation we use segment ends, long pauses and "pause + capital letter" as boundaries.
    """
    n = len(words)
    seg = sorted(segment_ends or [])
    flags = [False] * n
    j = 0
    for i in range(n):
        w = words[i]
        if i == n - 1:
            flags[i] = True
            break
        nxt = words[i + 1]
        gap = nxt["start"] - w["end"]
        text = w["word"]
        bare = _bare(text)
        if text.endswith(",") or text.endswith(";") or text.endswith(":") or bare in _NO_END_WORDS:
            flags[i] = gap > 1.5  # only a really long pause can close a sentence here
            continue
        if _is_sentence_end(text) or gap > 1.0:
            flags[i] = True
            continue
        while j < len(seg) and seg[j] < w["end"] - 0.15:
            j += 1
        at_seg_end = j < len(seg) and seg[j] <= nxt["start"] + 0.15
        if _starts_upper(nxt["word"]) and (at_seg_end or gap >= 0.3):
            flags[i] = True
    return flags


# ─── Scoring ─────────────────────────────────────────────────────────────────

def rubric_score(clip: dict) -> int | None:
    """
    Combines per-criterion ratings (1–10) into a 0–100 score.
    Returns None when the clip carries no usable ratings.
    """
    total = 0.0
    seen = 0
    for key, weight in RUBRIC_WEIGHTS.items():
        raw = clip.get(key)
        if raw is None and isinstance(clip.get("scores"), dict):
            raw = clip["scores"].get(key)
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        val = max(1.0, min(10.0, val))
        total += val * weight
        seen += 1
    if seen < len(RUBRIC_WEIGHTS) // 2 + 1:
        return None
    # Rescale if some criteria are missing
    max_points = sum(w for k, w in RUBRIC_WEIGHTS.items() if k in clip or k in (clip.get("scores") or {}))
    if max_points <= 0:
        return None
    return int(round(total / max_points * 10))


# ─── Boundaries ──────────────────────────────────────────────────────────────

# How far past the AI's proposed end a clip may grow while looking for a sentence end
_MAX_EXTENSION = 10.0


def snap_clip(
    clip: dict,
    words: list[dict],
    min_len: float,
    max_len: float,
    video_duration: float,
    segment_ends: list[float] | None = None,
) -> dict | None:
    """
    Moves start/end to sentence edges and fits the duration into [min_len, max_len].
    The end never moves more than ~10 s past the proposed end (or past start + min_len for a
    too-short proposal), so a transcript without punctuation cannot stretch clips to max_len.
    Returns None when no valid clip can be built from that region.
    """
    s = float(clip["start"])
    e = float(clip["end"])
    if not words:
        return _fit_without_words(clip, s, e, min_len, max_len, video_duration)

    flags = _end_flags(words, segment_ends)
    starts = [0] + [i + 1 for i in range(len(words) - 1) if flags[i]]

    # 1. Start: closest sentence start in [s - back, s + fwd], else first word at/after s.
    # A start already aligned to the hook phrase stays where it is.
    cand = [] if clip.get("hook_aligned") else [
        i for i in starts if s - _START_SEARCH_BACK <= words[i]["start"] <= s + _START_SEARCH_FWD
    ]
    if cand:
        si = min(cand, key=lambda i: (abs(words[i]["start"] - s), words[i]["start"] > s))
    else:
        slack = 0.05 if clip.get("hook_aligned") else 0.5
        after = [i for i, w in enumerate(words) if w["start"] >= s - slack]
        if not after:
            return None
        si = after[0]
    t0 = words[si]["start"]

    # 2. End window: at least min_len, at most max_len, and not far past the proposed end
    lo = max(t0 + min_len, e - _END_SEARCH_BACK)
    hi = min(t0 + max_len, max(e, t0 + min_len) + _MAX_EXTENSION)
    if lo > hi:
        lo = t0 + min_len
    in_window = [i for i in range(si + 1, len(words)) if lo <= words[i]["end"] <= hi]
    if not in_window:
        return _fit_without_words(clip, s, e, min_len, max_len, video_duration)

    target = min(max(e, lo), hi)
    sentence = [i for i in in_window if flags[i]]
    if sentence:
        ei = min(sentence, key=lambda i: abs(words[i]["end"] - target))
    else:
        # No sentence edge nearby: end at the clearest pause near the proposed end,
        # avoiding conjunctions/prepositions and words followed by a comma
        def pause(i: int) -> float:
            nxt = words[i + 1]["start"] if i + 1 < len(words) else words[i]["end"] + 1.0
            bad = words[i]["word"].endswith(",") or _bare(words[i]["word"]) in _NO_END_WORDS
            return (nxt - words[i]["end"]) - (1.0 if bad else 0.0) - 0.02 * abs(words[i]["end"] - target)
        ei = max(in_window, key=pause)

    start = max(0.0, t0 - _START_PAD)
    if si > 0:
        start = max(start, words[si - 1]["end"])
    end = words[ei]["end"] + _END_PAD
    if ei + 1 < len(words):
        end = min(end, words[ei + 1]["start"])
    end = min(end, video_duration)
    if end - start < min_len - 0.5 or end - start > max_len + 1.0:
        return None

    out = dict(clip)
    out.pop("hook_aligned", None)
    out["start"] = round(start, 2)
    out["end"] = round(end, 2)
    out["ends_on_sentence"] = bool(flags[ei])
    if not isinstance(clip.get("hook_text"), str) or not clip.get("hook_text"):
        out["hook_text"] = " ".join(w["word"] for w in words[si:si + 14])
    return out


def _fit_without_words(clip: dict, s: float, e: float, min_len: float, max_len: float, dur: float) -> dict | None:
    s = max(0.0, s)
    e = min(e, dur)
    if e - s > max_len:
        e = s + max_len
    if e - s < min_len:
        e = min(dur, s + min_len)
        if e - s < min_len:
            s = max(0.0, e - min_len)
    if e - s < min_len - 0.5:
        return None
    out = dict(clip)
    out["start"], out["end"] = round(s, 2), round(e, 2)
    out["ends_on_sentence"] = False
    return out


def _overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def resolve_overlaps(
    clips: list[dict],
    words: list[dict],
    min_len: float,
    max_len: float,
    video_duration: float,
    max_overlap: float,
    segment_ends: list[float] | None = None,
) -> list[dict]:
    """
    Accepts clips from the highest score down. A clip that overlaps an accepted one by more than
    `max_overlap` seconds is trimmed to the free part (re-snapped to sentences); if the free part is
    too short, it is dropped.
    """
    accepted: list[dict] = []
    for clip in sorted(clips, key=lambda c: c.get("score", 0), reverse=True):
        cur: dict | None = clip
        for _ in range(3):
            if cur is None:
                break
            clash = next((a for a in accepted if _overlap(cur, a) > max_overlap), None)
            if clash is None:
                break
            # Keep the larger free side of the clip
            left = clash["start"] - cur["start"]
            right = cur["end"] - clash["end"]
            if max(left, right) < min_len:
                cur = None
                break
            trimmed = dict(cur)
            if right >= left:
                trimmed["start"] = clash["end"]
            else:
                trimmed["end"] = clash["start"]
            cur = snap_clip(trimmed, words, min_len, max_len, video_duration, segment_ends)
        else:
            cur = None
        if cur is not None and all(_overlap(cur, a) <= max_overlap for a in accepted):
            accepted.append(cur)
        else:
            log.info(f"Dropped overlapping clip {clip.get('title')!r} ({clip['start']:.1f}–{clip['end']:.1f}s)")
    return accepted


# «Склеювати сусідні»: Gemini (or the overlap trimming) often cuts one conversation into pieces that
# follow each other with no gap; such pieces become one clip while it stays within max_len.
MERGE_GAP = 2.0


def merge_adjacent(clips: list[dict], max_len: float, gap: float = MERGE_GAP) -> list[dict]:
    """Joins clips that start at most `gap` s after the previous one ends, up to `max_len` together.
    The joined clip keeps the first clip's opening (hook_text) and the stronger clip's title and score."""
    out: list[dict] = []
    for c in sorted(clips, key=lambda c: float(c["start"])):
        if out:
            p = out[-1]
            if float(c["start"]) - float(p["end"]) <= gap and float(c["end"]) - float(p["start"]) <= max_len:
                best = c if c.get("score", 0) > p.get("score", 0) else p
                joined = {**best, "start": p["start"], "end": c["end"], "merged": int(p.get("merged", 1)) + 1}
                for key in ("hook_text", "starts_on_sentence"):
                    if key in p:
                        joined[key] = p[key]
                for key in ("ends_on_sentence",):
                    if key in c:
                        joined[key] = c[key]
                out[-1] = joined
                continue
        out.append(dict(c))
    return out


# ─── Pipeline ────────────────────────────────────────────────────────────────

def refine_clips(
    clips: list[dict],
    words: list[dict] | None,
    video_duration: float,
    count: int,
    min_len: float,
    max_len: float,
    max_overlap: float = 2.0,
    segments: list[dict] | None = None,
    merge: bool = False,
) -> list[dict]:
    """
    Full post-processing pipeline. Returns at most `count` clips, sorted by start time.
    merge: clips that follow each other almost without a gap become one clip (clips.merge_adjacent).
    """
    w = _clean_words(words)
    seg_ends = [float(sg["end"]) for sg in (segments or []) if isinstance(sg, dict) and "end" in sg]
    prepared: list[dict] = []
    dropped_category = 0
    for c in clips:
        category = str(c.get("category") or "content").strip().lower()
        if category in NON_CONTENT_CATEGORIES:
            dropped_category += 1
            continue
        score = rubric_score(c)
        if score is not None:
            c = {**c, "score": score}
        snapped = snap_clip(c, w, min_len, max_len, video_duration, seg_ends)
        if snapped is not None:
            prepared.append(snapped)

    result = resolve_overlaps(prepared, w, min_len, max_len, video_duration, max_overlap, seg_ends)
    if merge:
        result = merge_adjacent(result, max_len)
    result.sort(key=lambda c: c.get("score", 0), reverse=True)
    result = result[:count]
    result.sort(key=lambda c: c["start"])
    log.info(
        f"Clip refinement: {len(clips)} proposed → {dropped_category} intro/outro/ads dropped → "
        f"{len(prepared)} snapped → {len(result)} kept (target {count}, {min_len:.0f}–{max_len:.0f}s, "
        f"max overlap {max_overlap:.0f}s)"
    )
    return result



def clip_text(clip: dict, words: list[dict] | None) -> str:
    """The words spoken inside the clip, as one line."""
    s, e = float(clip["start"]), float(clip["end"])
    return " ".join(str(w.get("word", "")).strip() for w in (words or [])
                    if s - 0.05 <= float(w.get("start", -1)) < e).strip()


# ─── Long stories: where to cut one into two parts ───────────────────────────

STORY_PART_MIN = 15.0  # neither part of a story may be shorter


def story_split(start: float, end: float, words: list[dict] | None,
                segment_ends: list[float] | None = None) -> float:
    """
    The moment to cut a story into «Частина 1» and «Частина 2»: a sentence end close to the middle
    (between 35 % and 65 % of the story), the one with the longest pause after it. Without words
    the middle. Always leaves at least STORY_PART_MIN seconds on each side.
    """
    start, end = float(start), float(end)
    dur = end - start
    mid = start + dur / 2
    if dur < 2 * STORY_PART_MIN:
        return round(mid, 2)
    lo = max(start + STORY_PART_MIN, start + dur * 0.35)
    hi = min(end - STORY_PART_MIN, start + dur * 0.65)
    w = [x for x in _clean_words(words) if start <= x["start"] and x["end"] <= end]
    if len(w) < 2:
        return round(mid, 2)
    flags = _end_flags(w, segment_ends)
    best: tuple[float, float] | None = None  # (rank, time)
    for i in range(len(w) - 1):
        if not flags[i]:
            continue
        gap = w[i + 1]["start"] - w[i]["end"]
        t = w[i]["end"] + min(gap, 0.6) / 2  # inside the pause, never in the next word
        if not lo <= t <= hi:
            continue
        rank = min(gap, 1.5) - abs(t - mid) / dur  # a real pause first, then closeness to the middle
        if best is None or rank > best[0]:
            best = (rank, t)
    return round(best[1] if best else mid, 2)


def clamp_split(split: float | None, start: float, end: float) -> float | None:
    """A saved cut that still fits the story's (maybe re-trimmed) bounds, else None (recompute)."""
    if split is None:
        return None
    try:
        s = float(split)
    except (TypeError, ValueError):
        return None
    if end - start < 2 * STORY_PART_MIN or not (start + STORY_PART_MIN <= s <= end - STORY_PART_MIN):
        return None
    return round(s, 2)


def split_points(start: float, end: float, words: list[dict] | None, parts: int,
                 segment_ends: list[float] | None = None) -> list[float] | None:
    """
    Cuts that divide a clip into `parts` (2–3) roughly equal pieces, each at a sentence end with a real pause
    (within ±15 % of the clip around the even position; the even position itself without words).
    None when a piece would be shorter than STORY_PART_MIN.
    """
    start, end = float(start), float(end)
    dur = end - start
    if parts < 2 or dur < parts * STORY_PART_MIN:
        return None
    w = [x for x in _clean_words(words) if start <= x["start"] and x["end"] <= end]
    flags = _end_flags(w, segment_ends) if len(w) >= 2 else []
    cuts: list[float] = []
    prev = start
    for k in range(1, parts):
        target = start + dur * k / parts
        lo = max(prev + STORY_PART_MIN, target - dur * 0.15)
        hi = min(end - STORY_PART_MIN * (parts - k), target + dur * 0.15)
        best: tuple[float, float] | None = None
        for i in range(len(w) - 1):
            if not flags[i]:
                continue
            gap = w[i + 1]["start"] - w[i]["end"]
            t = w[i]["end"] + min(gap, 0.6) / 2
            if not lo <= t <= hi:
                continue
            rank = min(gap, 1.5) - abs(t - target) / dur
            if best is None or rank > best[0]:
                best = (rank, t)
        cut = best[1] if best else min(max(target, lo), hi)
        cuts.append(round(cut, 2))
        prev = cut
    return cuts if valid_cuts(cuts, start, end) else None


def valid_cuts(cuts: list[float], start: float, end: float, min_len: float = STORY_PART_MIN) -> bool:
    """Increasing cuts inside the clip, every piece at least `min_len` long."""
    edges = [float(start), *[float(c) for c in cuts], float(end)]
    return len(cuts) >= 1 and all(b - a >= min_len - 1e-6 for a, b in zip(edges, edges[1:]))
