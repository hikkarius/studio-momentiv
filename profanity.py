"""
profanity.py — swear words and platform-risky words in a clip: find them, mute them, mask them in captions.

Whisper gives every word its own time. A flagged word becomes a «mute»: [start, end, kind] in absolute video
seconds, kind = "swear" (мат) | "risky" (a delicate topic: drugs, killing… what TikTok and YouTube punish) | "own"
(marked by hand). The mutes live on the clip like the pause cuts do, with an on/off switch, and the sound is
silenced (not cut) on the final timeline, so the picture and the subtitles stay in step.
The words themselves, by language and topic, are in swear_lists.py.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import swear_lists

Mute = Tuple[float, float, str]
KINDS = ("swear", "risky", "own")
PAD_BEFORE = 0.04  # Whisper times are rough: a little room on both sides so no syllable leaks out
PAD_AFTER = 0.08
MIN_LEN = 0.12
KEEP_EDGE = 0.13  # a muted word keeps only a hint of its start and end (13% each): the middle goes, the word is still guessable

_TR = str.maketrans({"і": "и", "ы": "и", "є": "е", "э": "е", "ё": "е", "ґ": "г", "ъ": "", "ь": "", "ł": "l", "ß": "ss", "œ": "oe", "æ": "ae"})
_APOSTROPHES = re.compile("[’'ʼ`´]")
_LETTERS = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)
_SAFE = re.compile("|".join(swear_lists.SAFE))
_ACCENT = re.compile("[\u00df-\u024f]")


def _flat(s: str, yi: str = "и") -> str:
    """One spelling for a word and for a pattern: і ї ы → и, є э ё → е, ґ → г, no ь ъ, «cuánto» → «cuanto».
    «ї» is read as «и» (хуї) or as «йи» (їбати), the caller tries both."""
    s = s.lower().replace("ї", yi).translate(_TR)
    return re.sub("[\u00c0-\u024f]", lambda m: unicodedata.normalize("NFD", m.group())[0], s)


def _forms(word: Any) -> Tuple[Set[str], Set[str]]:
    """The spellings of one transcript word to look up: (flattened, as written). «l'assassin» and «піф-паф» are looked up by parts too."""
    core = str(word or "").strip().lower()
    if re.search("[а-я]", core):
        core = _APOSTROPHES.sub("", core)  # «заї'бав» is one word, «who're» is two
    parts = {re.sub(r"\W+", "", core) if not _APOSTROPHES.search(core) else "", *re.split("[-’'ʼ`´]", core)}
    parts = {re.sub(r"[\W\d_]+", "", p) for p in parts} - {""}
    return {_flat(p, yi) for p in parts for yi in ("и", "йи")}, parts


@lru_cache(maxsize=None)
def _patterns(lang: str) -> List[Tuple[str, Any, Any]]:
    """[(kind of list, regex for flattened words, regex for words as written)] of a language; the swear words go first."""
    lists = swear_lists.BY_LANGUAGE.get(lang or "uk", swear_lists.OTHER)
    out = []
    for name in (swear_lists.SWEAR, *swear_lists.TOPICS):
        found = [p for part in lists for p in part.get(name, [])]
        exact = [p for p in found if _ACCENT.search(p)]
        flat = [_flat(_APOSTROPHES.sub("", p), yi) for p in found if p not in exact for yi in ("и", "йи")]
        out.append((name, *(re.compile("|".join(f"(?:{p})" for p in dict.fromkeys(ps)) or r"(?!)") for ps in (flat, exact))))
    return out


@lru_cache(maxsize=20000)
def _lookup(word: str, lang: str) -> Optional[str]:
    flat, exact = _forms(word)
    if any(_SAFE.fullmatch(w) for w in exact):
        return None
    for name, flat_re, exact_re in _patterns(lang):
        if any(flat_re.fullmatch(w) for w in flat) or any(exact_re.fullmatch(w) for w in exact):
            return name
    return None


# Whisper sometimes censors a word itself: «бл**ть», «пи***», «f*ck», «****». «*music*» is a note, not a word.
_CENSORED = re.compile(r"[^\W\d_]\*+[^\W\d_]|\*{2,}")


def short_lang(lang: Any) -> str:
    return str(lang or "").lower()[:2]


def knows(lang: Any) -> bool:
    """Is there a word list for this language? («uk-ru» counts as «uk».)"""
    return short_lang(lang) in swear_lists.BY_LANGUAGE


def find(word: Any, lang: Any = "") -> Optional[Tuple[str, str]]:
    """(«swear», "") or («risky», topic) for one transcript word of a video in this language, None for an ordinary word."""
    if _CENSORED.search(str(word or "")):
        return "swear", ""
    name = _lookup(str(word or ""), short_lang(lang))
    return None if name is None else ("swear", "") if name == swear_lists.SWEAR else ("risky", name)


def classify(word: Any, lang: Any = "") -> Optional[str]:
    """«swear», «risky» or None for one transcript word."""
    hit = find(word, lang)
    return hit[0] if hit else None


def mask_word(word: Any) -> str:
    """«сука» → «с**а». Punctuation around the word stays."""
    m = _LETTERS.match(str(word or ""))
    if not m:
        return str(word)
    lead, core, tail = m.groups()
    if len(core) <= 1:
        return str(word)
    if len(core) == 2:
        masked = core[0] + "*"
    else:
        masked = core[0] + "*" * (len(core) - 2) + core[-1]
    return lead + masked + tail


