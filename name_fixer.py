"""
name_fixer.py — «Виправити імʼя в усьому відео» (word menu, step 1).

Whisper hears a surname differently every time (Бєдняков → Підняков, Пєдняков, Бідняков). The author clicks one
wrong spelling and types the right one; the studio lists every similar word of the video and the author unticks
the ones that are something else. No Gemini: measured on 15 videos, it «fixed» about 90 right words by itself.
The corrections are kept next to the transcript ("names" in the cache file, see transcription.py) and put in on
reading, so the words Whisper heard stay as they were and Ctrl+Z only takes a correction away.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

MIN_LOOKALIKE = 0.75   # sounds this similar to the right or to the clicked spelling: offered in the list
SURE_LOOKALIKE = 0.85  # this similar, and the name is not short: ticked from the start
SURE_LENGTH = 5
MAX_OFFERED = 12
VOWELS = "аеєиіїоуюяьйaeiouáéíóú"
_SAME_SOUND = str.maketrans("иыїєэёщґáéíóúü", "іііеееш" + "гaeiouu")
_CASES_A = ("а", "я", "и", "і", "ї", "у", "ю", "ою", "ею", "єю", "о", "е", "є")       # Стася → Стасю
_CASES = ("", "а", "я", "у", "ю", "ом", "ем", "єм", "ові", "еві", "єві", "і", "ї", "е")  # Мірзоян → Мірзояна
_CASES_Y = ("ий", "ій", "ого", "ому", "им", "ім", "а", "ої", "у", "ою")                # Зеленський → Зеленського


def letters(w: str) -> str:
    """The word without punctuation around it (inner apostrophes and hyphens stay)."""
    return re.sub(r"^[\W_]+|[\W_]+$", "", w, flags=re.U)


def _stem(name: str) -> str:
    """The part of the name that stays the same in every case."""
    if re.search(r"[иі]й$", name) and len(name) > 5:
        return name[:-2]
    return name[:-1] if len(name) > 3 and name[-1].lower() in VOWELS else name


def _endings(name: str) -> Tuple[str, ...]:
    """Case endings the name can have; none for Spanish and other Latin names and for Гаррі, Кріштіану."""
    if not re.search(r"[а-яіїєґ]$", name.lower()):
        return ()
    if re.search(r"[иі]й$", name) and len(name) > 5:
        return _CASES_Y
    if name[-1] in "ая":
        return _CASES_A
    if name[-1] == "о":
        return ("о",) + _CASES[1:]
    return () if name[-1] in "иіїуюеє" else _CASES


def _is_form_of(word: str, name: str) -> bool:
    """The word is the listed name already, maybe in another case (Мірзоян → Мірзояна)."""
    return word == name or (word.startswith(_stem(name)) and word[len(_stem(name)):] in _endings(name))


def _is_short_or_long_form(word: str, name: str) -> bool:
    """Liz for Lizbeth, Роман for Рома: what was really said, not a mistake."""
    w, n = word.lower(), name.lower()
    return n.startswith(w) or (w.startswith(_stem(n)) and bool(_endings(name)))


def _sound(word: str) -> str:
    """The word the way it sounds: accents, doubled letters and и/і, є/е, щ/ш do not count."""
    w = word.lower().translate(_SAME_SOUND)
    return re.sub(r"(.)\1+", r"\1", w)


def similarity(word: str, name: str) -> Tuple[float, str]:
    """(how much the word sounds like the name, its case ending aside; the name in the word's case)."""
    w, s = _sound(word), _sound(_stem(name))
    best = (0.0, 0)
    for e in range(0, 4):
        if e and len(w) - e < 2:
            break
        r = difflib.SequenceMatcher(None, s, w[:len(w) - e] if e else w, autojunk=False).ratio()
        best = max(best, (r, -e))
    ending = word[len(word) + best[1]:] if best[1] else ""
    return best[0], _stem(name) + ending if ending in _endings(name) else name


def base_form(clicked: str, right: str) -> str:
    """The typed name without its case ending when the clicked word stands in the same case:
    «Біднякову» typed as «Бєднякову» is «Бєдняков», so that «Підняков» does not become «Бєднякову»."""
    for e in ("ові", "еві", "єві", "ого", "ому", "ом", "ем", "єм", "у", "ю", "а"):
        if not (right.endswith(e) and clicked.endswith(e)) or len(right) - len(e) < 3:
            continue
        stem = right[:-len(e)]
        if e in ("ого", "ому"):
            return stem + "ий"
        if e == "а":  # Анна is a name as it is; Беднякова is a surname in another case
            return stem if re.search(r"(ов|єв|ев|ян|ук|юк|ак|як)$", stem) and len(stem) > 5 else right
        if e == "у" and re.search(r"(іан|[аеиіоу])$", stem):  # Кріштіану never changes
            return right
        return stem
    return right


def find_lookalikes(words: Sequence[Mapping[str, Any]], clicked: str, right: str) -> List[Dict[str, Any]]:
    """[{was, now, count, sure}]: the clicked spelling first, then the similar ones, the most similar first.
    `now` is the right name in the case of that word; `sure` = ticked from the start."""
    count: Dict[str, int] = {}
    for w in words:
        t = letters(str(w.get("word", "")))
        if t:
            count[t] = count.get(t, 0) + 1
    out = [{"was": clicked, "now": right, "count": count.get(clicked, 0), "sure": True}]
    name = base_form(clicked, right)
    scored = []
    for t, n in count.items():
        if t in (clicked, right) or len(t) < 3 or not t[0].isupper():
            continue
        if _is_form_of(t, name) or _is_short_or_long_form(t, name):
            continue  # right already, or another form of the name (Роман, Рома)
        like, now = similarity(t, name)
        best = max(like, similarity(t, clicked)[0])
        # a word the video also has in lower case is an ordinary word at the start of a sentence
        if now == t or best < (SURE_LOOKALIKE if t.lower() in count else MIN_LOOKALIKE):
            continue
        sure = best >= SURE_LOOKALIKE and len(name) >= SURE_LENGTH and t.lower() not in count
        scored.append((sure, best, n, {"was": t, "now": now, "count": n, "sure": sure}))
    scored.sort(key=lambda x: (-x[0], -x[1], -x[2]))
    return out + [x[3] for x in scored[:MAX_OFFERED]]


def merge(saved: Mapping[str, str], new: Mapping[str, str]) -> Dict[str, str]:
    """Saved corrections plus new ones. The author sees corrected words, so correcting «Бедняков» again
    also changes where the words corrected to it before lead."""
    out = {was: new.get(now, now) for was, now in saved.items()}
    for was, now in new.items():
        out.setdefault(was, now)
    return {was: now for was, now in out.items() if was != now}


def fix_word(word: str, names: Mapping[str, str]) -> str:
    """The word with its name spelled right; punctuation and spaces around it stay."""
    core = letters(word)
    now = names.get(core) if core else None
    return word.replace(core, now, 1) if now else word


def apply(segments: Sequence[Mapping[str, Any]], words: Sequence[Mapping[str, Any]],
          names: Mapping[str, str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(segments, words) with the corrections in: copies, the timing never moves."""
    return (
        [{**s, "text": re.sub(r"\S+", lambda m: fix_word(m.group(), names), str(s.get("text", "")))} for s in segments],
        [{**w, "word": fix_word(str(w.get("word", "")), names)} for w in words],
    )
