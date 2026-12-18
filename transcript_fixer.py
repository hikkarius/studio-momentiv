"""
transcript_fixer.py — optional Gemini pass that fixes words Whisper misheard (Spanish shows etc.).

Whisper keeps the timing but gets some words and many proper names wrong (Marían / Marian,
estupida / estúpida). Gemini reads the text in chunks and returns each chunk with the same
number of words; only words that stay close to the original spelling are accepted, so timing,
subtitles and clip cuts never move and nothing can be invented. Any failure keeps the original text.
"""
from __future__ import annotations

import difflib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

log = logging.getLogger("shorts_core")

CHUNK_WORDS = 450          # words per Gemini request (~3 min of speech; bigger chunks not yet checked on real shows)
WORKERS = 3                # chunks asked at the same time (gemini.parallel_windows in the studio)
MIN_SIMILARITY = 0.35      # a replaced word must still look like the original
_SCHEMA = {
    "type": "array",
    "items": {"type": "object", "properties": {"n": {"type": "integer"}, "t": {"type": "string"}},
              "required": ["n", "t"]},
}

# The text is split into lines of this many words (a sentence-sized unit for the model).
LINE_WORDS = 18


def _letters(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower(), flags=re.U)


def accept_word(old: str, new: str) -> bool:
    """A replacement is accepted when it is the same word with other accents/case/punctuation,
    or a spelling still similar to the original."""
    if _letters(old) == _letters(new):
        return True
    a, b = _letters(old), _letters(new)
    if not a or not b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= MIN_SIMILARITY


def apply_line(old_tokens: list[str], new_text: str) -> list[str]:
    """Corrected tokens for one line: same count or the original is kept; word by word, a
    replacement that drifts too far from the original is dropped."""
    new_tokens = new_text.split()
    if len(new_tokens) != len(old_tokens):
        return list(old_tokens)
    return [n if accept_word(o, n) else o for o, n in zip(old_tokens, new_tokens)]


def build_prompt(lines: list[str], language: str, names: str = "") -> str:
    hint = f" Відомі імена й назви (пиши саме так): {names}." if names.strip() else ""
    return (
        f"Нижче автоматична транскрипція Whisper (мова: {language}); у ній є слова, які Whisper розпізнав неправильно.{hint} "
        "Кожен рядок має вигляд «<n>|<текст>». Виправ ЛИШЕ слова, які явно розпізнані хибно: не те слово, "
        "помилка в написанні чи наголосі (акценти!), зіпсовані імена людей (пиши одне ім'я однаково в усьому тексті), "
        "розмовні слова й сленг. НЕ додавай і НЕ видаляй слова, НЕ перефразовуй, НЕ міняй порядок, "
        "НЕ ділись і НЕ об'єднуй рядки. У кожному рядку кількість слів має лишитися точно тією самою. "
        "Якщо не впевнений — лиши слово як є.\n\n" + "\n".join(lines) + "\n\n"
        'Поверни ВИКЛЮЧНО JSON масив [{"n": 0, "t": "виправлений текст рядка"}, ...] для всіх рядків.'
    )


def fix_words(
    words: list[dict],
    language_name: str,
    generate: Callable[[str], list[dict]],
    names: str = "",
    chunk_words: int = CHUNK_WORDS,
    workers: int = WORKERS,
) -> tuple[list[dict], int]:
    """Returns (words with corrected spelling, number of changed words). `generate(prompt)` returns
    the parsed JSON list; chunks are asked `workers` at a time. A failed chunk is skipped (its words
    stay as Whisper heard them)."""
    out = [dict(w) for w in words]
    starts = list(range(0, len(out), chunk_words))

    def one(c0: int) -> int:
        chunk = out[c0:c0 + chunk_words]  # chunks never overlap, so each thread edits only its own words
        lines = [chunk[i:i + LINE_WORDS] for i in range(0, len(chunk), LINE_WORDS)]
        prompt = build_prompt([f"{i}|{' '.join(w['word'] for w in ln)}" for i, ln in enumerate(lines)],
                              language_name, names)
        try:
            answer = generate(prompt)
            fixed = {int(d["n"]): str(d["t"]) for d in answer if isinstance(d, dict) and "n" in d and "t" in d}
        except Exception as ex:
            log.warning(f"Transcript fix: chunk at word {c0} skipped ({ex})")
            return 0
        n = 0
        for i, ln in enumerate(lines):
            if i not in fixed:
                continue
            new = apply_line([w["word"] for w in ln], fixed[i])
            for w, t in zip(ln, new):
                if w["word"] != t:
                    w["word"] = t
                    n += 1
        return n

    workers = max(1, min(int(workers or 1), len(starts) or 1))
    if workers == 1:
        return out, sum(one(c0) for c0 in starts)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="es-fix") as pool:
        return out, sum(pool.map(one, starts))


def rebuild_segments(segments: list[dict], old_words: list[dict], new_words: list[dict]) -> list[dict]:
    """Segment texts with the corrected words: a segment is rewritten when the words that fall
    inside it match its own word count (otherwise it is left as it was)."""
    out = []
    for seg in segments:
        idx = [i for i, w in enumerate(old_words) if w["start"] >= seg["start"] - 0.01 and w["end"] <= seg["end"] + 0.01]
        if idx and len(idx) == len(seg["text"].split()) and any(old_words[i]["word"] != new_words[i]["word"] for i in idx):
            seg = {**seg, "text": " ".join(new_words[i]["word"] for i in idx)}
        out.append(seg)
    return out
