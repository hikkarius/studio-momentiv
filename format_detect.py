"""format_detect.py - a hint which search mode fits the show, from transcript statistics.

Thresholds come from the 2026-12 study of Artur's own videos (11 transcripts): host-led shows and pranks
have many questions per minute (4.7-8.1, interviews and podcasts 2.1-3.0) and many short segments
(0.55-0.67 of all, interviews 0.34-0.46); prank shows are also spoken fast (163-181 words/min,
the dating show 122). It is only a hint: the user decides, nothing changes the chosen mode by itself.
"""
import re
from typing import Optional

from constants import FilterMode

AUTO_FILTER = "Auto"


def is_auto(value) -> bool:
    """«Авто» search mode: the real mode is picked from the transcript once it exists."""
    return str(value or "").strip().lower() in ("auto", "авто")


def normalize_filter(value) -> str:
    """Value stored in settings/queue: «Auto» stays as it is, anything else becomes the canonical mode."""
    from constants import resolve_filter_mode
    return AUTO_FILTER if is_auto(value) else resolve_filter_mode(value).value


# Whisper writes laughter as "ахахаха" / "jajaja" or, sometimes, as a marker word.
_LAUGH = re.compile(r"\b(?:а?(?:ха-?){2,}|(?:ja-?){2,}|(?:ha-?){3,}|(?:risas|aplausos|сміх|оплески|laughter|applause)\b)", re.IGNORECASE)


def format_features(segments: list[dict], duration: float) -> dict:
    """Numbers that tell show formats apart. Empty dict when there is too little text."""
    if not segments or duration < 180:
        return {}
    minutes = duration / 60.0
    text = " ".join(str(s.get("text", "")) for s in segments)
    short = sum(1 for s in segments if (s.get("end", 0) - s.get("start", 0)) < 2.0)
    return {
        "questions_per_min": (text.count("?") + text.count("？")) / minutes,
        "short_share": short / len(segments),
        "words_per_min": len(text.split()) / minutes,
        "laughs_per_hour": len(_LAUGH.findall(text)) / (minutes / 60.0),
    }


def suggest_mode(segments: list[dict], duration: float) -> Optional[tuple[FilterMode, str]]:
    """(mode, reason in Ukrainian) or None when the usual Viral Hooks is fine."""
    f = format_features(segments, duration)
    if not f:
        return None
    if f["laughs_per_hour"] >= 30:
        return FilterMode.COMEDY, "у транскрипції багато сміху й оплесків"
    if f["questions_per_min"] >= 4.5 and f["short_share"] >= 0.5:
        if f["words_per_min"] >= 155:
            return FilterMode.EXPOSE, "швидка розмова з багатьма запитаннями, схоже на розіграш чи викриття"
        return FilterMode.SHOW_ROUND, "багато запитань і коротких реплік, схоже на шоу з ведучим і раундами"
    return None
