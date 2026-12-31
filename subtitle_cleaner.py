"""
subtitle_cleaner.py — «Почистити субтитри»: Gemini listens to one clip and corrects its subtitle words.

Whisper misses slang, a short «не», interjections and punctuation, and sometimes writes a phrase that
nobody said (a «phantom»). The studio cuts the clip's sound to a light mono MP3 (in memory, no temp
files), sends it with the clip's words split into short timed lines, and gets each line back corrected.
The new text is laid over the SAME words (their timing never moves), so the per-word subtitles,
mutes and Ctrl+Z keep working: an extra word joins its neighbour, a word that was not said goes empty.
One request per clip; the next candidate model is asked only when one fails, does not answer in
REQUEST_TIMEOUT_MS or answers with something unusable. When nobody helps, the author is told why.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

from transcript_fixer import _letters

log = logging.getLogger("shorts_core")

LINE_WORDS = 10          # words per line sent to Gemini
LINE_GAP = 0.7           # a pause this long (s) starts a new line
MAX_CLIP_SEC = 200.0     # a story clip is up to ~3 min; longer is refused (the request would be heavy)
AUDIO_KBPS = 32          # mono 16 kHz MP3: ~240 KB a minute, speech stays clear
SHORT_WORD = 3           # an inserted word this short («не», «ну», «а») sticks to the NEXT word
MAX_INSERT = 3           # more new words in one place than this = made up, dropped
MAX_DELETE = 3           # a longer run of dropped words is kept (unless Gemini called its whole line phantom)
MIN_RUN_SIMILARITY = 0.3 # a changed run longer than 3 words must still look like what Whisper heard

REQUEST_TIMEOUT_MS = 20_000  # an answer takes 2–15 s; sometimes Google holds one request for minutes while a new one is quick
MAX_RPM_WAIT = 5.0           # an analysis used up this minute's requests: a longer wait is not worth it, ask the next model
SEEK_GAP = 30.0              # pieces further apart than this are read with their own seek
MIN_ANSWERED = 0.5           # Gemini must return at least this share of the lines, or the clip was not really checked

SCHEMA = {
    "type": "array",
    "items": {"type": "object", "properties": {"n": {"type": "integer"}, "t": {"type": "string"}},
              "required": ["n", "t"]},
}

QUOTA_MESSAGE = "Ліміт безкоштовного ключа Gemini на зараз вичерпано. Спробуй почистити субтитри пізніше."
QUOTA_DAY_MESSAGE = (
    "Ліміт безкоштовного ключа Gemini на сьогодні вичерпано. Субтитри не змінено, "
    "спробуй після 10:00 за Києвом, коли він оновиться."
)
BAD_KEY_MESSAGE = "Google не приймає ключ Gemini. Перевір його в «Налаштування → Ключ і розпізнавання»."
BUSY_MESSAGE = "Сервери Gemini зараз перевантажені. Субтитри не змінено, спробуй ще раз за хвилину."
SLOW_MESSAGE = "Gemini не відповів вчасно. Субтитри не змінено, спробуй ще раз."
OFFLINE_MESSAGE = "Немає зв'язку з Gemini. Перевір інтернет і спробуй ще раз."
BAD_ANSWER_MESSAGE = "Gemini відповів не так, як треба. Субтитри не змінено, спробуй ще раз."
MINUTE_MESSAGE = "Забагато запитів до Gemini за хвилину. Субтитри не змінено. Спробуй ще раз за хвилину."
FAILED_MESSAGE = "Gemini не зміг почистити субтитри. Нічого не змінено, спробуй ще раз."

_OFFLINE_MARKERS = ("getaddrinfo", "name or service", "name resolution", "connecterror", "connection refused",
                    "network is unreachable", "errno 11001", "errno 101")
_SLOW_MARKERS = ("timed out", "timeout", "deadline")
_BUSY_MARKERS = ("503", "unavailable", "overloaded", "high demand")


class CleanError(RuntimeError):
    """Nothing changed: the message is shown to the user as is."""


class BadAnswer(ValueError):
    """Gemini answered, but the answer does not cover the clip."""


def _failure_kind(e: Exception) -> str:
    """bad_key | quota | bad_answer | offline | slow | busy | other."""
    import ai_selector as ai
    if isinstance(e, ValueError):  # BadAnswer and broken JSON
        return "bad_answer"
    text = f"{type(e).__name__}: {e}".lower()
    # a timeout first: ai_selector takes the word «exceeded» in «504 DEADLINE_EXCEEDED» for a used-up limit
    for kind, markers in (("slow", _SLOW_MARKERS), ("offline", _OFFLINE_MARKERS)):
        if any(m in text for m in markers):
            return kind
    kind = ai._gemini_error_kind(str(e))
    if kind != "other":
        return kind
    return "busy" if any(m in text for m in _BUSY_MARKERS) else "other"


def _failure_message(kinds: Sequence[str], refusals: Sequence[str] = ()) -> str:
    """What to tell the author when no model helped (kinds: one per model asked, refusals: texts of the limit errors)."""
    if not kinds:
        return QUOTA_DAY_MESSAGE  # no models at all = every one is out of today's limit
    if all(k == "quota" for k in kinds):
        from ai_selector import quota_text
        return quota_text(list(refusals), QUOTA_DAY_MESSAGE, MINUTE_MESSAGE, QUOTA_MESSAGE)
    for kind, message in (("bad_key", BAD_KEY_MESSAGE), ("offline", OFFLINE_MESSAGE), ("slow", SLOW_MESSAGE),
                          ("busy", BUSY_MESSAGE), ("minute", MINUTE_MESSAGE), ("bad_answer", BAD_ANSWER_MESSAGE)):
        if kind in kinds:
            return message
    return FAILED_MESSAGE


def answered_lines(answer: Any, count: int) -> Dict[int, str]:
    """{line: text} for the lines Gemini really returned."""
    fixed: Dict[int, str] = {}
    for d in answer if isinstance(answer, list) else []:
        if isinstance(d, dict) and "n" in d and "t" in d:
            try:
                n = int(d["n"])
            except (TypeError, ValueError):
                continue
            if 0 <= n < count:
                fixed[n] = str(d["t"] or "").strip()
    return fixed


def check_answer(answer: Any, count: int) -> None:
    """An empty or half answer must not look like «nothing to fix», nor wipe all the subtitles."""
    fixed = answered_lines(answer, count)
    if len(fixed) < max(1, count * MIN_ANSWERED):
        raise BadAnswer(f"only {len(fixed)} of {count} lines answered")
    if count > 1 and not any(fixed.values()):
        raise BadAnswer(f"all {count} lines came back empty")


# ─── Lines ───────────────────────────────────────────────────────────────────

def make_lines(words: Sequence[Dict[str, Any]]) -> List[List[int]]:
    """Word indexes grouped into short lines: a new line after LINE_WORDS words or a pause."""
    lines: List[List[int]] = []
    for i, w in enumerate(words):
        if (not lines or len(lines[-1]) >= LINE_WORDS
                or float(w["start"]) - float(words[lines[-1][-1]]["end"]) > LINE_GAP):
            lines.append([])
        lines[-1].append(i)
    return lines


def _ts(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 60)}:{t % 60:04.1f}"


def build_prompt(words: Sequence[Dict[str, Any]], lines: List[List[int]], language: str) -> str:
    body = "\n".join(
        f"{n}|{_ts(words[ln[0]]['start'])}-{_ts(words[ln[-1]]['end'])}|{' '.join(words[i]['word'] for i in ln)}"
        for n, ln in enumerate(lines))
    return (
        f"До цього повідомлення додано звук короткого кліпу (основна мова відео: {language}). Нижче — його субтитри від Whisper, "
        "рядок за рядком у вигляді «<n>|<час від початку кліпу>|<текст>». Послухай звук і виправ кожен рядок так, "
        "щоб він точно передавав сказане:\n"
        "- МОВА: кожну фразу пиши тією мовою, якою її реально сказали. Люди можуть говорити іншою мовою, ніж основна "
        "(наприклад, російською в українському відео) або суржиком: тоді пиши саме так, російською чи суржиком, "
        "НЕ перекладай і НЕ «виправляй» на основну мову. Назви міст, імена й слова — як їх вимовили "
        "(сказали «Харьков» — пиши «Харьков»). Якщо Whisper записав російську фразу українськими словами — поверни її російською;\n"
        "- неправильно почуті слова, сленг, суржик і розмовні форми пиши так, як їх реально сказали;\n"
        "- додай пропущені слова, особливо «не»/«no», короткі слова й вигуки (ой, ага, ну, wow);\n"
        "- розстав нормальну пунктуацію й великі літери;\n"
        "- якщо цілого рядка в звуці немає зовсім (Whisper його вигадав) — поверни для нього порожній текст;\n"
        "- НЕ повторюй текст інших рядків і нічого не вигадуй;\n"
        "- НЕ перекладай, НЕ перефразовуй, НЕ скорочуй, НЕ міняй порядок слів і НЕ перенось слова між рядками, навіть якщо речення починається посеред рядка; "
        "слова, вирізані зірочками (с**а), лишай як є; якщо не впевнений — лиши як було.\n\n"
        + body + "\n\n"
        'Поверни ВИКЛЮЧНО JSON масив [{"n": 0, "t": "виправлений текст рядка"}, ...] для всіх рядків.'
    )


# ─── Laying the new text over the old words ──────────────────────────────────

def align(old: Sequence[str], new: Sequence[str], phantom: Optional[set] = None) -> List[str]:
    """The new words spread over the old ones (same count, same order), matched over the WHOLE clip,
    so Gemini moving a word to the next line changes nothing.
    Matching words keep their place; a changed run is spread over the old run; an inserted word joins
    the next word when it is short («не знаю»), otherwise the previous one. Guards against made-up text:
    an insertion of more than MAX_INSERT words, a long run that does not look like what was heard,
    and a long deletion (except whole lines Gemini called phantom, `phantom` = old word indexes) keep the old words."""
    n = len(old)
    phantom = phantom or set()
    o_tok: List[str] = []
    owner: List[int] = []
    for k, w in enumerate(old):
        for t in (w.split() or [""]):
            o_tok.append(t)
            owner.append(k)
    out: List[List[str]] = [[] for _ in range(n)]

    def keep(i1: int, i2: int) -> None:
        for d in range(i1, i2):
            out[owner[d]].append(o_tok[d])

    a = [_letters(t) for t in o_tok]
    b = [_letters(t) for t in new]
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            for d in range(i2 - i1):
                out[owner[i1 + d]].append(new[j1 + d])
        elif op == "replace":
            owners = list(dict.fromkeys(owner[i1:i2]))
            toks, m, k = list(new[j1:j2]), j2 - j1, len(owners)
            similar = difflib.SequenceMatcher(None, "".join(a[i1:i2]), "".join(b[j1:j2]), autojunk=False).ratio()
            if m > 2 * k + 2 or m - k > MAX_INSERT or (max(k, m) > 3 and similar < MIN_RUN_SIMILARITY):
                keep(i1, i2)
            elif m >= k:
                for q, ow in enumerate(owners):
                    out[ow].extend(toks[q * m // k:(q + 1) * m // k])
            else:
                for j, t in enumerate(toks):
                    out[owners[min(k - 1, round((j + 0.5) * k / m - 0.5))]].append(t)
        elif op == "insert":
            if j2 - j1 > MAX_INSERT:
                continue
            prev = owner[i1 - 1] if i1 > 0 else None
            nxt = owner[i1] if i1 < len(o_tok) else None
            if prev is None and nxt is None:
                continue
            for t in new[j1:j2]:
                short = len(_letters(t)) <= SHORT_WORD
                # joining the next word puts it before that word's own tokens: they are added later, in order
                out[nxt if (nxt is not None and (short or prev is None)) else prev].append(t)
        elif op == "delete":
            if i2 - i1 > MAX_DELETE and not all(owner[d] in phantom for d in range(i1, i2)):
                keep(i1, i2)
    return [" ".join(t) for t in out]


def align_line(old: Sequence[str], new_text: str) -> List[str]:
    """One line on its own (an empty answer = the whole line was not said)."""
    return align(old, new_text.split(), set(range(len(old))) if not new_text.strip() else set())


def plan_changes(words: Sequence[Dict[str, Any]], lines: List[List[int]], answer: Any) -> Dict[str, Any]:
    """{"next": {word id: new text}, "rows": [{t, was, now}], "changed": n} from Gemini's [{n, t}].
    A line Gemini skipped stays as it was; an empty line means «not said» (its words may go)."""
    fixed = answered_lines(answer, len(lines))
    old = [str(w["word"]) for w in words]
    stream: List[str] = []
    phantom: set = set()
    for n, ln in enumerate(lines):
        text = fixed.get(n)
        if text is None:
            text = " ".join(old[i] for i in ln)
        elif not text:
            phantom.update(ln)
        stream.extend(text.split())
    new = align(old, stream, phantom)
    nxt = {str(words[i]["id"]): new[i] for i in range(len(words)) if new[i] != old[i]}
    rows: List[Dict[str, Any]] = []
    for ln in lines:
        if any(new[i] != old[i] for i in ln):
            rows.append({"t": round(float(words[ln[0]]["start"]), 2), "was": " ".join(old[i] for i in ln),
                         "now": " ".join(new[i] for i in ln if new[i])})
    return {"next": nxt, "rows": rows, "changed": len(nxt)}


# ─── Sound and Gemini ────────────────────────────────────────────────────────

def clip_audio(source: str, start: float, end: float, timeout: int = 60) -> bytes:
    """The clip's sound as a light mono MP3, read from ffmpeg's output (no file on disk)."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", os.path.abspath(source),
           "-t", f"{max(0.1, end - start):.3f}", "-vn", "-ac", "1", "-ar", "16000",
           "-c:a", "libmp3lame", "-b:a", f"{AUDIO_KBPS}k", "-f", "mp3", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CleanError("Не вдалося вирізати звук кліпу. Чи на місці файл відео?") from e
    if proc.returncode != 0 or len(proc.stdout) < 500:
        log.warning(f"Subtitle clean: ffmpeg failed ({proc.stderr[-300:]!r})")
        raise CleanError("Не вдалося вирізати звук кліпу. Чи на місці файл відео?")
    return proc.stdout


