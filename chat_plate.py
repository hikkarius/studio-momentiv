"""
chat_plate.py — how the stream chat looks on a 9:16 clip: «Стрічка» (rows running up) and «Репліки» (white cards).

The words are laid out here once (`layout`: line breaks, places of the emoji), for the render and for the phone preview
alike. The render draws the changing picture as a few PNGs that ffmpeg lays over the video (`frames`); the preview draws
the same on its canvas (frontend/js/vx/chat.js). Twins: place() ↔ place(), schedule() ↔ schedule(), pop() ↔ pop(),
strip_rows() ↔ stripRows(). All sizes are px of the 1080×1920 phone, times are seconds of the finished clip (pauses out).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import emoji_plate
import vertical_render

OUT_W, OUT_H = 1080, 1920
MODES = ("strip", "replies")
FONTS = {"nick": "Rubik-Black.ttf", "bold": "Rubik-Bold.ttf", "text": "Rubik-Medium.ttf"}

STRIP = {"size": 44, "row": 74, "x": 40, "w": 900, "rows": 4, "pad_top": 60, "pad": 36, "gap": 0.45}
BARE = {"dot": 9, "text": 34, "pad": 40, "top": 71, "h": 108}   # messages read from the picture have no nick: a dot in a row, words only on a card
CARD = {"nick": 34, "text": 50, "row": 58, "ava": 98, "pad": 28, "gap": 26, "tw": 640, "r": 46, "tail": 8, "x": 44, "between": 24}
REPLY_SEC, REPLY_GAP = 3.5, 1.0   # how long a reply stays; the shortest time between two appearing
POP_SEC, OUT_SEC = 0.25, 0.15
FPS = 30


def _jsround(v: float) -> int:
    return int(v + 0.5)  # Math.round of the twins


# ─── Layout of the words ──────────────────────────────────────────────────────

@lru_cache(maxsize=None)
def _metrics(kind: str) -> "vertical_render._FontMetrics":
    return vertical_render._FontMetrics(vertical_render.FONTS_DIR / FONTS[kind])


def _width(kind: str, text: str, size: float) -> float:
    m = _metrics(kind)
    last = len(m.adv) - 1
    return sum(m.adv[min(m.cmap.get(ord(ch), 0), last)] for ch in text) * size / m.upm


def _known(kind: str, text: str) -> str:
    """Without the characters the font has no picture for (they would be empty boxes)."""
    cmap = _metrics(kind).cmap
    return re.sub(r"\s+", " ", "".join(ch for ch in text if emoji_plate.is_mark(ch) or ch == " " or cmap.get(ord(ch)))).strip()


def _wrap(text: str, kind: str, size: float, width: float, lines: int, indent: float = 0.0) -> Tuple[List[List[Dict[str, Any]]], float]:
    """(lines of runs {"x", "s": text} or {"x", "e": emoji key}, the widest line). The first line starts at `indent`;
    what does not fit in `lines` ends with «…»."""
    marked, keys = emoji_plate.extract(text)
    words = _known(kind, marked).split()
    side, space = size * 1.05, _width(kind, " ", size)

    def wide(word: str) -> float:
        return sum(side if emoji_plate.is_mark(ch) else _width(kind, ch, size) for ch in word)

    rows: List[List[str]] = [[]]
    x = indent
    for word in words:
        while wide(word) > width:  # one endless word («ахахаха…»): as much of it as fits
            word = word[:-1]
        if x + wide(word) > width and (rows[-1] or x > 0):
            if len(rows) == lines:
                while rows[-1] and x - space + wide("…") > width:
                    x -= wide(rows[-1].pop()) + space
                rows[-1].append("…")
                break
            rows.append([])
            x = 0.0
        rows[-1].append(word)
        x += wide(word) + space
    out, widest = [], 0.0
    for k, row in enumerate(rows):
        x = indent if k == 0 else 0.0
        runs: List[Dict[str, Any]] = []
        for word in row:
            for bit in re.findall(rf"[{chr(emoji_plate.MARK0)}-{chr(emoji_plate.MARK0 + 255)}]|[^{chr(emoji_plate.MARK0)}-{chr(emoji_plate.MARK0 + 255)}]+", word):
                if emoji_plate.is_mark(bit[0]):
                    runs.append({"x": round(x, 1), "e": keys[ord(bit) - emoji_plate.MARK0]})
                elif bit == "…" and runs and "s" in runs[-1]:
                    runs[-1]["s"] += bit
                elif runs and "s" in runs[-1]:
                    runs[-1]["s"] += " " + bit
                else:
                    runs.append({"x": round(x, 1), "s": bit})
                x += wide(bit)
            x += space
        widest = max(widest, x - space)
        out.append(runs)
    return out, widest


def _dark(color: str) -> str:
    """The circle on a white card: the nick's colour, dark enough for a white letter."""
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    k = min(1.0, 120 / max(1.0, 0.299 * r + 0.587 * g + 0.114 * b))
    return "".join(f"{round(v * k):02X}" for v in (r, g, b))


