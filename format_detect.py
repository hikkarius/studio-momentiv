"""format_detect.py - a hint which search mode fits the show, from transcript statistics.

Thresholds come from the 2026-12 study of Artur's own videos (11 transcripts): host-led shows and pranks
have many questions per minute (4.7-8.1, interviews and podcasts 2.1-3.0) and many short segments
(0.55-0.67 of all, interviews 0.34-0.46); prank shows are also spoken fast (163-181 words/min,
the dating show 122). It is only a hint: the user decides, nothing changes the chosen mode by itself.
"""
import json
import logging
import re
from typing import NamedTuple, Optional

from constants import FilterMode

log = logging.getLogger(__name__)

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


# ─── Gemini decides the format (one short request); the statistics above are the fallback ───
_FORMATS = {
    "standup": FilterMode.COMEDY,        # a comedian performing for a crowd, jokes and punchlines
    "round_show": FilterMode.SHOW_ROUND,  # host asks, guests answer: dating, quiz, game, street poll
    "exposure": FilterMode.EXPOSE,       # prank, hidden camera, loyalty test, confrontation
    "other": None,                       # interview, podcast, lecture, stream, anything else: Viral Hooks
}
# What else a mixed video has: strong moments of this kind are taken too (ai_selector, «also»)
_ALSO = {
    "humor": "гумор (жарти, іронія, смішні відповіді)",
    "advice": "поради (конкретний практичний крок, цифра чи інсайт)",
    "story": "історії (випадок з життя з поворотом і фіналом)",
    "none": "",
}


class Pick(NamedTuple):
    """What «Авто» chose. reason: why, in Ukrainian ('' for an ordinary talk); also: the second kind of moments or ''."""
    mode: FilterMode
    reason: str = ""
    also: str = ""


_FORMAT_SCHEMA = {
    "type": "object",
    "properties": {
        "format": {"type": "string", "enum": list(_FORMATS)},
        "also": {"type": "string", "enum": list(_ALSO)},
        "reason": {"type": "string"},
    },
    "required": ["format", "also", "reason"],
}
_SAMPLE_CHARS = 1500


def _samples(segments: list[dict], duration: float) -> str:
    """Three slices of the talk (after the intro, middle, three quarters in): intros and ads mislead."""
    parts = []
    for frac in (0.12, 0.5, 0.75):
        at = duration * frac
        text, size = [], 0
        for s in segments:
            if s.get("start", 0) < at:
                continue
            text.append(str(s.get("text", "")).strip())
            size += len(text[-1]) + 1
            if size >= _SAMPLE_CHARS:
                break
        parts.append(" ".join(text))
    return "\n---\n".join(p for p in parts if p)


def classify_with_gemini(segments: list[dict], duration: float, client=None) -> Optional[Pick]:
    """Ask Gemini which kind of video this is (and what else is mixed in it), or None when it cannot be asked or answers
    nonsense: the caller then uses suggest_mode()."""
    if not segments or duration < 180:
        return None
    try:
        import ai_selector
        client = client or ai_selector.get_gemini_client()
        prompt = (
            "Визнач формат відео за трьома уривками транскрипції (між уривками є розділювач ---).\n"
            "Формати: standup (виступ коміка перед залом: жарти, панчлайни), "
            "round_show (ведучий ставить питання, учасники відповідають: знайомства, вікторина, гра, опитування), "
            "exposure (розіграш, прихована камера, перевірка вірності, конфронтація), "
            "other (інтерв'ю, подкаст, лекція, стрім, будь-що інше). "
            "Поле also: чого ще у відео ПОМІТНО багато, крім головного формату: humor (жарти), advice (практичні поради), "
            "story (історії з життя), none (нічого помітного; якщо сумніваєшся, теж none; для standup не пиши humor). "
            "Відповідай лише JSON: format, also і reason (коротка причина українською, до 6 слів, без назви формату, "
            "наприклад: «багато сміху в залі», «ведучий ставить питання учасникам»).\n\n"
            + _samples(segments, duration)
        )
        last_error = None
        for model in ai_selector.available_models()[:2]:
            try:
                response = ai_selector._generate(client, model, prompt, _FORMAT_SCHEMA, 0.0)
                data = json.loads(response.text)
                fmt = data.get("format")
                if fmt in _FORMATS:
                    also = "" if (fmt, data.get("also")) == ("standup", "humor") else _ALSO.get(data.get("also"), "")
                    return Pick(_FORMATS[fmt] or FilterMode.VIRAL_HOOKS, str(data.get("reason") or "").strip().rstrip("."), also)
            except Exception as e:  # a hint must never break the analysis
                last_error = e
        if last_error:
            log.info("Format detection by Gemini failed (%s); using text statistics", last_error)
    except Exception as e:
        log.info("Format detection by Gemini not available (%s); using text statistics", e)
    return None


def pick_mode(segments: list[dict], duration: float, client=None) -> Pick:
    """The mode «Авто» runs: Gemini first, text statistics when Gemini cannot answer, Viral Hooks for an ordinary talk."""
    answered = classify_with_gemini(segments, duration, client)
    if answered is not None:
        return answered
    return Pick(*(suggest_mode(segments, duration) or (FilterMode.VIRAL_HOOKS,)))
