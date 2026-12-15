"""
languages.py — video languages the studio offers (Whisper code → names shown to people and to Gemini).

"auto" lets Whisper detect the language from the first ~30 s of speech.
Any other Whisper language still works through "auto"; the list is just what the menus show.
"""
from __future__ import annotations

AUTO = "auto"
# Interview where one person speaks Ukrainian and another Russian: Whisper picks the language per phrase.
MIXED_UK_RU = "uk-ru"

# code: (label in menus, name used inside the Gemini prompt — Ukrainian, lower case)
LANGUAGES: dict[str, tuple[str, str]] = {
    "uk": ("Українська", "українська"),
    MIXED_UK_RU: ("Українська + російська (змішана)", "українська та російська (змішана)"),
    "en": ("Англійська", "англійська"),
    "pl": ("Польська", "польська"),
    "de": ("Німецька", "німецька"),
    "fr": ("Французька", "французька"),
    "es": ("Іспанська", "іспанська"),
    "it": ("Італійська", "італійська"),
    "pt": ("Португальська", "португальська"),
}

# Short spelling hints for Whisper; helps punctuation and keeps the right alphabet
INITIAL_PROMPTS: dict[str, str] = {
    "uk": (
        "Відео записано українською мовою. Офіційний правопис, "
        "розділові знаки, крапки, коми, чиста українська лексика без суржику та русизмів."
    ),
}

# Per-language voice-activity-detection settings. Spanish speech (quick, overlapping replies in
# shows) lost words with the default; a softer VAD scored ~1.6 points lower WER in a bench.
VAD_PARAMETERS: dict[str, dict] = {
    "es": {"threshold": 0.3, "min_silence_duration_ms": 1000, "speech_pad_ms": 400},
}
DEFAULT_VAD_PARAMETERS: dict = {"min_silence_duration_ms": 400, "speech_pad_ms": 200}


def vad_parameters(code: str) -> dict:
    """VAD settings for faster-whisper for this language (a fresh dict)."""
    return dict(VAD_PARAMETERS.get((code or "").strip().lower(), DEFAULT_VAD_PARAMETERS))


def language_choices() -> list[dict[str, str]]:
    """Options for the menus: auto first (the default), then Ukrainian, then the rest."""
    first = ("uk", MIXED_UK_RU)
    out = [{"value": AUTO, "label": "Автоматично"}] + [{"value": c, "label": LANGUAGES[c][0]} for c in first]
    out += [{"value": code, "label": label} for code, (label, _) in LANGUAGES.items() if code not in first]
    return out


def is_supported(code: str) -> bool:
    return code == AUTO or code in LANGUAGES


def language_label(code: str) -> str:
    """Name for people: 'англійська'; unknown codes pass through as is."""
    code = (code or "").strip().lower()
    return LANGUAGES[code][1] if code in LANGUAGES else (code or "невідома")


def language_name(code: str) -> str:
    """Name for the Gemini prompt: 'англійська (en)'; unknown codes pass through as is."""
    code = (code or "").strip().lower()
    if code in LANGUAGES:
        return f"{LANGUAGES[code][1]} ({code})"
    return code or "невідома"
