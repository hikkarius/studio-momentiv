"""
title_ideas.py — three hook titles for a clip's 9:16 title plate, asked from Gemini on demand.

The author picks one (or writes their own); the picks are stored (db.title_choices) and shown to
the model next time, so the offered titles drift towards the author's taste. Nothing is invented
when Gemini fails: the caller gets TitleIdeasError with a plain-language message.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

import emoji_plate
from ai_selector import _gemini_error_kind, _strip_fences, is_spanish
from config_loader import CANDIDATE_MODELS, get_gemini_client
from languages import language_name

log = logging.getLogger("shorts_core")

KINDS = ("шок", "питання", "інтрига")
MAX_LEN = 80  # characters: the plate holds two short lines at most
MAX_LEN_ES = 110  # Spanish hooks are full personal questions: longer, still two plate lines
MAX_CLIP_TEXT = 3000

QUOTA_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на зараз вичерпано, тому нових заголовків немає. "
    "Спробуй за годину або напиши свій заголовок."
)
BAD_KEY_MESSAGE = "Google не приймає ключ Gemini. Перевір його в «Налаштування → Ключ і розпізнавання»."
BUSY_MESSAGE = "Gemini зараз не відповідає. Спробуй ще раз за хвилину або напиши свій заголовок."


class TitleIdeasError(RuntimeError):
    """No titles: the message is shown to the user as is."""


def max_len(lang_code: Optional[str]) -> int:
    return MAX_LEN_ES if is_spanish(lang_code) else MAX_LEN


def _spanish_style_lines() -> List[str]:
    """Style block for Spanish (Mexican audience): hooks as the publisher's channel writes them, not flat labels."""
    return [
        "",
        "ВАЖЛИВО: аудиторія — Мексика. Заголовок пиши мексиканською іспанською, як її чують у TikTok/Reels, а не як підручник.",
        "Плашка сама робить текст ВЕЛИКИМИ літерами, тому пиши у звичайному регістрі (перша літера велика, БЕЗ КАПСЛОКА); ¿? і ¡! обов'язкові.",
        "Дозволені два типи гачка (можна мішати між видами):",
        "  А) особисте питання/теза до глядача на «tú» (не «usted»): «це про мене / мого партнера / мого шефа»;",
        "  Б) драматичний тизер у два шматки через «...»: зав'язка → поворот або недомовка, про третю особу (él/ella/lo cachó).",
        "- Розмовні мексиканські слова і звороти; без канцеляриту, без кальки з англійської, без грубої лайки.",
        "- Відкрита петля: б'є в нерв, але розв'язка лишається в кліпі.",
        "- ОДНА думка, ОДИН конкретний факт чи поворот із кліпу (цифра, роль людей: «cuatro hijos, tres mujeres», «era el maestro de Zumba»),",
        "  без другого речення з іншою темою. Короткі речення через крапку або «...», розв'язка/поворот — в кінці. Ідеально 5–9 слів, до ~70 знаків.",
        "  Найвірусніші заголовки — майже «фактові»: зав'язка + різкий поворот або оцінка («pobre»). Розпливчасті абстракції («todo parecía claro... hasta que cambió todo»,",
        "  «lo peor no fue...», «al final tenía motivos») та переказ процесу («él aceptó la culpa, pero...») — слабкі.",
        "- Тільки те, що ПРЯМО сказано чи очевидне з тексту кліпу. Не вигадуй імен, стосунків, предметів і причин; якщо запис нечіткий — пиши про те, що зрозуміло.",
        f"- Довжина до {MAX_LEN_ES} знаків (плашка тримає два рядки). 1–2 тематичні емодзі в кінці, підібрані під емоцію саме цього кліпу (не став 😳 і 📱 за замовчуванням в усіх трьох варіантах).",
        "- Емодзі ТІЛЬКИ з цього набору (інші студія не намалює): " + emoji_plate.allowed_text(),
        "- Кожне твердження має спиратися на сказане в кліпі: не вигадуй фактів, імен, звинувачень чи деталей.",
        "- Відповідність видам для іспанської: \"питання\" = особисте питання до глядача (тип А); \"інтрига\" = тизер із «...» (тип Б);",
        "  \"шок\" = різка заява, цитата або «¡¿...?!»-реакція.",
        "Заборонено: плоскі ярлики-назви («¿QUIÉN ES JAN?», «PREMIO POR SER FIEL»), заголовок-тема,",
        "питання «хто це?» про людину, якої глядач не знає, переказ кліпу іншими словами.",
        "Приклади СТИЛЮ (на чужих темах; не копіюй, придумай своє за цим кліпом):",
        "- «¿A quién le dices «te amo» más seguido… a tu compañera de trabajo o a tu novia?»",
        "- «¿Desde cuándo tu novio tiene que opinar sobre las nalgas de su compañera? 😬»",
        "- «¿Por qué le sigues marcando a tu exjefe?»",
        "- «¿Tu pareja pasaría la prueba del celular?»",
        "- «Celebró antes de tiempo... pobre 🫢»",
        "- «Cuatro hijos. Tres mujeres. Y ella no sabía nada. 😅»",
        "- «Claramente no esperaba escuchar eso 😳»",
        "- «Literal en su cara... y dice que no 😑📢»",
        "- «Lo cachó siendo infiel... ¡¿con una señora?! 👀👵»",
        "- «Él aceptó la culpa... pero ¿por qué ella esconde el celular? 🫢📲»",
        "- «Lo dudó mucho... y al final tenía motivos 🫥📵»",
        "- «Lo peor no fue la traición... fue ver a quién 😬👀»",
        "- «Cuando vio quién era... se le cambió la cara 😯📵»",
        "- «No era otra chica... era otro 🫣📱»",
        "- «Un año con él... y nunca dijo que tenía esposa e hijo 🫠»",
        "- «Su paciencia murió... y la verdad también salió 😬📲»",
    ]


