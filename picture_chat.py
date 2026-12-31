"""
picture_chat.py — «Чат» of a FINISHED video, where the chat is only a part of the picture (no link to the recording).

Two uses of the same box around the chat:
- «З відео»: this piece of the picture, larger, on the 9:16 clip. Where it cannot be read (blurred by the editor, a pale
  background, no chat at all) the studio hides it: `watch()` measures the letters, no Gemini.
- «Стрічка» / «Репліки»: Gemini reads the messages of ONE clip from a few crops (one request, on the author's click) and
  chat_plate.py draws them anew. Nicks are not kept: on a bright background Gemini made them up, the texts were right.

The box is searched once per video by one more request; the author can move it («Рамки на кадрі»).
Everything is kept in web_output/<id>/picture_chat.json: {"box", "auto", "reads": [{"a", "b", "messages"}],
"seen": [{"box", "a", "b", "marks": [[t, share], ...]}]}, times in seconds of the source.
"""
from __future__ import annotations

import logging
import math
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Sequence, Tuple

import stream_chat
import subtitle_cleaner

log = logging.getLogger("shorts_core")

OUT_W, OUT_H = 1080, 1920
SIZE = 74                    # width of the piece on the phone, % (the author's slider: SIZE_MIN…SIZE_MAX)
SIZE_MIN, SIZE_MAX = 40, 100
TALL = 0.72                  # height of the piece : its width at most. A long chat shows its last messages, not half the phone of small letters
LEFT, RADIUS = 40, 34

CROPS = 30                   # at most so many pictures in one request (about 300 tokens each)
STEP = 2.0                   # seconds between them on a short clip
CROP_H = 840                 # the letters of a chat are small: the crop is enlarged for Gemini
REUSE = 2.0                  # the clip's edge may move this far before its chat has to be read again
KEEP = 60                    # so many clips' readings and measures are kept

FPS = 2                      # pictures a second for watch()
STROKES = 2.0                # % of the box under thin light strokes: less = nobody can read it (blur 0–0.5, text 3–10)
STROKES_LOW = 0.7            # never lower than this, however little text the chat has
SHORT_GONE, SHORT_SEEN = 1.0, 1.5   # shorter hidden / shown pieces would only blink


class PictureChatError(Exception):
    """Says in human words why there is no chat."""


# ─── The box on the phone (twins: picTail(), picRect() in frontend/js/vx/chat.js) ─────────

def clean_box(raw: Any) -> Optional[List[float]]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in raw):
        return None
    x, y = max(0.0, min(0.96, float(raw[0]))), max(0.0, min(0.96, float(raw[1])))
    w, h = max(0.04, min(1 - x, float(raw[2]))), max(0.04, min(1 - y, float(raw[3])))
    return [round(v, 4) for v in (x, y, w, h)]


def tail(box: Sequence[float], src_w: int, src_h: int) -> List[float]:
    """The part of the box that is shown: its bottom, where the new messages come."""
    h = min(box[3], TALL * box[2] * src_w / src_h)
    return [box[0], round(box[1] + box[3] - h, 4), box[2], round(h, 4)]


