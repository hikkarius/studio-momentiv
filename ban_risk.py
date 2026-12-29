"""
ban_risk.py — how likely a clip is to be limited («тіньовий бан») or removed on TikTok / YouTube Shorts / Reels.

One batched Gemini call looks at the clip as it is now (what is heard, the subtitles, the title on the video, the caption
and the hashtags) together with what the local word detector found (swear and risky words that still have sound) and answers with a 0–100 score and
short reasons. Nothing is invented when Gemini fails: the caller gets BanRiskError with a plain-language message.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from ai_selector import _gemini_error_kind, _strip_fences, quota_text
from config_loader import CANDIDATE_MODELS, get_gemini_client
from languages import language_name

log = logging.getLogger("shorts_core")

MAX_CLIP_TEXT = 4000
HIDDEN = "[приховано]"  # stands in the text for a word the viewer neither hears nor can read
WHERE = ("sound", "subtitles", "title", "post")
LEVELS = ("low", "medium", "high")
LEVEL_LABELS = {"low": "Низький", "medium": "Середній", "high": "Високий"}

QUOTA_MESSAGE = "Ліміт безкоштовного ключа Gemini на зараз вичерпано, тож оцінки ризику немає. Спробуй за годину."
QUOTA_DAY_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на сьогодні вичерпано, тож оцінки ризику немає. Він оновиться "
    "після 10:00 за Києвом."
)
QUOTA_MINUTE_MESSAGE = (
    "Забагато запитів до Gemini за хвилину, тож оцінки ризику немає. Спробуй за хвилину."
)
BAD_KEY_MESSAGE = "Google не приймає ключ Gemini. Перевір його в «Налаштування → Ключ і розпізнавання»."
BUSY_MESSAGE = "Gemini зараз не відповідає. Спробуй ще раз за хвилину."


class BanRiskError(RuntimeError):
    """No score: the message is shown to the user as is."""


def hide_starred(text: str) -> str:
    """«Повний п***ць» → «Повний [приховано]»: the AI took the stars themselves for a risk, whatever the prompt said."""
    return re.sub(r"[^\W_]*\*[\w*]*", HIDDEN, str(text or ""))


def build_prompt(clip_text: str, title: str, caption: str, hashtags: Sequence[str], lang_code: str,
                 found: Dict[str, Any], subtitles: str = "") -> str:
    """clip_text: what is heard in the finished clip (silenced words are HIDDEN, cut pieces are not there).
    subtitles: the text on the screen when it differs from the sound, starred out words are HIDDEN there too. title: the one on the video, empty = not shown."""
    lang = language_name(lang_code or "uk")
    title = hide_starred(title)
    flagged = ", ".join(found.get("words") or []) or "немає"
    return "\n".join([
        "Ти — експерт з правил спільнот TikTok, YouTube Shorts та Instagram Reels і з того, за що ці платформи",
        "обмежують охоплення (тіньовий бан) або видаляють відео. Оціни короткий кліп до публікації.",
        "Нижче кліп такий, яким його побачить глядач: автор уже міг щось заглушити, вирізати чи переписати.",
        f"Мова кліпу: {lang}. У звуці чути:",
        f"«{clip_text[:MAX_CLIP_TEXT]}»",
        *([f"На екрані субтитри: «{subtitles[:MAX_CLIP_TEXT]}»"] if subtitles else []),
        f"Заголовок на відео: {title or 'немає'}",
        f"Опис допису: {caption or 'немає'}",
        f"Хештеги: {' '.join(hashtags) or 'немає'}",
        "",
        "Локальний пошук слів у цьому кліпі:",
        f"- зі звуком лишились: мат: {found.get('swear', 0)} слів, делікатні теми (наркотики, вбивства тощо): {found.get('risky', 0)} слів;",
        f"- ці слова: {flagged};",
        f"- автор заглушив слів: {int(found.get('muted') or 0)}.",
        f"{HIDDEN} — тут слово вже прибрано: глядач його не чує й не може прочитати. Це не ризик: не згадуй його",
        "серед причин і не радь прибрати ще раз. Слово із зірочками у звуці («с**а») — навпаки, мат, який чути.",
        "Якщо небезпечною лишається сама тема, оцінюй лише те, що глядач справді почує й прочитає.",
        "",
        "Врахуй: мат, мову ворожнечі, насильство і вбивства, самогубство і самоушкодження, наркотики, сексуальний зміст,",
        "небезпечні дії, дезінформацію (медична, вибори, війна), погрози, терористичну тематику, шахрайські обіцянки,",
        "чутливі політичні теми, заклики підписатися чи перейти за посиланням, що платформи штрафують.",
        "Не вигадуй: кожна причина має спиратися на звук, субтитри, заголовок, опис чи хештеги вище. Якщо ризик невеликий, так і скажи.",
        "",
        'Поверни ВИКЛЮЧНО JSON: {"score": 0-100, "level": "low|medium|high", "summary": "одне речення українською", '
        '"reasons": [{"topic": "коротка тема", "where": "sound|subtitles|title|post", "quote": "дослівна цитата звідти або порожньо", "why": "чому це ризик", '
        '"fix": "що зробити (заглушити, вирізати, перефразувати заголовок чи опис)"}], "advice": "одне речення, що зробити перед публікацією"}',
        "score: 0–30 низький, 31–60 середній, 61–100 високий. Не більше 5 причин, найважливіші перші. Якщо ризиків немає, reasons — порожній список. "
        "Усі тексти, окрім цитат, українською.",
    ])


def parse_result(raw: str) -> Dict[str, Any]:
    """Model answer → {score, level, summary, reasons, advice}, cleaned."""
    data = json.loads(_strip_fences((raw or "").strip()))
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("not an object")
    try:
        score = int(round(float(data.get("score"))))
    except (TypeError, ValueError):
        raise ValueError("no score")
    score = max(0, min(100, score))
    level = str(data.get("level", "")).lower()
    if level not in LEVELS:
        level = "low" if score <= 30 else "medium" if score <= 60 else "high"
    reasons: List[Dict[str, str]] = []
    for r in data.get("reasons") or []:
        if not isinstance(r, dict):
            continue
        item = {k: " ".join(str(r.get(k, "")).split())[:300] for k in ("topic", "quote", "why", "fix")}
        if r.get("where") in WHERE:
            item["where"] = r["where"]
        if item["topic"] or item["why"]:
            reasons.append(item)
    return {"score": score, "level": level, "label": LEVEL_LABELS[level],
            "summary": " ".join(str(data.get("summary", "")).split())[:300],
            "reasons": reasons[:5], "advice": " ".join(str(data.get("advice", "")).split())[:300]}


def assess(clip_text: str, title: str, caption: str, hashtags: Sequence[str], lang_code: str,
           found: Dict[str, Any], client=None, subtitles: str = "") -> Dict[str, Any]:
    """Asks the candidate models in turn (one pass: the user is looking at the screen)."""
    if not clip_text.replace(HIDDEN, "").strip():
        raise BanRiskError("У кліпі немає тексту, тож ШІ нема що оцінювати.")
    from google.genai import types
    if client is None:
        try:
            client = get_gemini_client()
        except Exception as e:
            log.warning(f"Ban risk: no Gemini client ({e})")
            raise BanRiskError(BAD_KEY_MESSAGE) from e
    prompt = build_prompt(clip_text, title, caption, hashtags, lang_code, found, subtitles)
    kinds: List[str] = []
    refusals: List[str] = []  # texts of the limit errors
    for model_name in CANDIDATE_MODELS:
        try:
            response = client.models.generate_content(
                model=model_name, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2,
                                                   automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)),
            )
            result = parse_result(response.text or "")
            log.info(f"Ban risk from {model_name}: {result['score']}")
            return result
        except (ValueError, KeyError) as e:
            kinds.append("other")
            log.warning(f"Ban risk: {model_name} gave an unreadable answer ({e})")
        except Exception as e:
            kind = _gemini_error_kind(str(e))
            kinds.append(kind)
            if kind == "quota":
                refusals.append(str(e))
            log.warning(f"Ban risk: {model_name} failed ({e})")
            if kind == "bad_key":
                break
    if kinds and all(k == "bad_key" for k in kinds):
        raise BanRiskError(BAD_KEY_MESSAGE)
    if kinds and all(k == "quota" for k in kinds):
        raise BanRiskError(quota_text(refusals, QUOTA_DAY_MESSAGE, QUOTA_MINUTE_MESSAGE, QUOTA_MESSAGE))
    raise BanRiskError(BUSY_MESSAGE)