def build_prompt(clip_text: str, current_title: str, lang_code: str, taste: Optional[Dict[str, Any]] = None,
                 why: str = "") -> str:
    lang = language_name(lang_code)
    es = is_spanish(lang_code)
    lines = [
        "Ти — автор вірусних Shorts/Reels/TikTok з мільйонними переглядами. Твоє завдання: заголовок-плашка,",
        "який за 1 секунду зупиняє палець, що гортає стрічку. Ось що говорять у кліпі:",
        f"«{clip_text[:MAX_CLIP_TEXT]}»",
        f"Робоча назва кліпу: {current_title}",
    ]
    if why:
        lines.append(f"Чому цей момент обрали: {why}")
    lines += [
        "",
        "Як пишуть сильні гачки:",
        "- Відкрита петля: натякни на найсоковитіше в кліпі, але НЕ розкривай відповідь. Глядач має дивитися, щоб дізнатися.",
        "- Емоція: шок, обурення, сміх, заздрість, страх пропустити. Нейтральний опис теми — провал.",
        "- Конкретика з кліпу: гучне слово, ім'я, цифра, дивна деталь або коротка цитата найгострішої фрази.",
        "- Конфлікт чи протиставлення: «усі думають так, а він…», «сказав це прямо зі сцени».",
        "- Жива розмовна мова, теперішній час, можна звертатися на «ти». 3–8 слів.",
        "- Сміливо й гостро, на межі, але без брехні: кожне твердження має спиратися на сказане в кліпі.",
        "Заборонено: заголовок-тема («Євреї та керівництво України», «Часник і глисти»), канцелярит,",
        "слова «цікаво», «розповідає», «історія про», «про те, як», переказ назви кліпу іншими словами.",
        "",
        "Приклади (на чужих темах), слабкий → сильний:",
        "- «Як заощаджувати гроші» → «Я щомісяця викидав 3000 і не помічав»",
        "- «Комік про свою маму» → «Мама досі не знає, що я це сказав»",
        "- «Лікар про сон» → «Ти спиш правильно? Майже ніхто ні»",
        "",
        "Спершу подумки напиши 10 варіантів, потім обери 3 найсильніші, рівно по одному кожного виду:",
        "- \"шок\": смілива заява, провокація або найгостріша цитата з кліпу;",
        "- \"питання\": питання, яке чіпляє особисто глядача і на яке хочеться почути відповідь;",
        "- \"інтрига\": недомовленість, через яку неможливо не додивитися до кінця.",
        (f"До {MAX_LEN_ES} знаків кожен. До двох емодзі, без хештегів; лапки лише якщо цитуєш."
         if es else f"До {MAX_LEN} знаків кожен. Без лапок, без емодзі, без хештегів."),
        f"Мова заголовків — мова кліпу ({lang}).",
    ]
    if es:
        lines += _spanish_style_lines()
    if lang_code not in ("uk", "", None):
        lines.append('До кожного варіанта додай поле "uk": точний переклад заголовка українською (для автора, який не знає мови).')
    taste = taste or {}
    recent = [r for r in taste.get("recent", []) if r.get("text")]
    if recent:
        lines.append("")
        lines.append("Заголовки, які автор раніше обрав для своїх кліпів (орієнтуйся на їхній стиль і довжину):")
        lines += [f"- [{r.get('kind', 'свій')}] {r['text']}" for r in recent[:8]]
        counts = {k: v for k, v in (taste.get("counts") or {}).items() if v and k in KINDS}
        if counts:
            fav = max(counts, key=counts.get)
            lines.append(f"Найчастіше автор обирає вид «{fav}»: зроби цей варіант особливо сильним.")
    lines += [
        "",
        'Поверни ВИКЛЮЧНО JSON масив: [{"kind": "шок", "text": "..."}, {"kind": "питання", "text": "..."}, {"kind": "інтрига", "text": "..."}]'
        + (' (з полем "uk" у кожному елементі)' if lang_code not in ("uk", "", None) else ""),
    ]
    return "\n".join(lines)


