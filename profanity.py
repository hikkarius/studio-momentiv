"""
profanity.py — swear words and platform-risky words in a clip: find them, mute them, mask them in captions.

Whisper gives every word its own time. A flagged word becomes a «mute»: [start, end, kind] in absolute video
seconds, kind = "swear" (мат) | "risky" (drugs, killing… the things TikTok and YouTube punish) | "own"
(marked by hand). The mutes live on the clip like the pause cuts do, with an on/off switch, and the sound is
silenced (not cut) on the final timeline, so the picture and the subtitles stay in step.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

Mute = Tuple[float, float, str]
KINDS = ("swear", "risky", "own")
PAD_BEFORE = 0.04  # Whisper times are rough: a little room on both sides so no syllable leaks out
PAD_AFTER = 0.08
MIN_LEN = 0.12
KEEP_EDGE = 0.13  # a muted word keeps only a hint of its start and end (13% each): the middle goes, the word is still guessable

# Words are matched whole, in a flattened alphabet (see _norm): і ї ы → и, є э ё → е, ґ → г, no apostrophes.
_SWEAR = [
    r"(?:на|по|до|за|о|от|вы|ни|пере|под|при|роз|раз|разъ|ху)?ху(?:й|я|е|ю|и|ев|ил|ил)\w*",  # хуй, нахуй, хуйня, хуєсос
    r"\w{0,3}пизд\w*",
    r"(?:за|по|на|от|вы|объ|у|до|про|раз|рас|под|при|пере|об|ото|с)?(?:е|йи)б(?:а|о|у|и|л|н|т|ш)\w*",  # ебать, заїбав, ебаный, ебу
    r"бля(?:д\w*|т|ха|х)?",
    r"су(?:ка|ки|ку|ко|ке|кой|чка|чки|чку|чий|чье|чьи|чара|чары)", r"сучар\w*",
    r"муда(?:к|ки|ка|ков|кам|ком|ку|чь\w*)", r"мудил\w*", r"мудоз\w*",
    r"залуп\w*", r"гандон\w*", r"гондон\w*", r"шлюх\w*", r"курв\w*", r"шалав\w*",
    r"пидор\w*", r"пидар\w*", r"педик\w*", r"пидрил\w*",
    r"говн\w*", r"гавн\w*", r"дерьм\w*", r"срат\w*", r"срак\w*", r"сран\w*",
    r"жоп\w*", r"дроч\w*", r"ублюд\w*", r"мраз\w*", r"сволоч\w*", r"сволот\w*", r"падл\w*",
    r"(?:на|по|за|ни|о|от)?хер(?:ня\w*|ов\w*|а|у|ом|ачи\w*|ить|ит|ну\w*)?", r"трах(?:ать|аю\w*|нул\w*|нуть|ну\w*)",
    r"чмо", r"чмош\w*",
    # English
    r"f+u+c+k\w*", r"motherf\w*", r"shit(?:s|ty|ting|head|hole|ter|ted)?", r"bullshit\w*", r"bitch\w*", r"cunt\w*",
    r"asshole\w*", r"dickhead\w*", r"whore\w*", r"slut\w*", r"nigg(?:er|a)\w*", r"fag(?:got)?s?", r"bastards?",
    r"pussy", r"wanker\w*",
]
_RISKY = [
    r"вбив\w*", r"вбил\w*", r"убил\w*", r"вбит\w*", r"вбий\w*", r"вбиств\w*", r"убий\w*", r"убит\w*", r"убив\w*", r"убиват\w*", r"убью", r"убьют",
    r"самогубств\w*", r"самоубийств\w*", r"су(?:й)?ицид\w*",
    r"наркот\w*", r"наркоман\w*", r"геро(?:й)?ин\w*", r"кокаин\w*", r"амфетамин\w*", r"метамфетамин\w*", r"фентанил\w*",
    r"марихуан\w*", r"каннабис\w*", r"канабис\w*", r"гашиш\w*", r"спайс\w*", r"мефедрон\w*", r"метадон\w*",
    r"терорист\w*", r"теракт\w*", r"терроризм\w*", r"тероризм\w*", r"вибухов\w*", r"взрывчат\w*", r"бомб\w*",
    r"згвалт\w*", r"гвалтув\w*", r"изнасилов\w*", r"порно\w*", r"порн\w*",
    # English
    r"kill(?:s|ed|ing|er|ers)?", r"murder\w*", r"suicid\w*", r"rap(?:e|ed|es|ing|ist|ists)", r"cocaine", r"heroin",
    r"meth", r"methamphetamine", r"fentanyl", r"marijuana", r"overdos\w*", r"terroris\w*", r"bombs?", r"porn\w*",
    r"drugs?", r"weed",
]
_SWEAR_RE = re.compile("|".join(f"(?:{p})" for p in _SWEAR))
_RISKY_RE = re.compile("|".join(f"(?:{p})" for p in _RISKY))
# real words that look like a swear word to the patterns above
_SAFE = {"ебола", "ебол", "ебони", "ебон"}

_TR = str.maketrans({"і": "и", "ы": "и", "є": "е", "э": "е", "ё": "е", "ґ": "г", "ъ": "", "ь": "", "’": "", "'": "", "ʼ": ""})
_LETTERS = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)


def _norm(word: Any, yi: str = "и") -> str:
    """Flattened word; «ї» is read as «и» (хуї) or as «йи» (їбати), the caller tries both."""
    core = _LETTERS.match(str(word or "").strip())
    s = (core.group(2) if core else str(word or "")).lower().replace("ї", yi).translate(_TR)
    return re.sub(r"[^a-zа-я0-9]", "", s)


def classify(word: Any) -> Optional[str]:
    """«swear», «risky» or None for one transcript word."""
    forms = {_norm(word, "и"), _norm(word, "йи")}
    forms = {w for w in forms if (len(w) >= 3 or w == "чмо") and w not in _SAFE}
    if any(_SWEAR_RE.fullmatch(w) for w in forms):
        return "swear"
    if any(_RISKY_RE.fullmatch(w) for w in forms):
        return "risky"
    return None


# Spanish, only for the tab «Перевірка»: it points at the words, the author decides. Search, subtitles and «Заглушити мат» do not use it.
_ES_SWEAR = re.compile("|".join(f"(?:{p})" for p in [
    r"put[ao]s?", r"mierdas?", r"pendej\w*", r"vergas?", r"ching(?:a|ar|ad[ao]s?|as|o|on|ona|ue|uen|ues)", r"cabron(?:es|a|as)?",
    r"culer[ao]s?", r"joder", r"jodid[ao]s?", r"mamadas?", r"follar\w*", r"cojones", r"marico?n(?:es)?", r"zorras?", r"perras?",
]))
_ES_RISKY = re.compile("|".join(f"(?:{p})" for p in [
    r"mat(?:ar|arl[aeo]s?|arme|arte|arse|aron|ado|ados|ando|aste|are|aria)", r"asesin\w*", r"suicid\w*", r"homicid\w*",
    r"drog(?:as?|ad[ao]s?|adict\w*|arse|arme)", r"narco\w*", r"cocaina", r"heroina", r"marihuana", r"mota", r"metanfetamina\w*", r"fentanilo",
    r"viol(?:ar|arl[ao]s?|aron|acion|aciones|ador|adores|ad[ao]s?)", r"porno\w*", r"terroris\w*", r"bombas?",
]))
CHECK_LANGS = ("uk", "ru", "en", "es")  # the languages these lists know


def classify_for_check(word: Any, lang: str = "") -> Optional[str]:
    """Like classify(), and also Spanish when the video is in Spanish."""
    kind = classify(word)
    if kind or lang != "es":
        return kind
    s = unicodedata.normalize("NFD", str(word or "").lower())
    s = re.sub(r"[^a-z]", "", "".join(ch for ch in s if not unicodedata.combining(ch)))
    return "swear" if _ES_SWEAR.fullmatch(s) else "risky" if _ES_RISKY.fullmatch(s) else None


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


def core_span(a: float, b: float) -> Tuple[float, float]:
    """The middle of a word [a, b]: its start and end stay audible (the listener guesses the word), the core is silenced.
    A short word still gets at least MIN_LEN of silence, centred."""
    d = b - a
    ca, cb = a + d * KEEP_EDGE, b - d * KEEP_EDGE
    if cb - ca < MIN_LEN:
        mid = (a + b) / 2
        ca, cb = mid - MIN_LEN / 2, mid + MIN_LEN / 2
    return ca, cb


def find_flagged(words: Sequence[Dict[str, Any]], start: float, end: float, include_risky: bool = True) -> List[Mute]:
    """Muted spans for every flagged word inside [start, end] (absolute seconds), merged and padded."""
    out: List[Mute] = []
    for w in words or []:
        try:
            a, b = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if b <= start or a >= end:
            continue
        kind = classify(w.get("word"))
        if kind is None or (kind == "risky" and not include_risky):
            continue
        ca, cb = core_span(a, b)
        out.append((ca, cb, kind))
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
    return f"volume=enable='{cond}':volume=0"


def mask_caption_words(words: Sequence[Dict[str, Any]], mutes: Sequence[Mute], start: float = 0.0) -> List[Dict[str, Any]]:
    """Caption words with the muted ones starred out. `mutes` and the words must be on the same clock (start = offset added to the words)."""
    out = []
    for w in words:
        a, b = float(w.get("start", 0)) + start, float(w.get("end", 0)) + start
        mid = (a + b) / 2
        hit = any(ma <= mid <= mb or (a < mb and b > ma and min(b, mb) - max(a, ma) >= 0.5 * (b - a)) for ma, mb, *_ in mutes)
        out.append({**w, "raw": w.get("word"), "word": mask_word(w.get("word")), "muted": True} if hit else w)
    return out