class NoAnswer(RuntimeError):
    """No model helped. kinds: why, one per model asked (see _failure_kind); refusals: texts of the limit errors."""

    def __init__(self, kinds: Sequence[str], refusals: Sequence[str] = ()):
        super().__init__(", ".join(kinds) or "no models")
        self.kinds, self.refusals = list(kinds), list(refusals)


def ask_models(contents: List[Any], schema: Dict[str, Any], check: Callable[[Any], Any], models: Optional[Sequence[str]] = None,
               client=None, what: str = "Subtitle clean") -> tuple[Any, str]:
    """(check(parsed JSON answer), model) from the first candidate model that answers properly; one request each.
    check raises ValueError (BadAnswer) for an answer that is of no use. NoAnswer when every model failed."""
    import ai_selector as ai

    if client is None:
        try:
            client = ai.get_gemini_client()
        except Exception as e:
            raise NoAnswer(["bad_key"]) from e
    kinds: List[str] = []
    refusals: List[str] = []
    for model_name in (models if models is not None else ai.available_models()):
        if ai._rate_limiter.wait_time(model_name, ai._max_rpm()) > MAX_RPM_WAIT:
            kinds.append("minute")
            log.warning(f"{what}: {model_name} skipped, this minute's requests are used up")
            continue
        t0 = time.monotonic()
        try:
            response = ai._generate(client, model_name, contents, schema, temperature=0.0, timeout_ms=REQUEST_TIMEOUT_MS)
            data = check(json.loads(ai._strip_fences((response.text or "").strip())))
            log.info(f"{what}: {model_name} answered in {time.monotonic() - t0:.1f} s")
            return data, model_name
        except Exception as e:
            kind = _failure_kind(e)
            kinds.append(kind)
            log.warning(f"{what}: {model_name} failed after {time.monotonic() - t0:.1f} s: {kind} ({e})")
            if kind == "quota":
                refusals.append(str(e))
            if kind == "quota" and ai._is_daily_quota(str(e)):
                ai.mark_exhausted_today(model_name)
            if kind == "bad_key":
                break
    raise NoAnswer(kinds, refusals)


