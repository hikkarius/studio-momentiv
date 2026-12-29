"""
start_check.py — «Без початку незрозуміло»: clips whose opening makes no sense without the talk before them.

One extra Gemini pass over the finished clips of an interview or podcast. For each clip the model reads the clip
and ~45 s of talk before it, says how lost a new viewer is (0–3), what is missing, and from which earlier phrase
the clip would be clear. The studio only shows the label and the «Почати раніше» button: it never moves a bound.

Bench of 2026-12-23 (104 random clips, 8 videos, 2 runs): in interviews 10–13 of 18 unclear clips found and 2–3
of 52 labels plainly wrong; on dating, quiz and prank shows the author did not agree with the labels, so the check
runs for ordinary talks only (see job_runner). thinking_level minimal found far fewer clips, so this pass asks
for «high». A failure never stops the analysis: those clips only say «Початок не перевірено».
"""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from clip_refiner import _clean_words, _end_flags

log = logging.getLogger("shorts_core")

BATCH = 14               # clips per request
CONTEXT_SEC = 45.0       # talk before the clip shown to the model
MAX_EARLIER_SEC = 30.0   # a suggested start further back was usually wrong: the label stays, without the button
RETRY_AFTER_SEC = 4.0    # Gemini answered 503: such a spike often passes in seconds, so the batch gets one more try
REQUEST_TIMEOUT_MS = 30_000  # an answer takes 5–14 s; a stuck request must not hold the analysis
LOST_FROM = 2            # 0 clear, 1 clears up by itself, 2 the viewer is lost, 3 makes no sense
MAX_PHRASE_CHARS = 400
MAX_MISSING_CHARS = 90
START_PAD_SEC = 0.12     # the same lead-in as a click on a word in the editor

SCHEMA: dict = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "n": {"type": "integer"}, "lost": {"type": "integer"},
            "missing": {"type": "string"}, "first": {"type": "integer"},
        },
        "required": ["n", "lost", "missing", "first"],
    },
}

RULE = """Ти — редактор Shorts/Reels. Нижче готові кліпи, вирізані з довгого відео. Глядач бачить ЛИШЕ кліп (рядки з «*») і не чув того, що було до нього (рядки без «*»).
Для кожного кліпу виріши, чи зрозумілий його початок. Оцінка "lost" — наскільки глядач губиться в перші 10 секунд:
0 — усе зрозуміло: початок сам ставить питання або вводить тему;
1 — дрібниці бракує, але за кілька секунд із самого кліпу стає ясно, про що мова;
2 — губиться: звучить відповідь без питання, або «він», «вона», «це», «там» без пояснення, і в перші 10 секунд це не прояснюється;
3 — без попередньої розмови кліп узагалі не має сенсу.
Будь стриманим: 2 і 3 став лише тоді, коли звичайний глядач справді не зрозуміє. Живий початок посеред розмови сам по собі не помилка.
"missing" — для 2 і 3: чого бракує, до 8 слів українською, просто («не чути питання ведучого», «незрозуміло, хто така вона»); для 0 і 1 порожній рядок.
"first" — для 2 і 3: номер фрази перед кліпом, з якої треба почати, щоб стало зрозуміло; бери НАЙБЛИЖЧУ до кліпу, якої досить (зазвичай саме питання або речення, де названо, про кого мова). Для 0 і 1 — номер першої фрази кліпу.
"""


def split_phrases(words: Any, segments: Any) -> list[dict]:
    """The transcript as phrases {start, end, text}; start leaves a short lead-in but never cuts the word before."""
    w = _clean_words(words)
    ends = [float(s["end"]) for s in segments or [] if isinstance(s, dict) and "end" in s]
    flags = _end_flags(w, ends) if w else []
    out, a = [], 0
    for i, last in enumerate(flags):
        if last:
            before = w[a - 1]["end"] if a else 0.0
            out.append({"start": max(before, w[a]["start"] - START_PAD_SEC, 0.0), "end": w[i]["end"],
                        "text": " ".join(x["word"] for x in w[a:i + 1])})
            a = i + 1
    return out


def _clip_phrases(phrases: list[dict], start: float, end: float) -> list[int]:
    return [i for i, p in enumerate(phrases) if p["end"] > start + 0.3 and p["start"] < end - 0.4]