def rect(box: Sequence[float], src_w: int, src_h: int, size: Optional[float] = None, left: Optional[float] = None) -> Tuple[int, int, int]:
    """(x, w, h) of the enlarged piece (tail()) on the phone, px. size: its width, left: where it starts, % of the phone."""
    even = lambda v: max(2, math.floor(v / 2 + 0.5) * 2)
    ratio = (box[3] * src_h) / (box[2] * src_w)
    w = min(OUT_W, even(OUT_W * (SIZE if size is None else size) / 100))
    h = even(w * ratio)
    if h > OUT_H:  # a very tall chat
        w, h = even(w * OUT_H / h), OUT_H
    x = min(LEFT, (OUT_W - w) // 2) if left is None else 2 * int(max(0, min(OUT_W - w, OUT_W * left / 100)) / 2)
    return x, w, h


# ─── Can it be read? ──────────────────────────────────────────────────────────

def strokes(crop: Any) -> float:
    """% of the picture under thin, light, colourless strokes: the letters of a chat. Blurred letters are neither thin nor
    light, on a pale background they do not stand out."""
    import cv2
    import numpy as np
    k = 280 / crop.shape[0]
    img = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    lo, hi = img.min(axis=2), img.max(axis=2)
    thin = cv2.morphologyEx(lo, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    return float(((thin > 70) & (lo > 140) & (hi.astype(np.int16) - lo < 50)).mean() * 100)


def _px(box: Sequence[float], w: int, h: int) -> Tuple[int, int, int, int]:
    x, y = int(box[0] * w) // 2 * 2, int(box[1] * h) // 2 * 2
    return x, y, max(8, min(w - x, int(box[2] * w)) // 2 * 2), max(8, min(h - y, int(box[3] * h)) // 2 * 2)


def watch(source: str, box: Sequence[float], a: float, b: float) -> List[List[float]]:
    """[[second of the source, strokes()], ...] FPS times a second."""
    import numpy as np
    from vertical_render import probe_size
    x, y, w, h = _px(box, *probe_size(source))
    a = max(0.0, a)
    try:
        proc = subprocess.run(["ffmpeg", "-v", "error", "-skip_frame", "noref", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", os.path.abspath(source), "-an",
                               "-vf", f"fps={FPS},crop={w}:{h}:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                              capture_output=True, timeout=300)
    except subprocess.TimeoutExpired as e:
        raise PictureChatError("Кадри відео читаються задовго.") from e
    size = w * h * 3
    if proc.returncode != 0 or len(proc.stdout) < size:
        raise PictureChatError("Не вдалося прочитати кадри відео.")
    frames = np.frombuffer(proc.stdout, dtype=np.uint8)[:len(proc.stdout) // size * size].reshape(-1, h, w, 3)
    return [[round(a + i / FPS, 2), round(strokes(f), 2)] for i, f in enumerate(frames)]


def shown(marks: Sequence[Sequence[float]], a: float, b: float) -> List[List[float]]:
    """The pieces of a…b where the chat can be read. A chat of few words has fewer strokes, so the line depends on the clip."""
    marks = [m for m in marks if a - 1 / FPS <= m[0] <= b + 1 / FPS]
    if not marks:
        return [[a, b]]
    best = sorted(m[1] for m in marks)[int(0.85 * (len(marks) - 1))]
    line = max(STROKES_LOW, min(STROKES, 0.35 * best))
    runs: List[List[Any]] = []       # [from, to, can be read]
    for t, share in marks:
        ok = share >= line
        if runs and runs[-1][2] == ok:
            runs[-1][1] = t + 1 / FPS
        else:
            runs.append([t, t + 1 / FPS, ok])
    for good, short in ((False, SHORT_GONE), (True, SHORT_SEEN)):
        merged: List[List[Any]] = []
        for k, (x, y, ok) in enumerate(runs):
            if ok == good and y - x < short and len(runs) > 1:
                ok = not good
            if merged and merged[-1][2] == ok:
                merged[-1][1] = y
            else:
                merged.append([x, y, ok])
        runs = merged
    out = [[max(a, x), min(b, y)] for x, y, ok in runs if ok]
    out = [[round(x, 2), round(y, 2)] for x, y in out if y - x > 0.05]
    if out and out[0][0] - a < 0.6:
        out[0][0] = a
    if out and b - out[-1][1] < 0.6:
        out[-1][1] = b
    return out


# ─── Gemini ───────────────────────────────────────────────────────────────────

_OWN_WORDS = {
    subtitle_cleaner.QUOTA_MESSAGE: "Ліміт безкоштовного ключа Gemini на зараз вичерпано. Спробуй прочитати чат пізніше.",
    subtitle_cleaner.FAILED_MESSAGE: "Gemini не зміг прочитати чат. Спробуй ще раз.",
}


def _ask(contents: List[Any], schema: Dict[str, Any], check: Any, ask: Any = None) -> Any:
    try:
        return (ask or subtitle_cleaner.ask_models)(contents, schema, check, what="Picture chat")[0]
    except subtitle_cleaner.NoAnswer as e:
        text = subtitle_cleaner._failure_message(e.kinds, e.refusals)
        raise PictureChatError(_OWN_WORDS.get(text) or text.replace("Субтитри не змінено, спробуй", "Спробуй").replace("Субтитри не змінено. ", "")) from e


def _picture(source: str, t: float, vf: str) -> Optional[bytes]:
    try:
        proc = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", os.path.abspath(source), "-frames:v", "1", "-vf", vf,
                               "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "image2pipe", "-"], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None
    return proc.stdout if proc.returncode == 0 and len(proc.stdout) > 500 else None


def _pictures(source: str, times: Sequence[float], vf: str) -> List[Tuple[float, bytes]]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        got = [(t, p) for t, p in zip(times, pool.map(lambda t: _picture(source, t, vf), times)) if p]
    if not got:
        raise PictureChatError("Не вдалося прочитати кадри відео.")
    return got


def _parts(pictures: Sequence[Tuple[float, bytes]], label: str) -> List[Any]:
    from google.genai import types
    out: List[Any] = []
    for n, (_, data) in enumerate(pictures):
        out += [f"{label} {n}:", types.Part.from_bytes(data=data, mime_type="image/jpeg")]
    return out


BOX_SCHEMA = {"type": "object", "properties": {"found": {"type": "boolean"}, "box_2d": {"type": "array", "items": {"type": "integer"}}}, "required": ["found"]}
BOX_PROMPT = (
    "Це кадри одного відео зі стріму. Знайди на них чат глядачів: стовпчик коротких повідомлень «нік: текст», які пишуть різні люди. "
    "Донати, субтитри, меню гри й описи відео це не чат. Поверни found і box_2d = [ymin, xmin, ymax, xmax] у частках 0–1000: "
    "прямокутник, у якому стоять повідомлення, однаковий для цих кадрів. Немає чату — found: false."
)


def _box_answer(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("found"), bool):
        raise subtitle_cleaner.BadAnswer("no found")
    if not data["found"]:
        return {"box": None}
    v = data.get("box_2d")
    if not isinstance(v, list) or len(v) != 4 or not all(isinstance(n, (int, float)) and 0 <= n <= 1000 for n in v) or v[2] - v[0] < 40 or v[3] - v[1] < 40:
        raise subtitle_cleaner.BadAnswer(f"no such box: {v}")
    return {"box": clean_box([v[1] / 1000, v[0] / 1000, (v[3] - v[1]) / 1000, (v[2] - v[0]) / 1000])}


def find_box(source: str, spans: Sequence[Sequence[float]], ask: Any = None) -> Optional[List[float]]:
    """Where the chat is on the picture during these pieces of the video (one request); None = no chat there."""
    times = _times(spans, 3)
    return _ask([*_parts(_pictures(source, times, "scale=1280:-2"), "Кадр"), BOX_PROMPT], BOX_SCHEMA, _box_answer, ask)["box"]


READ_SCHEMA = {"type": "object", "properties": {"messages": {"type": "array", "items": {"type": "object", "properties": {
    "nick": {"type": "string"}, "text": {"type": "string"}, "first": {"type": "integer"}}, "required": ["nick", "text", "first"]}}}, "required": ["messages"]}
READ_PROMPT = (
    "Це чат глядачів стріму, вирізаний з відео: картинки йдуть за часом. Випиши повідомлення згори вниз у порядку, як вони з'являлися. "
    "first = номер картинки, на якій повідомлення видно ВПЕРШЕ. Те саме повідомлення, що лишилося на наступних картинках, вдруге не пиши. "
    "nick = хто написав, text = лише слова повідомлення, без ніку й значків перед ним.\n"
    "- пиши текст буква в букву, з помилками й сленгом, не перекладай і не виправляй;\n"
    "- картинку-смайл пиши як [emote];\n"
    "- повідомлення, яке обрізане краєм, розмите або не читається, пропусти: нічого не вгадуй;\n"
    "- немає жодного читабельного повідомлення — поверни порожній список."
)


def _read_answer(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, dict):
        data = data.get("messages")
    if not isinstance(data, list):
        raise subtitle_cleaner.BadAnswer("no messages")
    out, before = [], set()
    for d in data[:200]:
        if not isinstance(d, dict) or not isinstance(d.get("text"), str):
            continue
        text = " ".join(re.sub(r"\[\s*emotes?\s*\]", " ", d["text"], flags=re.I).split())[:200]
        try:
            first = max(0, int(d.get("first") or 0))
        except (TypeError, ValueError):
            first = 0
        key = (str(d.get("nick") or "").lower(), text.lower(), first // 4)  # the same line listed again for the next picture
        if text and key not in before and (key[0], key[1], key[2] - 1) not in before:
            before.add(key)
            out.append({"text": text, "first": first})
    return out


def _times(spans: Sequence[Sequence[float]], count: int) -> List[float]:
    """`count` moments spread evenly over the pieces."""
    total = sum(b - a for a, b in spans)
    out = []
    for i in range(count):
        left = total * (i + 0.5) / count
        for a, b in spans:
            if left <= b - a:
                out.append(round(a + left, 3))
                break
            left -= b - a
    return out


def read(source: str, box: Sequence[float], spans: Sequence[Sequence[float]], ask: Any = None) -> List[Dict[str, Any]]:
    """The messages seen in these pieces of the video (one request): {"id", "t", "nick": "", "color", "text"}, t in seconds of
    the source. What already stood there at the start gets a time before it."""
    from vertical_render import probe_size
    total = sum(b - a for a, b in spans)
    times = _times(spans, max(2, min(CROPS, round(total / STEP))))
    w, h = probe_size(source)
    x, y, cw, ch = _px(box, w, h)
    k = min(3.0, CROP_H / ch)
    pictures = _pictures(source, times, f"crop={cw}:{ch}:{x}:{y},scale={round(cw * k / 2) * 2}:{round(ch * k / 2) * 2}:flags=lanczos")
    times = [t for t, _ in pictures]
    found = _ask([*_parts(pictures, "Картинка"), READ_PROMPT], READ_SCHEMA, _read_answer, ask)
    start, out = float(spans[0][0]), []
    for first in sorted({m["first"] for m in found}):
        group = [m for m in found if m["first"] == first]
        k = min(first, len(times) - 1)
        for i, m in enumerate(group):
            if k == 0:
                t = start - 0.5 * (len(group) - i)
            else:  # it came somewhere between the two pictures
                t = times[k - 1] + (times[k] - times[k - 1]) * (i + 1) / (len(group) + 1)
            n = len(out)
            out.append({"id": f"p{round(start * 10)}-{n}", "t": round(t, 2), "nick": "", "color": stream_chat._nick_color(f"{m['text']}{n}"), "text": m["text"]})
    log.info(f"Picture chat: {len(out)} messages from {len(times)} pictures")
    return out


# ─── What is kept ─────────────────────────────────────────────────────────────

def reading(data: Dict[str, Any], a: float, b: float) -> Optional[Dict[str, Any]]:
    """The latest reading that covers this clip."""
    return next((r for r in reversed(data.get("reads") or []) if r["a"] <= a + REUSE and b <= r["b"] + REUSE), None)


def measured(data: Dict[str, Any], a: float, b: float) -> Optional[List[List[float]]]:
    s = next((s for s in reversed(data.get("seen") or []) if s["box"] == data.get("box") and s["a"] <= a + 0.01 and b <= s["b"] + 0.01), None)
    return s["marks"] if s else None


def keep(data: Dict[str, Any], name: str, item: Dict[str, Any]) -> None:
    data[name] = [*(data.get(name) or []), item][-KEEP:]