def ask_gemini(audio: bytes, prompt: str, models: Optional[Sequence[str]] = None, client=None,
               line_count: int = 0) -> tuple[Any, str]:
    """The corrected lines and the model that gave them. line_count: how many lines were asked about (0 = the answer is not checked)."""
    from google.genai import types

    def check(data: Any) -> Any:
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [])
        if line_count:
            check_answer(data, line_count)
        return data
    try:
        return ask_models([types.Part.from_bytes(data=audio, mime_type="audio/mp3"), prompt], SCHEMA, check, models, client)
    except NoAnswer as e:
        raise CleanError(_failure_message(e.kinds, e.refusals)) from e


def kept_spans(clip_start: float, clip_end: float, cuts: Optional[Sequence[Sequence[float]]]) -> List[tuple[float, float]]:
    """The pieces of the clip that really play (source seconds): the clip without its cut pauses and glue seams."""
    spans: List[tuple[float, float]] = []
    pos = clip_start
    for a, b in sorted((float(x), float(y)) for x, y in (cuts or [])):
        a, b = max(a, clip_start), min(b, clip_end)
        if b <= a or a < pos:
            pos = max(pos, b)
            continue
        if a - pos > 0.05:
            spans.append((pos, a))
        pos = b
    if clip_end - pos > 0.05:
        spans.append((pos, clip_end))
    return spans or [(clip_start, clip_end)]


