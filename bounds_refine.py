"""
bounds_refine.py — «Точніші межі для інтерв'ю»: a stronger Gemini model picks again where the best clips start and end.

One extra request per interview or podcast, off by default (gemini.refine_bounds). The model sees the best clips as
numbered phrases with a minute of talk around each one and names the first and the last phrase.

Bench of 2026-12-23/24 (gemini-4-helium, 2 runs, the author's own bounds as the reference): on 4 interviews (34 clips)
both edges within 2 s of his went from 5 to 12 and 11; on dating, quiz and prank shows the bounds got worse, so this
runs for ordinary talks only (see job_runner). A light model changed nothing, so there is no fallback to one:
when the strong model is busy or out of today's limit, the clips keep the bounds they had.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Optional

from start_check import MAX_PHRASE_CHARS, split_phrases

log = logging.getLogger("shorts_core")

TOP_CLIPS = 15            # the best clips by score, all in one request
CONTEXT_SEC = 60.0        # talk before and after a clip shown to the model
END_PAD_SEC = 0.35        # the same tail as in clip_refiner, never into the next word
LEN_SLACK_SEC = 1.0       # the paddings may push a clip a little over the limit
BUDGET_SEC = 240.0        # answers took 37–238 s; after this the analysis goes on without them
MIN_REQUEST_SEC = 45.0    # with less time left another try makes no sense
MAX_TRIES = 3             # per model; the free daily limit is about 20 requests
RETRY_PAUSE_SEC = 15.0    # «overloaded» usually passes on the second or third try

SCHEMA: dict = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "n": {"type": "integer"}, "why": {"type": "string"},
            "first": {"type": "integer"}, "last": {"type": "integer"},
        },
        "required": ["n", "why", "first", "last"],
    },
}

RULE = """Ти — монтажер Shorts/Reels. Помічник знайшов у відео вірусні моменти, але межі поставив приблизно. Твоя робота — точно вибрати, з якої фрази кліп починається і якою закінчується.
Для кожного кліпу дано пронумеровані фрази з часом: сам кліп (рядки з «*») і по хвилині мови до і після нього.
Як вибирати:
- ПОЧАТОК: фраза, з якої думка зрозуміла й одразу чіпляє. Якщо кліп — відповідь, починай із запитання, що її викликало. Не бери розгін, привітання, хвіст попередньої теми.
- КІНЕЦЬ: фраза, де думка завершилась: розв'язка, панчлайн, висновок або реакція на них. Не обривай до розв'язки і не бери початок нової теми чи порожні слова після неї.
- Тримайся того самого моменту. Довжина від {min_len} до {max_len} секунд.
- Якщо поточні межі вже добрі, залиш їх. Змінюй лише тоді, коли є ясна причина.
"""


def _phrases_in(phrases: list[dict], start: float, end: float) -> list[int]:
    return [i for i, p in enumerate(phrases) if p["end"] > start + 0.3 and p["start"] < end - 0.4]


def build_prompt(clips: list[dict], phrases: list[dict], min_len: float, max_len: float) -> str:
    out = [RULE.format(min_len=int(min_len), max_len=int(max_len))]
    for n, c in enumerate(clips, 1):
        s, e = float(c["start"]), float(c["end"])
        inside = set(_phrases_in(phrases, s, e))
        out.append(f"\nКЛІП {n} ({e - s:.0f} с)")
        for i in _phrases_in(phrases, s - CONTEXT_SEC, e + CONTEXT_SEC):
            p = phrases[i]
            out.append(f"{'*' if i in inside else ' '}[{i}] {p['start']:.1f}–{p['end']:.1f} {p['text'][:MAX_PHRASE_CHARS]}")
    out.append('\nПоверни ВИКЛЮЧНО JSON масив для всіх кліпів: '
               '[{"n": 1, "why": "коротка причина", "first": номер першої фрази, "last": номер останньої фрази}]')
    return "\n".join(out)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def apply_answer(answer: Any, picked: list[int], clips: list[dict], phrases: list[dict],
                 min_len: float, max_len: float, max_overlap: float) -> list[dict]:
    """The clips with the bounds from the model's answer; picked: which clip each «n» is. An edge that would leave
    the length limits or run into a neighbour clip stays where it was, so one bad edge does not lose the other."""
    out = [dict(c) for c in clips]
    wanted: dict[int, tuple[int, int]] = {}
    for d in answer if isinstance(answer, list) else []:
        try:
            n, first, last = int(d["n"]) - 1, int(d["first"]), int(d["last"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= n < len(picked) and 0 <= first <= last < len(phrases):
            wanted[picked[n]] = (first, last)
    for i in picked:  # the best clip chooses first
        if i not in wanted:
            continue
        c, (first, last) = out[i], wanted[i]
        s, e = float(c["start"]), float(c["end"])
        now = _phrases_in(phrases, s, e)
        if not now:
            continue
        new_s, new_e = s, e
        if first != now[0]:
            new_s = round(phrases[first]["start"], 2)
        if last != now[-1]:
            after = phrases[last + 1]["start"] if last + 1 < len(phrases) else float("inf")
            new_e = round(max(phrases[last]["end"], min(phrases[last]["end"] + END_PAD_SEC, after)), 2)
        if _overlap(new_s, new_e, s, e) <= 0:  # another moment, not better bounds of this one
            continue
        others = [o for k, o in enumerate(out) if k != i]

        def fits(a: float, b: float) -> bool:
            return min_len <= b - a <= max_len + LEN_SLACK_SEC and all(
                _overlap(a, b, o["start"], o["end"]) <= max(max_overlap, _overlap(s, e, o["start"], o["end"])) for o in others)

        for a, b in ((new_s, new_e), (new_s, e), (s, new_e)):
            if (a, b) != (s, e) and fits(a, b):
                c.update(start=a, end=b)
                if a != s:  # what was said about the old beginning is no longer true
                    c["hook_text"] = phrases[first]["text"][:160]
                    c.pop("unclear", None)
                if b != e:
                    c["ends_on_sentence"] = True
                break
    return out


def _bounds(clip: dict) -> list[float]:
    return [round(float(clip["start"]), 2), round(float(clip["end"]), 2)]


def _ask_strong(prompt: str, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> Any:
    import ai_selector
    client = ai_selector.get_gemini_client()
    models = list(ai_selector.app_config.gemini.bounds_models)
    last: Optional[Exception] = None
    t0 = clock()
    for attempt in range(MAX_TRIES):
        if attempt:
            sleep(RETRY_PAUSE_SEC)
        models = [m for m in models if m not in ai_selector._exhausted_today()]
        for model in list(models):
            left = BUDGET_SEC - (clock() - t0)
            if left < MIN_REQUEST_SEC:
                raise last or RuntimeError("no time left")
            try:
                response = ai_selector._generate(client, model, prompt, SCHEMA, 0.2, thinking_level="HIGH",
                                                 timeout_ms=int(left * 1000))
                return json.loads(ai_selector._strip_fences((response.text or "").strip()))
            except Exception as e:
                last = e
                if ai_selector._gemini_error_kind(str(e)) == "quota" and ai_selector._is_daily_quota(str(e)):
                    ai_selector.mark_exhausted_today(model)
                if not ai_selector._is_transient_error(str(e)):
                    models.remove(model)
        if not models:
            break
    raise last or RuntimeError("today's limit of the strong model is used up")


def refine_bounds(clips: list[dict], words: Any, segments: Any, min_len: float, max_len: float,
                  max_overlap: float = 2.0, ask: Callable[[str], Any] = _ask_strong) -> list[dict]:
    """The same clips in the same order, the best ones with better bounds. Never raises.
    Each clip the model was asked about gets "refined": {"was", "now"} or {"was", "failed"}, so that
    scripts/bounds_stats.py can tell later whether the author kept what the model chose."""
    picked: list[int] = []
    try:
        phrases = split_phrases(words, segments)
        picked = sorted(range(len(clips)), key=lambda i: clips[i].get("score") or 0, reverse=True)[:TOP_CLIPS]
        if not phrases or not picked:
            return clips
        answer = ask(build_prompt([clips[i] for i in picked], phrases, min_len, max_len))
        out = apply_answer(answer, picked, clips, phrases, min_len, max_len, max_overlap)
        moved = sum((a["start"], a["end"]) != (b["start"], b["end"]) for a, b in zip(clips, out))
        log.info(f"Clip bounds: the strong model moved {moved} of the {len(picked)} best clips")
        for i in picked:
            out[i]["refined"] = {"was": _bounds(clips[i]), "now": _bounds(out[i])}
        return out
    except Exception as e:
        log.warning(f"Clip bounds stay as they were ({e})")
        return [{**c, "refined": {"was": _bounds(c), "failed": True}} if i in picked else c for i, c in enumerate(clips)]
