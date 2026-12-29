"""
title_ideas.py — three hook titles for a clip's 9:16 title plate, asked from Gemini on demand.

The author picks one (or writes their own); the picks are stored (db.title_choices) and shown to
the model next time, so the offered titles drift towards the author's taste. Nothing is invented
when Gemini fails: the caller gets TitleIdeasError with a plain-language message.

The author can also say what they want from the title («зроби акцент на зраді», then «коротше»). The conversation
of a clip is a list of steps [{"wish": "", "variants": [...]}, {"wish": "коротше", "variants": [...]}]: the first
step has no wish, every next one answers a wish and remembers the ones before it.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

import emoji_plate
from ai_selector import _gemini_error_kind, _strip_fences, is_spanish, quota_text
from config_loader import CANDIDATE_MODELS, get_gemini_client
from languages import language_name

log = logging.getLogger("shorts_core")

KINDS = ("шок", "питання", "інтрига")
MAX_LEN = 80  # characters: the plate holds two short lines at most
MAX_LEN_ES = 110  # Spanish hooks are full personal questions: longer, still two plate lines
MAX_CLIP_TEXT = 3000
MAX_WISH = 300  # characters in one wish of the author
MAX_STEPS = 12  # steps of the conversation kept on a clip

QUOTA_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на зараз вичерпано, тому нових заголовків немає. "
    "Спробуй за годину або напиши свій заголовок."
)
QUOTA_DAY_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на сьогодні вичерпано, тому нових заголовків немає. Він "
    "оновиться після 10:00 за Києвом, а поки напиши свій заголовок."
)
QUOTA_MINUTE_MESSAGE = (
    "Забагато запитів до Gemini за хвилину. Спробуй за хвилину або напиши свій заголовок."
)
BAD_KEY_MESSAGE = "Google не приймає ключ Gemini. Перевір його в «Налаштування → Ключ і розпізнавання»."
REPEAT_MESSAGE = "ШІ повторив ті самі заголовки. Спробуй ще раз або напиши побажання точніше."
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


def add_step(chat: Sequence[Dict[str, Any]], wish: str, variants: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """The conversation with a new step at the end; when it gets long, the oldest wishes go, the first titles stay."""
    steps = [*chat, {"wish": wish, "variants": variants}]
    return steps if len(steps) <= MAX_STEPS else [steps[0], *steps[-(MAX_STEPS - 1):]]


def _chat_lines(chat: Sequence[Dict[str, Any]], lang: str) -> List[str]:
    """What the author asked for and what was already offered; empty when there is nothing to remember."""
    lines: List[str] = []
    for step in chat:
        if step.get("wish"):
            lines.append(f"Автор: «{step['wish']}»")
        offered = [v["text"] for v in step.get("variants") or [] if v.get("text")]
        if offered:
            lines.append("Ти запропонував: " + " | ".join(offered))
    if not lines:
        return []
    lines = ["", "Ваша розмова про заголовок саме цього кліпу (від початку до кінця):", *lines]
    if any(step.get("wish") for step in chat):
        lines += [
            "Виконай останнє побажання автора і пам'ятай попередні. Якщо побажання суперечать одне одному, головне останнє.",
            "- Побажання важливіші за правила вище про вид, стиль і тон. Якщо автор просить один вид (наприклад, лише питання), усі 3 варіанти можуть бути цього виду.",
            "- Якщо автор пояснює, хто є хто або що сталося, це правда: вір автору, а не своїм здогадкам із тексту.",
            "- «Коротше», «гостріше», «більше байту» стосується останніх запропонованих заголовків: перепиши кожен із них, зберігши думку.",
            "- «Коротше» означає: кожен новий заголовок помітно коротший за попередній, приблизно 3–5 слів, навіть якщо вище радили довше.",
            f"- Побажання можуть бути українською, але заголовки пиши мовою кліпу ({lang}), якщо автор прямо не просить іншої.",
            "- Обмеження довжини і заборона вигадувати факти лишаються.",
        ]
    lines.append("Не повторюй заголовків, які вже пропонував: повернути той самий текст ще раз — провал.")
    if chat[-1].get("wish"):
        lines.append(f"Зараз виконай саме це побажання: «{chat[-1]['wish']}».")
    return lines


def _same(text: str) -> str:
    """The title without case, punctuation and emoji: changing only those is still a repeat."""
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def build_prompt(clip_text: str, current_title: str, lang_code: str, taste: Optional[Dict[str, Any]] = None,
                 why: str = "", chat: Sequence[Dict[str, Any]] = ()) -> str:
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
    lines += _chat_lines(chat, lang)
    lines += [
        "",
        'Поверни ВИКЛЮЧНО JSON масив: [{"kind": "шок", "text": "..."}, {"kind": "питання", "text": "..."}, {"kind": "інтрига", "text": "..."}]'
        + (' (з полем "uk" у кожному елементі)' if lang_code not in ("uk", "", None) else ""),
    ]
    return "\n".join(lines)


def parse_variants(raw: str, lang_code: Optional[str] = None, any_kinds: bool = False) -> List[Dict[str, str]]:
    """Model answer → up to 3 clean variants, one per kind, in the order шок, питання, інтрига.
    any_kinds (an answer to the author's wish): as they came, several of one kind are fine («зроби всі питаннями»)."""
    data = json.loads(_strip_fences((raw or "").strip()))
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    limit = max_len(lang_code)
    free: List[Dict[str, str]] = []
    by_kind: Dict[str, str] = {}
    uk_by_kind: Dict[str, str] = {}
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind", "")).strip().lower()
        text = re.sub(r"\s+", " ", str(item.get("text", ""))).strip().strip("\"«»'").strip()
        if is_spanish(lang_code):
            text = re.sub(r"\s+", " ", emoji_plate.clean(text)).strip()  # only emoji the title can draw
        uk = re.sub(r"\s+", " ", str(item.get("uk", ""))).strip().strip("\"«»'").strip()
        uk = re.sub(r"[¿¡]", "", uk).strip()  # Spanish marks have no place in a Ukrainian translation
        if any_kinds:
            text = text[:limit].rstrip()
            if text and text not in [v["text"] for v in free]:
                free.append({"kind": kind if kind in KINDS else "", "text": text, **({"uk": uk[:limit * 2]} if uk else {})})
        elif kind in KINDS and text and kind not in by_kind:
            by_kind[kind] = text[:limit].rstrip()
            if uk:
                uk_by_kind[kind] = uk[:limit * 2]
    if any_kinds:
        return free[:3]
    return [{"kind": k, "text": by_kind[k], **({"uk": uk_by_kind[k]} if k in uk_by_kind else {})}
            for k in KINDS if k in by_kind]


def clip_text_from_words(words: Sequence[Dict[str, Any]], start: float, end: float) -> str:
    return " ".join(
        str(w.get("word", "")).strip() for w in words
        if start - 0.05 <= float(w.get("start", -1)) <= end and str(w.get("word", "")).strip()
    )


def suggest_titles(clip_text: str, current_title: str, lang_code: str = "uk",
                   taste: Optional[Dict[str, Any]] = None, client=None, why: str = "",
                   chat: Sequence[Dict[str, Any]] = ()) -> List[Dict[str, str]]:
    """Asks the candidate models in turn (one pass, no long waits: the user is looking at the screen).
    chat: the steps so far; the last one may be a new wish without variants yet."""
    if not clip_text.strip():
        raise TitleIdeasError("У кліпі немає тексту, тому ШІ нема з чого робити заголовок. Напиши свій.")
    from google.genai import types
    if client is None:
        try:
            client = get_gemini_client()
        except Exception as e:  # no key yet
            log.warning(f"Title ideas: no Gemini client ({e})")
            raise TitleIdeasError(BAD_KEY_MESSAGE) from e
    prompt = build_prompt(clip_text, current_title, lang_code, taste, why, chat)
    has_wish = any(step.get("wish") for step in chat)
    offered = {_same(v.get("text", "")) for step in chat for v in step.get("variants") or []}
    kinds: List[str] = []
    refusals: List[str] = []  # texts of the limit errors
    for model_name in CANDIDATE_MODELS:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=1.0,
                                                   automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)),
            )
            variants = parse_variants(response.text or "", lang_code, any_kinds=has_wish)
            fresh = sum(1 for v in variants if _same(v["text"]) not in offered)
            if len(variants) >= 2 and fresh < 2:  # one may stay: «зроби всі питаннями» when it already is a question
                kinds.append("repeat")
                log.info(f"Title ideas: {model_name} repeated the titles already offered")
                continue
            if len(variants) >= 2:
                log.info(f"Title ideas from {model_name}: {len(variants)}")
                return variants
            kinds.append("other")
        except Exception as e:
            kind = _gemini_error_kind(str(e))
            kinds.append(kind)
            if kind == "quota":
                refusals.append(str(e))
            log.warning(f"Title ideas: {model_name} failed ({e})")
            if kind == "bad_key":
                break
    if kinds and all(k == "bad_key" for k in kinds):
        raise TitleIdeasError(BAD_KEY_MESSAGE)
    if kinds and all(k == "quota" for k in kinds):
        raise TitleIdeasError(quota_text(refusals, QUOTA_DAY_MESSAGE, QUOTA_MINUTE_MESSAGE, QUOTA_MESSAGE))
    raise TitleIdeasError(REPEAT_MESSAGE if "repeat" in kinds else BUSY_MESSAGE)