def clip_audio_spans(source: str, spans: Sequence[tuple[float, float]], timeout: int = 90) -> bytes:
    """Sound of several pieces of the source joined one after another (one ffmpeg run).
    ffmpeg jumps to the pieces: read from the start, a clip at the end of a 3-hour video took over 90 s."""
    if len(spans) == 1:
        return clip_audio(source, spans[0][0], spans[0][1])
    inputs: List[tuple[float, float]] = []  # (from, to) read by each ffmpeg input: neighbour pieces share one
    trims: List[str] = []
    for i, (a, b) in enumerate(spans):
        if inputs and a - inputs[-1][1] <= SEEK_GAP:
            inputs[-1] = (inputs[-1][0], b)
        else:
            inputs.append((max(0.0, a), b))
        base = inputs[-1][0]
        trims.append(f"[{len(inputs) - 1}:a]atrim=start={a - base:.3f}:end={b - base:.3f},asetpts=PTS-STARTPTS[a{i}];")
    graph = "".join(trims) + "".join(f"[a{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=0:a=1,aformat=sample_rates=16000:channel_layouts=mono[o]"
    cmd = ["ffmpeg", "-v", "error"]
    for a, b in inputs:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{b - a + 0.5:.3f}", "-vn", "-i", os.path.abspath(source)]
    cmd += ["-filter_complex", graph, "-map", "[o]",
           "-c:a", "libmp3lame", "-b:a", f"{AUDIO_KBPS}k", "-f", "mp3", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CleanError("Не вдалося вирізати звук кліпу. Чи на місці файл відео?") from e
    if proc.returncode != 0 or len(proc.stdout) < 500:
        log.warning(f"Subtitle clean: ffmpeg failed ({proc.stderr[-300:]!r})")
        raise CleanError("Не вдалося вирізати звук кліпу. Чи на місці файл відео?")
    return proc.stdout


def clean_clip(source: str, clip_start: float, clip_end: float, words: Sequence[Dict[str, Any]],
               language: str, ask: Optional[Callable[[bytes, str], tuple[Any, str]]] = None,
               cuts: Optional[Sequence[Sequence[float]]] = None) -> Dict[str, Any]:
    """words: [{id, start, end, word}] with times from the clip start (the subtitles as the author sees them).
    cuts: the clip's cut pauses / glue seams in source seconds; only the played pieces are heard and counted."""
    words = [w for w in words if str(w.get("word") or "").strip()]
    if not words:
        raise CleanError("У кліпі немає субтитрів, чистити нічого.")
    spans = kept_spans(clip_start, clip_end, cuts)
    if sum(b - a for a, b in spans) > MAX_CLIP_SEC:
        raise CleanError("Кліп задовгий для чистки за звуком (більше 3 хв).")
    words = sorted(words, key=lambda w: float(w["start"]))
    # Gemini hears only the played pieces, so its times are play time (cut-out gaps do not count)
    cut_list = [(a - clip_start, b - clip_start) for a, b in
                zip([s[1] for s in spans[:-1]], [s[0] for s in spans[1:]])]
    def played(t: float) -> float:
        return t - sum(max(0.0, min(t, y) - x) for x, y in cut_list)
    timed = [{**w, "start": played(float(w["start"])), "end": played(float(w["end"]))} for w in words]
    lines = make_lines(timed)
    audio = clip_audio_spans(source, spans)
    prompt = build_prompt(timed, lines, language)
    answer, model = ask(audio, prompt) if ask else ask_gemini(audio, prompt, line_count=len(lines))
    out = plan_changes(timed, lines, answer)
    log.info(f"Subtitle clean with {model}: {out['changed']} of {len(words)} words changed, {len(out['rows'])} lines")
    return {**out, "model": model, "words": len(words)}