def layout(m: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """{"strip", "reply"} of one message, or None when nothing of it can be drawn (only pictures we do not have)."""
    if not m["nick"]:
        rows, _ = _wrap(m["text"], "text", STRIP["size"], STRIP["w"], 2, BARE["text"])
        lines, tw = _wrap(m["text"], "bold", CARD["text"], CARD["tw"], 2)
        if not any(rows):
            return None
        return {"strip": {"nick": "", "color": m["color"], "lines": rows},
                "reply": {"nick": "", "color": "", "letter": "", "lines": lines, "w": round(tw + 2 * BARE["pad"]), "h": BARE["h"] + (len(lines) - 1) * CARD["row"]}}
    nick = _known("nick", emoji_plate.clean(m["nick"])) or "глядач"
    nick = "".join(ch for ch in nick if not emoji_plate.EMOJI_RE.match(ch)).strip() or "глядач"
    s, c = STRIP, CARD
    nw = _width("nick", nick + ":", s["size"])
    rows, _ = _wrap(m["text"], "text", s["size"], s["w"], 2, nw + 12)
    if not any(rows):
        return None
    lines, tw = _wrap(m["text"], "bold", c["text"], c["tw"], 2)
    short = nick
    while _width("text", short, c["nick"]) > c["tw"]:
        short = short[:-1]
    tw = max(tw, _width("text", short, c["nick"]))
    w = c["pad"] + c["ava"] + c["gap"] + tw + c["pad"] + 16
    h = 160 + (len(lines) - 1) * c["row"]
    letter = next((ch for ch in nick if ch.isalnum()), nick[0]).upper()
    return {"strip": {"nick": nick + ":", "color": m["color"], "lines": rows},
            "reply": {"nick": short, "color": _dark(m["color"]), "letter": letter, "lines": lines, "w": round(w), "h": h}}


# ─── Where and when ───────────────────────────────────────────────────────────

def area_h(mode: str) -> int:
    if mode == "strip":
        return STRIP["pad_top"] + STRIP["rows"] * STRIP["row"] + STRIP["pad"]
    return 2 * 160 + CARD["row"] + CARD["between"]  # two cards, one of them of two lines (two such ones hang lower)


def place(mode: str, sp: Dict[str, Any], cap: Optional[float], hook: Optional[float], y: Optional[float] = None, h: Optional[int] = None, k: float = 1.0) -> int:
    """The top of the chat, px. By itself: «Стрічка» at the bottom of the game, «Репліки» at its top, moved off the
    subtitles (cap), the title (hook; both are heights in %) and the webcam window. y: the height the author chose, %.
    mode «pic»: a piece of the picture h px tall, at the bottom of the game too. k: the author's size of the other two."""
    h = _jsround(area_h(mode) * k) if h is None else h
    if y is not None:
        return int(max(0, min(OUT_H - h, OUT_H * float(y) / 100)))
    parts = sp.get("parts") or []
    game = next((p["dst"] for p in parts if p["role"] == "game"), [0, 0, OUT_W, OUT_H])
    cam = next((p["dst"] for p in parts if p["role"] == "cam"), None)
    busy = [(OUT_H * v / 100 - 95, OUT_H * v / 100 + 95) for v in (cap, hook) if v is not None]
    if cam:
        busy.append((cam[1], cam[1] + cam[3]))
    lo, hi = 40, int(OUT_H * 0.88) - h
    want = min(game[1] + game[3], int(OUT_H * 0.78)) - h if mode != "replies" else game[1] + 30
    want = int(max(lo, min(hi, want)))
    top = STRIP["pad_top"] * k if mode == "strip" else 0   # the empty start of the shade may lie over anything
    for step in range(0, 100):
        for at in ((want - 20 * step, want + 20 * step) if mode != "replies" else (want + 20 * step, want - 20 * step)):
            if lo <= at <= hi and all(at + h <= a or at + top >= b for a, b in busy):
                return at
    return want


def spot(size: Optional[float], x: Optional[float]) -> Tuple[int, int, float]:
    """(x, w, k) of «Стрічка» / «Репліки» on the phone: they are drawn OUT_W wide and laid over k times smaller."""
    w = 2 * _jsround(OUT_W * (100 if size is None else size) / 200)
    return 2 * int(max(0, min(OUT_W - w, OUT_W * (x or 0) / 100)) / 2), w, w / OUT_W


def thin(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """«Стрічка» of a busy chat: not more than one new row in STRIP["gap"] seconds, else nobody can read it."""
    out: List[Dict[str, Any]] = []
    for it in items:
        if not out or it["at"] - out[-1]["at"] >= STRIP["gap"] - 1e-6:
            out.append(it)
    return out


def schedule(items: Sequence[Dict[str, Any]], duration: float) -> List[Dict[str, Any]]:
    """«Репліки»: when each comes and goes and on which side it stands: two at most, left and right in turn."""
    out: List[Dict[str, Any]] = []
    for it in sorted(items, key=lambda i: i["at"]):
        at = max(0.0, it["at"], out[-1]["at"] + REPLY_GAP if out else 0.0)
        if at > duration - 0.5:
            break
        out.append({**it, "at": at, "end": min(duration, at + REPLY_SEC), "side": len(out) % 2})
    for k in range(len(out) - 2):
        out[k]["end"] = min(out[k]["end"], out[k + 2]["at"])
    for k, r in enumerate(out):  # the right one stands under both its left neighbours
        r["y"] = max(o["reply"]["h"] for o in out[max(0, k - 1):k + 2:2]) + CARD["between"] if r["side"] else 0
    return out


def pop(r: Dict[str, Any], t: float) -> Tuple[float, float]:
    """(size, opacity) of a reply at time t: jumps out in POP_SEC, melts in OUT_SEC."""
    if t < r["at"] - 1e-6 or t >= r["end"] - 1e-6:
        return 1.0, 0.0
    p = 1 - (1 - min(1.0, (t - r["at"]) / POP_SEC)) ** 3
    return 0.8 + 0.2 * p, min(p, max(0.0, min(1.0, (r["end"] - t) / OUT_SEC)))


def strip_rows(items: Sequence[Dict[str, Any]], t: float) -> List[Tuple[int, Dict[str, Any]]]:
    """[(row of its first line, item)] seen at time t; the newest stands on the bottom row."""
    out, row = [], STRIP["rows"]
    for it in reversed([i for i in items if i["at"] <= t + 1e-6]):
        row -= len(it["strip"]["lines"])
        if row < 0:
            break
        out.append((row, it))
    return out


# ─── Pictures for the render ──────────────────────────────────────────────────

@lru_cache(maxsize=None)
def _font(kind: str, size: int):
    from PIL import ImageFont
    return ImageFont.truetype(str(vertical_render.FONTS_DIR / FONTS[kind]), size)


def _runs(img, x: float, base: float, runs: Sequence[Dict[str, Any]], kind: str, size: int, fill, k: int = 1, pics: bool = True) -> None:
    """Runs of one line with the baseline at `base`; k: the picture is k times larger."""
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(img)
    for r in runs:
        if "s" in r:
            d.text(((x + r["x"]) * k, base * k), r["s"], font=_font(kind, size * k), fill=fill, anchor="ls")
        elif pics and r["e"] in emoji_plate.bundled():
            side = round(size * k)
            pic = Image.open(emoji_plate.bundled()[r["e"]]).convert("RGBA").resize((side, side), Image.LANCZOS)
            img.alpha_composite(pic, (round((x + r["x"]) * k), max(0, round(base * k - side * 0.86))))


SHADE = 26  # room around a card for its shadow


def _card(reply: Dict[str, Any], side: int):
    """One white card with its shadow (SHADE px around)."""
    from PIL import Image, ImageDraw, ImageFilter
    c, k = CARD, 2
    w, h = reply["w"], reply["h"]
    box = [SHADE * k, SHADE * k, (SHADE + w) * k - 1, (SHADE + h) * k - 1]
    mask = Image.new("L", ((w + 2 * SHADE) * k, (h + 2 * SHADE) * k), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle(box, c["r"] * k, fill=255)
    # the corner by which the card «speaks»: bottom left, on the right side bottom right
    cx = box[0] if side == 0 else box[2] - c["r"] * k
    d.rounded_rectangle([cx, box[3] - c["r"] * k, cx + c["r"] * k, box[3]], c["tail"] * k, fill=255)
    img = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    shade = Image.new("L", mask.size, 0)
    shade.paste(mask, (0, 6 * k))
    shade = shade.filter(ImageFilter.GaussianBlur(8 * k)).point(lambda v: round(v * 0.35))
    img.putalpha(shade)
    img.alpha_composite(Image.composite(Image.new("RGBA", mask.size, (255, 255, 255, 255)), Image.new("RGBA", mask.size, (0, 0, 0, 0)), mask))
    if not reply["nick"]:
        for n, runs in enumerate(reply["lines"]):
            _runs(img, SHADE + BARE["pad"], SHADE + BARE["top"] + n * c["row"], runs, "bold", c["text"], "#141414", k)
        return img.resize((w + 2 * SHADE, h + 2 * SHADE), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    ax, ay = SHADE + c["pad"], SHADE + (h - c["ava"]) / 2
    d.ellipse([ax * k, ay * k, (ax + c["ava"]) * k, (ay + c["ava"]) * k], fill="#" + reply["color"])
    d.text(((ax + c["ava"] / 2) * k, (ay + c["ava"] / 2 + 15) * k), reply["letter"], font=_font("nick", 42 * k), fill="white", anchor="ms")
    tx = ax + c["ava"] + c["gap"]
    d.text((tx * k, (SHADE + 58) * k), reply["nick"], font=_font("text", c["nick"] * k), fill="#6B6B6B", anchor="ls")
    for n, runs in enumerate(reply["lines"]):
        _runs(img, tx, SHADE + 118 + n * c["row"], runs, "bold", c["text"], "#141414", k)
    return img.resize((w + 2 * SHADE, h + 2 * SHADE), Image.LANCZOS)


def _draw_replies(plan: Sequence[Dict[str, Any]], t: float, cards: Dict[str, Any]):
    from PIL import Image
    pad = SHADE  # the picture is taller than the area: a card's shadow is not cut
    img = Image.new("RGBA", (OUT_W, area_h("replies") + CARD["row"] + 2 * pad), (0, 0, 0, 0))
    for r in plan:
        size, alpha = pop(r, t)
        if alpha <= 0:
            continue
        key = f"{r['id']}:{r['side']}"
        if key not in cards:
            cards[key] = _card(r["reply"], r["side"])
        pic = cards[key]
        w, h = r["reply"]["w"], r["reply"]["h"]
        x, y = (CARD["x"] if r["side"] == 0 else OUT_W - CARD["x"] - w), r["y"]
        if size < 0.999:
            pic = pic.resize((max(1, round(pic.width * size)), max(1, round(pic.height * size))), Image.BILINEAR)
        if alpha < 0.999:
            pic = pic.copy()
            pic.putalpha(pic.getchannel("A").point(lambda v, a=alpha: round(v * a)))
        # grows out of the corner it speaks with
        px = x - SHADE * size if r["side"] == 0 else x + w - (w + SHADE) * size
        py = pad + y + h - (h + SHADE) * size
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        layer.paste(pic, (round(px), round(py)))
        img = Image.alpha_composite(img, layer)
    return img


def _draw_strip(items: Sequence[Dict[str, Any]], t: float):
    from PIL import Image, ImageDraw, ImageFilter
    s = STRIP
    w, h = OUT_W, area_h("strip")
    rows = strip_rows(items, t)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if not rows:
        return img
    grad = Image.new("L", (1, h))
    for y in range(h):
        grad.putpixel((0, y), round(255 * 0.62 * min(1.0, (y + 0.5) / (h * 0.5), (h - y - 0.5) / s["pad"])))
    img.putalpha(grad.resize((w, h)))
    text = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dark = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for layer, ink in ((dark, "#000000"), (text, None)):
        d = ImageDraw.Draw(layer)
        for row, it in rows:
            base = s["pad_top"] + row * s["row"] + 52
            st = it["strip"]
            if st["nick"]:
                d.text((s["x"], base), st["nick"], font=_font("nick", s["size"]), fill=ink or "#" + st["color"], anchor="ls")
            else:
                d.ellipse([s["x"], base - 24, s["x"] + 2 * BARE["dot"], base - 24 + 2 * BARE["dot"]], fill=ink or "#" + st["color"])
            for n, runs in enumerate(st["lines"]):
                _runs(layer, s["x"], base + n * s["row"], runs, "text", s["size"], ink or "#FFFFFF", pics=ink is None)
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shade.putalpha(dark.getchannel("A").filter(ImageFilter.GaussianBlur(3)).point(lambda v: min(255, round(v * 0.9))))
    moved = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    moved.paste(shade, (0, 2))
    return Image.alpha_composite(Image.alpha_composite(img, moved), text)


def frames(chat: Dict[str, Any], duration: float, work: Path) -> Optional[Dict[str, Any]]:
    """Draws every state of the chat into `work` and the list ffmpeg plays them by.
    chat: {"mode", "y", "x", "w" (see spot), "items": [{"id", "at", "strip"/"reply"}]}. Returns {"list", "x", "y", "w"} or None (nothing to show)."""
    mode, n_frames = chat["mode"], max(1, round(duration * FPS))
    if mode == "strip":
        items = chat["items"]
        if not items:
            return None
        marks = {0} | {max(0, int(-(-i["at"] * FPS // 1))) for i in items}
        draw, y = (lambda t: _draw_strip(items, t)), chat["y"]
    else:
        plan = schedule(chat["items"], duration)
        if not plan:
            return None
        marks = {0}
        for r in plan:
            a, b = round(r["at"] * FPS), round(r["end"] * FPS)
            r["at"], r["end"] = a / FPS, b / FPS
            marks |= set(range(a, a + round(POP_SEC * FPS) + 2)) | set(range(b - round(OUT_SEC * FPS), b + 1))
        cards: Dict[str, Any] = {}
        draw, y = (lambda t: _draw_replies(plan, t, cards)), chat["y"] - round(SHADE * chat.get("w", OUT_W) / OUT_W)
    order = sorted(m for m in marks if m < n_frames)
    lines = ["ffconcat version 1.0"]
    for k, m in enumerate(order):
        name = f"chat_{k:04d}.png"
        draw(m / FPS).save(work / name, compress_level=1)
        until = order[k + 1] if k + 1 < len(order) else n_frames + FPS
        lines += [f"file {name}", f"option framerate {FPS}", f"duration {(until - m) / FPS:.6f}"]
    lines += [f"file {name}", f"option framerate {FPS}"]  # the last picture counts only when another follows
    path = work / "chat.ffconcat"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    w = chat.get("w", OUT_W)
    return {"list": path.name, "x": chat.get("x", 0), "y": y, "w": w if w != OUT_W else None}