def mask_text(text: str, lang: Any = "", topics: Optional[Sequence[str]] = None) -> Tuple[str, List[str]]:
    """A line of text with its swear and delicate words starred out, and those words. topics: as in find_flagged."""
    wanted = set(swear_lists.DEFAULT_TOPICS if topics is None else topics)
    found: List[str] = []

    def star(m: "re.Match[str]") -> str:
        hit = None if "*" in m.group() else find(m.group(), lang)  # already starred out
        if hit is None or (hit[0] == "risky" and hit[1] not in wanted):
            return m.group()
        found.append(_LETTERS.match(m.group()).group(2))
        return mask_word(m.group())
    return re.sub(r"\S+", star, str(text or "")), found


_NAME_PART = re.compile(r"[^\s\\/:?\"<>|,.!;…—–]+")


def mask_file_name(text: str, lang: Any = "") -> str:
    """A title for a file name: swear words hidden with «_», «сука» → «с__а» (Windows forbids «*» in names, so a word
    starred out before is hidden the same way). Delicate topics stay: only swearing is hidden here."""
    def hide(m: "re.Match[str]") -> str:
        word = m.group()
        if _CENSORED.search(word):
            return word.replace("*", "_")
        return mask_word(word).replace("*", "_") if classify(word, lang) == "swear" else word
    return _NAME_PART.sub(hide, str(text or ""))


def core_span(a: float, b: float) -> Tuple[float, float]:
    """The middle of a word [a, b]: its start and end stay audible (the listener guesses the word), the core is silenced.
    A short word still gets at least MIN_LEN of silence, centred."""
    d = b - a
    ca, cb = a + d * KEEP_EDGE, b - d * KEEP_EDGE
    if cb - ca < MIN_LEN:
        mid = (a + b) / 2
        ca, cb = mid - MIN_LEN / 2, mid + MIN_LEN / 2
    return ca, cb


def find_flagged(words: Sequence[Dict[str, Any]], start: float, end: float, lang: Any = "", topics: Optional[Sequence[str]] = None) -> List[Mute]:
    """Muted spans for every flagged word inside [start, end] (absolute seconds), merged and padded.
    topics: the delicate topics to look for (None = all but the war, [] = swearing only)."""
    wanted = set(swear_lists.DEFAULT_TOPICS if topics is None else topics)
    out: List[Mute] = []
    for w in words or []:
        try:
            a, b = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if b <= start or a >= end:
            continue
        hit = find(w.get("word"), lang)
        if hit is None or (hit[0] == "risky" and hit[1] not in wanted):
            continue
        ca, cb = core_span(a, b)
        out.append((ca, cb, hit[0]))
    return normalize_mutes(out, start, end)


def normalize_mutes(raw: Any, start: float, end: float) -> List[Mute]:
    """Cleans user/stored mutes: inside the clip, sorted, overlaps joined (swear wins over risky), too short dropped."""
    items: List[Mute] = []
    for m in raw if isinstance(raw, (list, tuple)) else []:
        try:
            a, b = float(m[0]), float(m[1])
        except (TypeError, ValueError, IndexError):
            continue
        kind = str(m[2]) if len(m) > 2 and str(m[2]) in KINDS else "own"
        a, b = max(a, start), min(b, end)
        if b - a >= 0.03:
            items.append((round(a, 3), round(b, 3), kind))
    items.sort()
    merged: List[Mute] = []
    for a, b, kind in items:
        if merged and a < merged[-1][1]:
            pa, pb, pk = merged[-1]
            if pk != kind and pk != "own" and kind != "own":
                merged[-1] = (pa, a, pk)  # neighbouring words of different kinds: padding must not swallow one into the other
                merged.append((a, b, kind))
            else:
                merged[-1] = (pa, max(pb, b), pk if pk == "swear" or kind != "swear" else kind)
        else:
            merged.append((a, b, kind))
    return [(a, min(end, max(b, a + MIN_LEN)), k) for a, b, k in merged][:300]


def mutes_key(mutes: Sequence[Mute]) -> str:
    return hashlib.sha1(repr([(round(a, 2), round(b, 2)) for a, b, *_ in mutes]).encode()).hexdigest()[:8] if mutes else ""


def on_output_timeline(mutes: Sequence[Mute], start: float, cuts_rel: Optional[Sequence[Tuple[float, float]]] = None) -> List[Tuple[float, float]]:
    """Mutes as seconds from the start of the finished clip (with the cut pauses taken out of the timeline)."""
    import pauses
    out: List[Tuple[float, float]] = []
    for a, b, *_ in mutes:
        ra, rb = a - start, b - start
        if cuts_rel:
            ra, rb = pauses.map_time_clamped(ra, cuts_rel), pauses.map_time_clamped(rb, cuts_rel)
        if rb - ra >= 0.02:
            out.append((round(max(0.0, ra), 3), round(rb, 3)))
    return out


def volume_filter(spans: Sequence[Tuple[float, float]]) -> str:
    """ffmpeg audio filter that silences the spans (output-timeline seconds); empty string when there is nothing to mute."""
    if not spans:
        return ""
    cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans[:300])
    # «enable» is looked at once per audio frame (up to 1024 samples, 46 ms at 22 kHz): short frames keep the silence on the word
    return f"asetnsamples=n=64:p=0,volume=enable='{cond}':volume=0"


def mask_caption_words(words: Sequence[Dict[str, Any]], mutes: Sequence[Mute], start: float = 0.0) -> List[Dict[str, Any]]:
    """Caption words with the muted ones starred out. `mutes` and the words must be on the same clock (start = offset added to the words)."""
    out = []
    for w in words:
        a, b = float(w.get("start", 0)) + start, float(w.get("end", 0)) + start
        mid = (a + b) / 2
        hit = any(ma <= mid <= mb or (a < mb and b > ma and min(b, mb) - max(a, ma) >= 0.5 * (b - a)) for ma, mb, *_ in mutes)
        out.append({**w, "raw": w.get("word"), "word": mask_word(w.get("word")), "muted": True} if hit else w)
    return out