def parse_variants(raw: str, lang_code: Optional[str] = None) -> List[Dict[str, str]]:
    """Model answer → up to 3 clean variants, one per kind, in the order цифра, питання, інтрига."""
    data = json.loads(_strip_fences((raw or "").strip()))
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    limit = max_len(lang_code)
    by_kind: Dict[str, str] = {}
    uk_by_kind: Dict[str, str] = {}
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind", "")).strip().lower()
        text = re.sub(r"\s+", " ", str(item.get("text", ""))).strip().strip("\"«»'").strip()
        if is_spanish(lang_code):
            text = re.sub(r"\s+", " ", emoji_plate.clean(text)).strip()  # only emoji the title can draw
        if kind in KINDS and text and kind not in by_kind:
            by_kind[kind] = text[:limit].rstrip()
            uk = re.sub(r"\s+", " ", str(item.get("uk", ""))).strip().strip("\"«»'").strip()
            if uk:
                uk_by_kind[kind] = uk[:limit * 2]
    return [{"kind": k, "text": by_kind[k], **({"uk": uk_by_kind[k]} if k in uk_by_kind else {})}
            for k in KINDS if k in by_kind]


def clip_text_from_words(words: Sequence[Dict[str, Any]], start: float, end: float) -> str:
    return " ".join(
        str(w.get("word", "")).strip() for w in words
        if start - 0.05 <= float(w.get("start", -1)) <= end and str(w.get("word", "")).strip()
    )


def suggest_titles(clip_text: str, current_title: str, lang_code: str = "uk",
                   taste: Optional[Dict[str, Any]] = None, client=None, why: str = "") -> List[Dict[str, str]]:
    """Asks the candidate models in turn (one pass, no long waits: the user is looking at the screen)."""
    if not clip_text.strip():
        raise TitleIdeasError("У кліпі немає тексту, тому ШІ нема з чого робити заголовок. Напиши свій.")
    from google.genai import types
    if client is None:
        try:
            client = get_gemini_client()
        except Exception as e:  # no key yet
            log.warning(f"Title ideas: no Gemini client ({e})")
            raise TitleIdeasError(BAD_KEY_MESSAGE) from e
    prompt = build_prompt(clip_text, current_title, lang_code, taste, why)
    kinds: List[str] = []
    for model_name in CANDIDATE_MODELS:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=1.0,
                                                   automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)),
            )
            variants = parse_variants(response.text or "", lang_code)
            if len(variants) >= 2:
                log.info(f"Title ideas from {model_name}: {len(variants)}")
                return variants
            kinds.append("other")
        except Exception as e:
            kind = _gemini_error_kind(str(e))
            kinds.append(kind)
            log.warning(f"Title ideas: {model_name} failed ({e})")
            if kind == "bad_key":
                break
    if kinds and all(k == "bad_key" for k in kinds):
        raise TitleIdeasError(BAD_KEY_MESSAGE)
    if kinds and all(k == "quota" for k in kinds):
        raise TitleIdeasError(QUOTA_MESSAGE)
    raise TitleIdeasError(BUSY_MESSAGE)
