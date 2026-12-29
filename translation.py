"""
translation.py — Ukrainian helper translation of clip titles and spoken text for foreign-language videos.

Only a helper for the author: the published clip stays in the video's own language. One Gemini call
per request (all titles together, or all lines of one clip together); nothing is invented when
Gemini fails: the caller gets TranslationError with a plain-language message.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Sequence

from ai_selector import _gemini_error_kind, _strip_fences, quota_text
from config_loader import CANDIDATE_MODELS, get_gemini_client
from languages import language_name

log = logging.getLogger("shorts_core")

MAX_LINES = 60          # lines of one clip sent at once
MAX_LINE_CHARS = 400
MAX_TITLES = 60

QUOTA_MESSAGE = "Ліміт безкоштовного ключа Gemini на зараз вичерпано, тому перекладу немає. Спробуй за годину."
QUOTA_DAY_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на сьогодні вичерпано, тому перекладу немає. Він оновиться "
    "після 10:00 за Києвом."
)
QUOTA_MINUTE_MESSAGE = (
    "Забагато запитів до Gemini за хвилину, тому перекладу немає. Спробуй за хвилину."
)
BAD_KEY_MESSAGE = "Google не приймає ключ Gemini. Перевір його в «Налаштування → Ключ і розпізнавання»."
BUSY_MESSAGE = "Gemini зараз не відповідає. Спробуй ще раз за хвилину."


class TranslationError(RuntimeError):
    """No translation: the message is shown to the user as is."""


def is_foreign(lang_code: str) -> bool:
    return bool(lang_code) and lang_code != "uk"


def _prompt(items: Sequence[str], lang_code: str, what: str) -> str:
    src = language_name(lang_code) if lang_code and lang_code != "auto" else "іноземна (визнач сам)"
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(items))
    return (
        f"Переклади українською {what}. Мова оригіналу: {src}.\n"
        "Переклад потрібен, щоб людина, яка не знає мови, зрозуміла зміст: точно за змістом, природною "
        "українською, без пояснень і коментарів. Імена й назви лиши як є. Не пропускай і не об'єднуй пункти.\n\n"
        f"{numbered}\n\n"
        f'Поверни ВИКЛЮЧНО JSON масив рядків рівно з {len(items)} елементів у тому ж порядку: ["...", "..."]'
    )


def parse_list(raw: str, expected: int) -> List[str]:
    data = json.loads(_strip_fences((raw or "").strip()))
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    if not isinstance(data, list) or len(data) != expected:
        raise ValueError("wrong number of translated items")
    return [re.sub(r"\s+", " ", str(x)).strip() for x in data]


def translate_texts(items: Sequence[str], lang_code: str, what: str, client=None) -> List[str]:
    """Translates the items in one request; the result has the same length and order."""
    items = [str(t or "").strip() for t in items]
    if not any(items):
        return ["" for _ in items]
    from google.genai import types
    if client is None:
        try:
            client = get_gemini_client()
        except Exception as e:  # no key yet
            log.warning(f"Translation: no Gemini client ({e})")
            raise TranslationError(BAD_KEY_MESSAGE) from e
    prompt = _prompt(items, lang_code, what)
    kinds: List[str] = []
    refusals: List[str] = []  # texts of the limit errors
    for model_name in CANDIDATE_MODELS:
        try:
            response = client.models.generate_content(
                model=model_name, contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", temperature=0.2,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)),
            )
            out = parse_list(response.text or "", len(items))
            log.info(f"Translation from {model_name}: {len(out)} items")
            return out
        except Exception as e:
            kind = _gemini_error_kind(str(e))
            kinds.append(kind)
            if kind == "quota":
                refusals.append(str(e))
            log.warning(f"Translation: {model_name} failed ({e})")
            if kind == "bad_key":
                break
    if kinds and all(k == "bad_key" for k in kinds):
        raise TranslationError(BAD_KEY_MESSAGE)
    if kinds and all(k == "quota" for k in kinds):
        raise TranslationError(quota_text(refusals, QUOTA_DAY_MESSAGE, QUOTA_MINUTE_MESSAGE, QUOTA_MESSAGE))
    raise TranslationError(BUSY_MESSAGE)


def translate_titles(titles: Dict[int, str], lang_code: str, client=None) -> Dict[int, str]:
    idx = list(titles)[:MAX_TITLES]
    out = translate_texts([titles[i] for i in idx], lang_code, "заголовки відеокліпів (кожен пункт — окремий заголовок)", client)
    return {i: t for i, t in zip(idx, out) if t}


def clip_lines(segments: Sequence[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    """Transcript segments that overlap the clip: [{start, end, text}]."""
    lines = []
    for s in segments:
        a, b = float(s.get("start", 0)), float(s.get("end", 0))
        text = re.sub(r"\s+", " ", str(s.get("text", ""))).strip()
        if text and b > start and a < end:
            lines.append({"start": round(a, 2), "end": round(b, 2), "text": text[:MAX_LINE_CHARS]})
    return lines[:MAX_LINES]


def translate_lines(lines: List[Dict[str, Any]], lang_code: str, client=None) -> List[Dict[str, Any]]:
    out = translate_texts([ln["text"] for ln in lines], lang_code, "репліки з відео (кожен пункт — окрема репліка)", client)
    return [{**ln, "uk": t} for ln, t in zip(lines, out)]