def build_prompt(clips: list[dict], phrases: list[dict]) -> str:
    out = [RULE]
    for n, c in enumerate(clips, 1):
        inside = _clip_phrases(phrases, float(c["start"]), float(c["end"]))
        first = inside[0] if inside else len(phrases)
        before = [i for i in range(first) if phrases[i]["end"] > float(c["start"]) - CONTEXT_SEC]
        out.append(f"\nКЛІП {n}")
        for i in (before if inside else []) + inside:
            text = re.sub(r"(.{1,4}?)\1{8,}", r"\1\1", phrases[i]["text"])[:MAX_PHRASE_CHARS]  # «ахахаха…» for a minute
            out.append(f"{'*' if i >= first else ' '}[{i}] {text}")
    out.append('\nПоверни ВИКЛЮЧНО JSON масив для всіх кліпів: [{"n": 1, "lost": 0, "missing": "", "first": номер фрази}]')
    return "\n".join(out)


def read_answer(answer: Any, clips: list[dict], phrases: list[dict]) -> dict[int, dict]:
    """Model answer → {position in clips: {"missing", "at", "start"?}} for the unclear clips only.
    at: the clip start the label was given for (the editor hides the label once the start is moved);
    start: where «Почати раніше» goes, absent when there is no sensible earlier phrase."""
    found: dict[int, dict] = {}
    for d in answer if isinstance(answer, list) else []:
        try:
            i, lost, first = int(d["n"]) - 1, int(d["lost"]), int(d["first"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= i < len(clips) or lost < LOST_FROM:
            continue
        at = float(clips[i]["start"])
        note = {"missing": str(d.get("missing") or "").strip().rstrip(".")[:MAX_MISSING_CHARS], "at": round(at, 2)}
        if 0 <= first < len(phrases) and 0.5 < at - phrases[first]["start"] <= MAX_EARLIER_SEC:
            note["start"] = round(phrases[first]["start"], 2)
        found[i] = note
    return found


def _ask_gemini(prompt: str) -> Any:
    import ai_selector
    client = ai_selector.get_gemini_client()
    last: Optional[Exception] = None
    for model in ai_selector.available_models()[:2]:
        try:
            response = ai_selector._generate(client, model, prompt, SCHEMA, 0.2, thinking_level="HIGH",
                                             timeout_ms=REQUEST_TIMEOUT_MS)
            return json.loads(ai_selector._strip_fences((response.text or "").strip()))
        except Exception as e:
            last = e
            if ai_selector._gemini_error_kind(str(e)) == "quota" and ai_selector._is_daily_quota(str(e)):
                ai_selector.mark_exhausted_today(model)
    raise last or RuntimeError("no Gemini model available")


def _is_overload(e: Exception) -> bool:
    return any(m in str(e).lower() for m in ("503", "unavailable", "overloaded", "high demand"))


def _ask_twice(ask: Callable[[str], Any], prompt: str) -> Any:
    """A second try only after an overload: repeating a quota error (429) would just eat the free quota."""
    try:
        return ask(prompt)
    except Exception as e:
        if not _is_overload(e):
            raise
        log.info(f"Clip start check: Gemini is overloaded, asking again in {RETRY_AFTER_SEC:.0f} s")
        time.sleep(RETRY_AFTER_SEC)
        return ask(prompt)


def mark_unclear(clips: list[dict], words: Any, segments: Any, workers: int = 3,
                 ask: Callable[[str], Any] = _ask_gemini) -> list[dict]:
    """The same clips; the unclear ones get "unclear" (see read_answer). Never raises.
    Clips Gemini did not answer about get {"skipped": their start}: the editor says so instead of looking fine."""
    try:
        phrases = split_phrases(words, segments)
        order = sorted(range(len(clips)), key=lambda i: float(clips[i]["start"]))
        batches = [order[i:i + BATCH] for i in range(0, len(order), BATCH)]
        if not phrases or not batches:
            return clips

        def one(batch: list[int]) -> dict[int, dict]:
            part = [clips[i] for i in batch]
            try:
                return {batch[k]: v for k, v in read_answer(_ask_twice(ask, build_prompt(part, phrases)), part, phrases).items()}
            except Exception as e:
                log.warning(f"Clip start check: {len(batch)} clips skipped ({e})")
                return {i: {"skipped": round(float(clips[i]["start"]), 2)} for i in batch}

        notes: dict[int, dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batches))), thread_name_prefix="start") as pool:
            for r in pool.map(one, batches):
                notes.update(r)
        unclear = sum("at" in n for n in notes.values())
        log.info(f"Clip start check: {unclear} of {len(clips)} clips are unclear without the talk before them")
        return [{**c, "unclear": notes[i]} if i in notes else c for i, c in enumerate(clips)]
    except Exception as e:
        log.warning(f"Clip start check skipped ({e})")
        return clips
