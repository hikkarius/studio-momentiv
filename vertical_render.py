"""
vertical_render.py — vertical 9:16 clips with burned-in subtitles (stage 4).

Three parts, each usable on its own:
  1. Captions: clip words (from the Whisper word cache, with the user's edits) → an .ass file
     in one of CAPTION_STYLES, word-by-word highlight like Opus Clip / Submagic.
  2. Reframing: find faces (OpenCV YuNet, offline) a few times per second and plan the 9:16 crop:
     follow one speaker ("track"), stack two speakers ("split") or fit the whole frame on a
     blurred background ("blur"). "auto" picks one of these by itself.
  3. Rendering: one ffmpeg run (NVENC when available) → 1080×1920, 30 fps, H.264 + AAC.

The plain 16:9 clip download is untouched; this is an extra export.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import threading
import uuid
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import emoji_plate
import music as music_mod
from utils import clean_metadata_args
from hwdec import run_decoding, frames_to_cpu, scale as hw_scale

log = logging.getLogger("shorts_core")

ROOT = Path(__file__).resolve().parent
FONTS_DIR = ROOT / "frontend" / "fonts"
YUNET_MODEL = ROOT / "assets" / "models" / "face_detection_yunet_2023mar.onnx"
RENDER_TMP = ROOT / ".render_tmp"

OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
# Every enlarged crop says flags=lanczos+accurate_rnd: without accurate_rnd ffmpeg 8 with several threads now and then
# spoils the colour of a few rows at the left edge when the crop's width is not a multiple of 32 (tests/test_vertical_render.py).
RENDER_VERSION = 15  # bump to invalidate every cached vertical file after a renderer change

# One render at a time: the GPU encoder and the face detector share the laptop.
RENDER_LOCK = threading.Lock()

FRAME_MODES = ("auto", "track", "blur", "split", "center", "stream")  # stream: webcam + game (streamer.py)


# ─── 1. Caption styles ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CaptionStyle:
    id: str
    name: str
    font: str
    size: int
    upper: bool
    max_words: int
    max_chars: int
    mode: str              # "box" (active word on a plate) | "color" (active word recolored) | "fill" (karaoke) | "one" | "none"
                           # | "lines" (two lines, the first in the accent colour; key words of the second one too)
                           # | "reveal" (the whole phrase on a plate, dim; each word lights up as it is spoken)
    primary: str = "FFFFFF"   # RGB hex
    active: str = "FFE14D"
    key: str = "FFCF33"
    outline: float = 6.0
    shadow: float = 3.0
    bold: bool = False
    back_box: Optional[str] = None  # RGBA hex of the plate behind the whole line ("none"-mode box style)
    default_pos: int = 80  # low enough to stay off the faces: at 66 % it covered the eyes of the lower person of a split screen
    balance: bool = True    # "lines": two lines of equal width; False = fill the width, as many lines as needed
    active2: Optional[str] = None  # "color": the spoken word alternates between active and active2 from phrase to phrase
    split2: bool = False    # break a phrase into two lines of equal width (also for non-"lines" modes)
    glow: bool = False      # soft glow in the accent colour behind the letters («Неон»)


CAPTION_STYLES: Dict[str, CaptionStyle] = {
    s.id: s
    for s in (
        CaptionStyle("hl", "Хайлайт", "Montserrat Black", 100, True, 3, 16, "box", active="FFE14D", outline=7, shadow=4),
        CaptionStyle("kar", "Караоке", "Rubik Black", 90, False, 6, 22, "fill", active="7CFF4F", outline=6, shadow=3),
        CaptionStyle("one", "Одне слово", "Unbounded Black", 116, True, 1, 14, "one", key="FFCF33", outline=8, shadow=5),
        CaptionStyle("box", "Блок", "Rubik", 72, False, 6, 30, "none", outline=16, shadow=0, bold=True, back_box="000000B8"),
        CaptionStyle("gold", "Чорне золото", "Russo One", 96, True, 3, 16, "color", primary="FFF8EC", active="E6C068", outline=5, shadow=4),
        CaptionStyle("min", "Мінімал", "Oswald SemiBold", 70, False, 7, 34, "none", outline=2.5, shadow=2),
        CaptionStyle("pop", "Двоколір", "Montserrat Black", 100, True, 4, 22, "color", active="FF2D6F", active2="2DE6D6", outline=7, shadow=3, split2=True),
        CaptionStyle("neon", "Неон", "Montserrat Black", 125, True, 4, 22, "lines", active="3FA0FF", outline=0, shadow=0, glow=True),
        CaptionStyle("pod", "Подкаст", "Montserrat Black", 100, True, 7, 40, "lines", active="D4FF00", outline=7, shadow=5, balance=False),
        # «Classic» of Meta Edits: Arial is a Windows font, libass takes it from the system (nothing to bundle)
        CaptionStyle("classic", "Classic", "Arial", 80, False, 4, 22, "reveal", outline=4, shadow=0, bold=True, back_box="000000FF"),
        # white capitals, the word being said in yellow; taken from the user's sample video
        CaptionStyle("yellow", "Жовте слово", "Rubik Black", 122, True, 3, 20, "color", active="FFFB00", outline=5, shadow=2),
        # small yellow words (Montserrat Black, no caps), the word being said in F4FC00
        CaptionStyle("ylow", "Жовті малі", "Montserrat Black", 74, False, 3, 18, "color", active="F4FC00", outline=3, shadow=2),
    )
}
DEFAULT_STYLE = "hl"
REVEAL_DIM, REVEAL_MS = 0xB5, 200  # «Classic»: transparency of a word not said yet, and how long it takes to light up

# «Aa» look presets, put over any caption style or the title: id -> (plate colour or None, letter colour).
# A plate preset draws a plate behind the lines; one without a plate is just coloured letters with an edge.
PRESETS: Dict[str, Tuple[Optional[str], str]] = {
    "yel": ("FFD400", "111111"), "pur": ("7A00FF", "FFFFFF"), "wpu": ("FFFFFF", "7A00FF"), "wbk": ("FFFFFF", "111111"),
    "blk": ("000000", "FFFFFF"), "ow": (None, "FFFFFF"), "oy": (None, "FFE14D"),
}


def _ass_color(rgb: str, alpha: int = 0) -> str:
    """'FFE14D' → '&H004DE1FF' (ASS is AABBGGRR, alpha 0 = opaque)."""
    rgb = rgb.strip("#")[:6].upper()
    return f"&H{alpha:02X}{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}"


def contrast_fg(rgb: str) -> str:
    """Letter colour that reads on a plate of this colour (dark on light plates, white on dark ones)."""
    rgb = rgb.strip("#")[:6]
    r, g, b = (int(rgb[i:i + 2], 16) for i in (0, 2, 4))
    return "111111" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "FFFFFF"


def _deep(rgb: str, k: float = 0.55) -> str:
    """A vivid, darker halo colour for the same hue family (blue channel kept full): the glow of a neon letter must
    differ from the letter itself."""
    rgb = rgb.strip("#")[:6]
    r, g, b = (int(rgb[i:i + 2], 16) for i in (0, 2, 4))
    return f"{int(r * k * 0.8):02X}{int(g * k * 0.9):02X}{min(255, int(b * (k + 0.5))):02X}"


def _ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    cs = int(round(sec * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_text(t: str) -> str:
    return t.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


_NUM_RE = re.compile(r"\d")
_WORD_RE = re.compile(r"[\w'’ʼ-]+", re.UNICODE)


def _norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


def clip_words(
    all_words: Sequence[Dict[str, Any]],
    start: float,
    end: float,
    edits: Optional[Dict[str, Any]] = None,
    title: str = "",
) -> List[Dict[str, Any]]:
    """
    Words inside [start, end], times relative to the clip start, with the user's edits applied.
    edits: {"<absolute start, 2 decimals>": {"w": "new text" ("" deletes), "k": true/false, "s": true = starred out}}.
    Each result: {"start", "end", "word", "key", "id"} where id is the edits key.
    """
    edits = edits or {}
    title_words = {_norm(w) for w in _WORD_RE.findall(title or "") if len(_norm(w)) >= 5}
    out: List[Dict[str, Any]] = []
    for w in all_words:
        try:
            ws, we = float(w.get("start", 0.0)), float(w.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if we <= start or ws >= end:
            continue
        mid = (ws + we) / 2
        if mid < start or mid > end:
            continue
        wid = f"{ws:.2f}"
        text = str(w.get("word", "")).strip()
        e = edits.get(wid) or {}
        if isinstance(e, dict) and "w" in e:
            text = str(e["w"]).strip()
        if not text:
            continue
        auto_key = bool(_NUM_RE.search(text)) or (_norm(text) in title_words) or len(_norm(text)) >= 10
        key = bool(e.get("k")) if isinstance(e, dict) and "k" in e else auto_key
        out.append({
            **({"star": True} if isinstance(e, dict) and e.get("s") and text else {}),
            "id": wid,
            "start": round(max(0.0, ws - start), 3),
            "end": round(min(end, we) - start, 3),
            "word": text,
            "key": key,
        })
    return out


def speech_spans(words: Sequence[Dict[str, Any]], gap: float = 0.35) -> List[Tuple[float, float]]:
    """When someone speaks: clip words merged into spans (a breath shorter than gap doesn't split them)."""
    spans: List[List[float]] = []
    for w in sorted(words, key=lambda w: float(w["start"])):
        a, b = float(w["start"]), float(w["end"])
        if spans and a - spans[-1][1] <= gap:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in spans]


def chunk_words(words: Sequence[Dict[str, Any]], max_words: int, max_chars: int, max_gap: float = 0.7) -> List[List[Dict[str, Any]]]:
    """Groups words into on-screen lines: by count, by length, at sentence ends and at pauses."""
    chunks: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            chars = sum(len(x["word"]) + 1 for x in cur) + len(w["word"])
            if len(cur) >= max_words or chars > max_chars or gap > max_gap:
                chunks.append(cur)
                cur = []
        cur.append(w)
        if max_words > 1 and re.search(r"[.!?…]$", w["word"]) and len(cur) >= 2:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


# Fonts the user can pick for subtitles and titles: id -> (family name inside the file, file, script, label).
# "cyr" fonts have Ukrainian letters; "lat" fonts are Latin only (they still cover Spanish / French accents).
FONT_CHOICES: Dict[str, Tuple[str, str, str, str]] = {
    "montserrat": ("Montserrat Black", "Montserrat-Black.ttf", "cyr", "Montserrat"),
    "rubik": ("Rubik Black", "Rubik-Black.ttf", "cyr", "Rubik"),
    "unbounded": ("Unbounded Black", "Unbounded-Black.ttf", "cyr", "Unbounded"),
    "oswald": ("Oswald SemiBold", "Oswald-SemiBold.ttf", "cyr", "Oswald"),
    "russo": ("Russo One", "RussoOne-Regular.ttf", "cyr", "Russo One"),
    "playfair": ("Playfair Display ExtraBold", "PlayfairDisplay-ExtraBold.ttf", "cyr", "Playfair Display"),
    "pacifico": ("Pacifico", "Pacifico-Regular.ttf", "cyr", "Pacifico"),
    "lobster": ("Lobster", "Lobster-Regular.ttf", "cyr", "Lobster"),
    "comfortaa": ("Comfortaa Bold", "Comfortaa-Bold.ttf", "cyr", "Comfortaa"),
    "caveat": ("Caveat Bold", "Caveat-Bold.ttf", "cyr", "Caveat"),
    "nunito": ("Nunito Black", "Nunito-Black.ttf", "cyr", "Nunito"),
    "fira": ("Fira Sans Extra Condensed Black", "FiraSansExtraCondensed-Black.ttf", "cyr", "Fira Condensed"),
    "bebas": ("Bebas Neue", "BebasNeue-Regular.ttf", "lat", "Bebas Neue"),
    "anton": ("Anton", "Anton-Regular.ttf", "lat", "Anton"),
    "bangers": ("Bangers", "Bangers-Regular.ttf", "lat", "Bangers"),
    "marker": ("Permanent Marker", "PermanentMarker-Regular.ttf", "lat", "Permanent Marker"),
    "archivo": ("Archivo Black", "ArchivoBlack-Regular.ttf", "lat", "Archivo Black"),
}

# Font files behind the family names used in the .ass (libass picks the same files via fontsdir).
FONT_FILES: Dict[Tuple[str, bool], str] = {
    ("Rubik", True): "Rubik-Bold.ttf",
    ("Arial", True): os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arialbd.ttf"),  # absolute: not in FONTS_DIR
    **{(fam, False): fn for fam, fn, _, _ in FONT_CHOICES.values()},
}


# Lighter cuts for «Ж» switched off: font id -> (family name inside the file, file). Single-weight fonts have none.
LIGHT_CUTS: Dict[str, Tuple[str, str]] = {
    "montserrat": ("Montserrat Medium", "Montserrat-Medium.ttf"),
    "rubik": ("Rubik Medium", "Rubik-Medium.ttf"),
    "unbounded": ("Unbounded Medium", "Unbounded-Medium.ttf"),
    "oswald": ("Oswald Regular", "Oswald-Regular.ttf"),
    "playfair": ("Playfair Display Medium", "PlayfairDisplay-Medium.ttf"),
    "comfortaa": ("Comfortaa Regular", "Comfortaa-Regular.ttf"),
    "caveat": ("Caveat Regular", "Caveat-Regular.ttf"),
    "nunito": ("Nunito Medium", "Nunito-Medium.ttf"),
}
FONT_FILES.update({(fam, False): fn for fam, fn in LIGHT_CUTS.values()})


def light_font(family: str) -> Optional[Tuple[str, str]]:
    """The lighter cut of a heavy font family used by a caption style (None when it has only one weight)."""
    for fid, (fam, _fn, _s, _l) in FONT_CHOICES.items():
        if fam == family and fid in LIGHT_CUTS:
            return LIGHT_CUTS[fid]
    return LIGHT_CUTS["rubik"] if family == "Rubik" else None  # «Блок» uses Rubik Bold


class _FontMetrics:
    """Advance widths from a TrueType file (cmap 4/12 + hmtx), scaled the way libass scales fonts:
    the .ass font size equals the OS/2 winAscent+winDescent height. Measured against libass to ±1 px."""

    def __init__(self, path: Path):
        d = path.read_bytes()
        tables = {}
        for i in range(struct.unpack(">H", d[4:6])[0]):
            tag, _, off, ln = struct.unpack(">4sIII", d[12 + 16 * i:28 + 16 * i])
            tables[tag.decode("latin-1")] = off
        o = tables["hhea"]
        n_hm = struct.unpack(">H", d[o + 34:o + 36])[0]
        h_asc, h_desc = struct.unpack(">hh", d[o + 4:o + 8])
        o = tables["OS/2"]
        asc, desc = struct.unpack(">HH", d[o + 74:o + 78])
        self.height = float(asc + desc)
        self.sink = ((asc - desc) - (h_asc + h_desc)) / 2  # how much lower libass puts the letters in their line than a browser does
        self.upm = float(struct.unpack(">H", d[tables["head"] + 18:tables["head"] + 20])[0] or 1000)
        o = tables["hmtx"]
        self.adv = [struct.unpack(">H", d[o + 4 * i:o + 4 * i + 2])[0] for i in range(n_hm)]
        self.cmap: Dict[int, int] = {}
        o = tables["cmap"]
        subs = [struct.unpack(">HHI", d[o + 4 + 8 * i:o + 12 + 8 * i]) for i in range(struct.unpack(">H", d[o + 2:o + 4])[0])]
        subs.sort(key=lambda x: 0 if struct.unpack(">H", d[o + x[2]:o + x[2] + 2])[0] == 12 else 1)
        for pid, _eid, so in subs:
            so += o
            fmt = struct.unpack(">H", d[so:so + 2])[0]
            if fmt == 12:
                for g in range(struct.unpack(">I", d[so + 12:so + 16])[0]):
                    a, b, gid = struct.unpack(">III", d[so + 16 + 12 * g:so + 28 + 12 * g])
                    for c in range(a, min(b, 0x2FFFF) + 1):
                        self.cmap.setdefault(c, gid + c - a)
                break
            if fmt == 4 and pid in (0, 3):
                seg = struct.unpack(">H", d[so + 6:so + 8])[0] // 2
                e = so + 14
                ends = struct.unpack(f">{seg}H", d[e:e + 2 * seg])
                st_ = e + 2 * seg + 2
                starts = struct.unpack(f">{seg}H", d[st_:st_ + 2 * seg])
                dl = st_ + 2 * seg
                deltas = struct.unpack(f">{seg}h", d[dl:dl + 2 * seg])
                ro = dl + 2 * seg
                offs = struct.unpack(f">{seg}H", d[ro:ro + 2 * seg])
                for i in range(seg):
                    for c in range(starts[i], ends[i] + 1):
                        if c == 0xFFFF:
                            continue
                        if offs[i] == 0:
                            g = (c + deltas[i]) & 0xFFFF
                        else:
                            a = ro + 2 * i + offs[i] + 2 * (c - starts[i])
                            g = struct.unpack(">H", d[a:a + 2])[0]
                            g = (g + deltas[i]) & 0xFFFF if g else 0
                        self.cmap.setdefault(c, g)
                break

    def width(self, text: str, size: float) -> float:
        last = len(self.adv) - 1
        return sum(self.adv[min(self.cmap.get(ord(ch), 0), last)] for ch in text) * size / self.height


@lru_cache(maxsize=None)
def _metrics(font: str, bold: bool) -> Optional[_FontMetrics]:
    name = FONT_FILES.get((font, bold))
    if not name:
        return None  # a font without a file here: estimated widths
    try:
        path = FONTS_DIR / name  # an absolute name (system Arial) wins over FONTS_DIR on Windows
        if os.path.isabs(name):
            path = Path(name)
        return _FontMetrics(path) if path.is_file() else None  # a missing system font: estimated widths
    except Exception as e:  # pragma: no cover - a broken font file must not break rendering
        log.warning("font metrics for %s failed: %s", name, e)
        return None


def line_ratio(font: str, bold: bool = False) -> float:
    """libass line height of the font in ems (winAscent+winDescent over unitsPerEm): an .ass size of S draws letters of S / ratio px.
    The phone preview sets the letters' own size, so the title and the changed fonts use this to keep the same letter size."""
    m = _metrics(font, bold)
    return m.height / m.upm if m else MONTSERRAT_RATIO


def letter_sink(font: str) -> float:
    """How far (in ems) a title of this font would stand lower in the clip than in the phone preview: libass centres a line by the font's
    win metrics, the browser by its hhea ones. Fonts where both nearly agree (Montserrat and most others) give 0 and keep their files."""
    m = _metrics(font, False)
    s = m.sink / m.upm if m else 0.0
    return s if abs(s) > 0.05 else 0.0


MONTSERRAT_RATIO = 1.562  # the font the caption sizes (and the phone preview) were tuned on


def text_width(font: str, bold: bool, text: str, size: float) -> float:
    m = _metrics(font, bold)
    return m.width(text, size) if m else len(text) * size * 0.6


def tok_width(font: str, tok: str, size: float, eside: float = 0.0) -> float:
    """Width of a title word; a private emoji mark (emoji_plate) counts as a picture of eside px."""
    sp = text_width(font, False, " ", size)
    w, buf = 0.0, ""

    def flush():
        nonlocal w, buf
        core = buf.strip(" ")
        w += (text_width(font, False, core, size) if core else 0.0) + sp * (len(buf) - len(core))
        buf = ""
    for ch in tok:
        if emoji_plate.is_mark(ch):
            flush()
            w += eside
        else:
            buf += ch
    flush()
    return w


def emoji_gaps(row: str, words: Sequence[str], font: str, size: float, side: float, x: float, y: float,
               keys: Sequence[str]) -> Tuple[str, List[Dict[str, Any]]]:
    """One centred row of a title or a plate with emoji marks → (the row with an invisible gap for each emoji, the pictures to draw).
    x = the row's left edge, y = the pictures' top, side = their size, keys = emoji_plate.extract()'s."""
    pics: List[Dict[str, Any]] = []
    space = text_width(font, False, " ", size)
    for k, word in enumerate(words):
        x += space if k else 0.0
        buf = ""
        for ch in word + "\0":
            if ch == "\0" or emoji_plate.is_mark(ch):
                x += tok_width(font, buf, size) if buf else 0.0
                buf = ""
                if ch != "\0":
                    pics.append({"k": keys[ord(ch) - emoji_plate.MARK0], "x": round(x, 1), "s": round(side, 1), "y": round(y, 1)})
                    x += side
            else:
                buf += ch
    kx = text_width(font, False, "M", size) or 1.0
    gap = "{\\alpha&HFF&\\fscx" + str(max(1, int(round(side / kx * 100)))) + "}M{\\alpha&H00&\\fscx100}"
    return re.sub("[\ue100-\ue1ff]", lambda _m: gap, row), pics


def wrap_lines(widths: Sequence[float], space: float, max_w: float) -> List[List[int]]:
    """Greedy line breaking of word widths → lists of word indexes (one list per line)."""
    lines: List[List[int]] = []
    cur: List[int] = []
    cur_w = 0.0
    for i, w in enumerate(widths):
        if cur and cur_w + space + w > max_w:
            lines.append(cur)
            cur, cur_w = [], 0.0
        cur_w = w if not cur else cur_w + space + w
        cur.append(i)
    if cur:
        lines.append(cur)
    return lines


def balanced_lines(widths: Sequence[float], space: float, max_w: float) -> List[List[int]]:
    """Two lines of about equal width (a one-word chunk stays one line); falls back to greedy wrapping
    when no split fits into max_w."""
    n = len(widths)
    best: Optional[List[List[int]]] = None
    best_w = 0.0
    for k in range(1, n):
        a = sum(widths[:k]) + space * (k - 1)
        b = sum(widths[k:]) + space * (n - k - 1)
        if max(a, b) <= max_w and (best is None or max(a, b) < best_w):
            best, best_w = [list(range(k)), list(range(k, n))], max(a, b)
    return best or wrap_lines(widths, space, max_w)


def rounded_rect(x1: float, y1: float, x2: float, y2: float, r: float) -> str:
    """ASS vector drawing (\\p1) of a rectangle with rounded corners (r=0 → square)."""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    f = lambda v: str(int(round(v)))  # noqa: E731
    if r < 1:
        return f"m {f(x1)} {f(y1)} l {f(x2)} {f(y1)} {f(x2)} {f(y2)} {f(x1)} {f(y2)}"
    k = r * 0.4477  # control point offset for a circular arc (1 - 0.5523)
    return (
        f"m {f(x1 + r)} {f(y1)} l {f(x2 - r)} {f(y1)} b {f(x2 - k)} {f(y1)} {f(x2)} {f(y1 + k)} {f(x2)} {f(y1 + r)} "
        f"l {f(x2)} {f(y2 - r)} b {f(x2)} {f(y2 - k)} {f(x2 - k)} {f(y2)} {f(x2 - r)} {f(y2)} "
        f"l {f(x1 + r)} {f(y2)} b {f(x1 + k)} {f(y2)} {f(x1)} {f(y2 - k)} {f(x1)} {f(y2 - r)} "
        f"l {f(x1)} {f(y1 + r)} b {f(x1)} {f(y1 + k)} {f(x1 + k)} {f(y1)} {f(x1 + r)} {f(y1)}"
    )


def _style_line(name: str, st: CaptionStyle, *, border_style: int = 1, primary: Optional[str] = None,
                outline_col: str = "000000", outline_alpha: int = 0, back: str = "000000", back_alpha: int = 0x80,
                outline: Optional[float] = None, shadow: Optional[float] = None, primary_alpha: int = 0,
                align: int = 5, italic: bool = False, underline: bool = False) -> str:
    return (
        f"Style: {name},{st.font},{st.size},{_ass_color(primary or st.primary, primary_alpha)},{_ass_color(st.primary)},"
        f"{_ass_color(outline_col, outline_alpha)},{_ass_color(back, back_alpha)},{-1 if st.bold else 0},{-1 if italic else 0},{-1 if underline else 0},0,100,100,0,0,"
        f"{border_style},{st.outline if outline is None else outline},{st.shadow if shadow is None else shadow},{align},90,90,0,1"
    )


LIGHT_TEXT = ("FFFFFF", "FFF8EC")
MAX_LINE_W = OUT_W - 2 * 90  # same side margins as the style lines
HOOK_EM_PLATE, HOOK_EM_OUTLINE = 38.448, 46.116  # the title's letters in the preview: 3.56 / 4.27 % of the frame width (editor.css .vx-hook)
PLATE_CSS_LINE = 1.1  # the same of «Плашка» (.vx-plate)
HOOK_CSS_LINE = 1.56  # the preview's title line-height in letter sizes (editor.css .vx-hook)
HOOK_LINE_W = MAX_LINE_W * 1.05  # the phone preview draws the title ~3% narrower than this measure; a line that fits there must not wrap here
# «Безпечна зона»: where a social app draws its interface over the video (fractions of the 1080x1920 frame, measured on
# real iPhone screenshots). Text that sits lower than `col` is kept narrower than the right-hand column of buttons.
SAFE_ZONES: Dict[str, Dict[str, float]] = {
    "tiktok": {"right": 0.163, "left": 0.03, "col": 0.50, "bottom": 0.12},
    "reels": {"right": 0.13, "left": 0.04, "col": 0.49, "bottom": 0.15},
    "shorts": {"right": 0.165, "left": 0.045, "col": 0.47, "bottom": 0.145},
    "fb": {"right": 0.13, "left": 0.03, "col": 0.54, "bottom": 0.115},
}


SAFE_POS_MAX = 90.0  # with a safe zone picked, subtitles may sit lower (down to the app's bottom panel); 85 without one


def safe_line_width(safe: Optional[str], y_px: float, default: float, factor: float = 1.0) -> float:
    """Line width for text whose middle is at y_px: narrower than the app's button column when the text is that low."""
    z = SAFE_ZONES.get(safe or "")
    if not z or y_px < OUT_H * (z["col"] - 0.04):
        return default
    m = max(z["right"], z["left"]) * OUT_W + 12  # symmetric around the centre, so the text does not move
    return min(default, (OUT_W - 2 * m) * factor)


def build_ass(
    words: Sequence[Dict[str, Any]],
    duration: float,
    style_id: str = DEFAULT_STYLE,
    pos_pct: Optional[float] = None,
    hook: Optional[str] = None,
    hook_sec: Optional[float] = 3.0,
    size: float = 1.0,
    accent: Optional[str] = None,
    text_color: Optional[str] = None,
    hook_style: str = "white",
    hook_size: float = 1.0,
    round_plates: bool = False,
    stroke: Optional[str] = None,
    hook_round: bool = False,
    hook_lh: Optional[float] = None,
    hook_color: Optional[str] = None,
    hook_fg: Optional[str] = None,
    plate_bg: Optional[str] = None,
    hook_plate: Optional[str] = None,
    hook_stroke: Optional[str] = None,
    hook_pos: Optional[float] = None,
    part_label: Optional[str] = None,
    font: Optional[str] = None,
    hook_font: Optional[str] = None,
    plate: Optional[Dict[str, Any]] = None,
    caps: Optional[str] = None,
    italic: bool = False,
    underline: bool = False,
    light: bool = False,
    hook_caps: Optional[str] = None,
    hook_light: bool = False,
    hook_italic: bool = False,
    hook_underline: bool = False,
    preset: Optional[str] = None,
    hook_preset: Optional[str] = None,
    safe: Optional[str] = None,
    info: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Builds the .ass subtitle document (1080×1920) for one clip.
    info (optional dict) gets the title's line breaks: info["hook_lines"] = how many words each line holds (all paragraphs, in order),
    so the phone preview can break the title exactly where the clip does.
    plate («Унікалізація» → «Плашка»): {"text", "bg", "fg", "scale", "round" 0..1, "x", "y" (percent of the frame,
    centre of the plate), "start", "end"}: a coloured plate with a phrase, on the clip timeline.
    part_label («Частина 1/2» of a long story): a small dark plate in the top right corner for the whole clip.
    font / hook_font: ids from FONT_CHOICES for the subtitles / the title (None keeps the style's own).
    size / hook_size scale the fonts; accent recolours the highlighted & key words; text_color the rest;
    caps: "up" | "low" | "cap" (Tt) overrides the style's own letter case; italic / underline are for the subtitles only.
    hook_sec=None keeps the title on screen for the whole clip.
    Plates are drawn as vector shapes (square or rounded) from measured word widths, so they can have
    round corners and an edge. stroke / hook_stroke ("000000" / "FFFFFF"): colour of the letters' outline
    and of a plate's edge; None keeps the style's own look (black letter outline, no plate edge).
    """
    st = CAPTION_STYLES.get(style_id) or CAPTION_STYLES[DEFAULT_STYLE]
    size = max(0.1, min(1.6, float(size or 1.0)))
    st = replace(st, size=int(round(st.size * size)), outline=round(st.outline * size, 1), shadow=round(st.shadow * size, 1),
                 active=accent or st.active, key=accent or st.key, primary=text_color or st.primary)
    if font in FONT_CHOICES:
        was = line_ratio(st.font, st.bold)
        st = replace(st, font=FONT_CHOICES[font][0], bold=False)  # the chosen file already has its weight
        st = replace(st, size=int(round(st.size * line_ratio(st.font) / was)))  # same letter size as the preview, whatever the font's line height
    pr = PRESETS.get(preset or "")
    if plate_bg:  # a plate colour of one's own: a plate even without a preset
        pr = (plate_bg, pr[1] if pr else contrast_fg(plate_bg))
    if pr:
        st = replace(st, primary=text_color or pr[1], back_box=(pr[0] + "FF") if pr[0] else None)  # a picked text colour beats the preset's
        if pr[0] and CAPTION_STYLES[style_id if style_id in CAPTION_STYLES else DEFAULT_STYLE].back_box is None:
            st = replace(st, outline=round(st.size * 0.16, 1), shadow=0)  # the plate's padding (letters get no edge on a plate)
    if light and light_font(st.font):  # «Ж» switched off: the lighter cut of the same family
        st = replace(st, font=light_font(st.font)[0], bold=False, outline=round(st.outline * 0.6, 1))  # thinner letters, thinner edge
    y = int(OUT_H * (max(20.0, min(SAFE_POS_MAX if safe in SAFE_ZONES else 85.0, float(pos_pct if pos_pct is not None else st.default_pos)))) / 100)
    x = OUT_W // 2

    events: List[str] = []

    def ev(layer: int, a: float, b: float, style: str, text: str) -> None:
        if b - a < 0.02:
            return
        events.append(f"Dialogue: {layer},{_ass_time(a)},{_ass_time(b)},{style},,0,0,0,,{text}")

    def plates(layer: int, a: float, b: float, rects: Sequence[Tuple[float, float, float, float]], fill: str,
               fill_alpha: int, radius: float, edge: Optional[str], edge_w: float) -> None:
        """Fill (+ optional edge) for a group of rectangles, drawn as one merged shape with one outline."""
        if not rects:
            return
        # ONE drawing event per layer: libass fills all its sub-shapes together, so where plates of
        # neighbouring lines overlap they are one shape (no doubled opacity or dark seam while fading).
        path = " ".join(rounded_rect(r[0], r[1], r[2], r[3], radius) for r in rects)
        if edge:
            ev(layer, a, b, "Shape", "{\\an7\\pos(0,0)\\p1\\1c" + _ass_color(edge) + f"\\1a&H00&\\bord{edge_w:g}\\3c"
               + _ass_color(edge) + "}" + path + "{\\p0}")
        ev(layer + 1, a, b, "Shape", "{\\an7\\pos(0,0)\\p1\\1c" + _ass_color(fill) + f"\\1a&H{fill_alpha:02X}&\\bord0" + "}"
           + path + "{\\p0}")

    sentence_starts: set = set()
    prev_word: Optional[Dict[str, Any]] = None
    for w_ in words:
        if prev_word is None or re.search(r"[.!?…]$", str(prev_word["word"]).strip()):
            sentence_starts.add(id(w_))
        prev_word = w_

    def disp(w: Dict[str, Any]) -> str:
        t = _ass_text(w["word"])
        if caps == "up":
            return t.upper()
        if caps == "low":
            return t.lower()
        if caps == "cap":  # as in a sentence: only the first word of a sentence starts with a capital
            return t[:1].upper() + t[1:].lower() if id(w) in sentence_starts else t.lower()
        return t.upper() if st.upper else t

    # A white edge on white letters would melt them into a blob, so light letters keep the black one.
    letter_col = stroke if stroke and not (stroke == "FFFFFF" and st.primary in LIGHT_TEXT) else "000000"
    plated_line = bool(st.back_box)
    styles = [_style_line("Txt", st, outline_col=letter_col, outline=0 if plated_line else None,
                          shadow=0 if plated_line else None, italic=italic, underline=underline),
              "Style: Shape,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1"]
    lh = float(st.size)  # libass line height = font size for these fonts (measured)
    pad = max(8.0, st.size * 0.13)
    radius_k = 0.32 if round_plates else 0.0
    edge_w = max(3.0, round(st.size * 0.06, 1))
    pos = f"\\an5\\pos({x},{y})"
    line_w = safe_line_width(safe, y, MAX_LINE_W)

    chunks = chunk_words(words, st.max_words, st.max_chars)
    for ci, ch in enumerate(chunks):
        c_start = ch[0]["start"]
        nxt = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else duration
        c_end = min(nxt, ch[-1]["end"] + 0.35, duration)
        texts = [disp(w) for w in ch]
        widths = [text_width(st.font, st.bold, t, st.size) for t in texts]
        space = text_width(st.font, st.bold, " ", st.size)
        lines = balanced_lines(widths, space, line_w) if (st.mode == "lines" and st.balance) or st.split2 else wrap_lines(widths, space, line_w)
        line_of = {i: li for li, ln in enumerate(lines) for i in ln}
        top = y - len(lines) * lh / 2
        boxes: List[Tuple[float, float, float, float]] = []  # per word: x1, y1, x2, y2 (no padding)
        line_boxes: List[Tuple[float, float, float, float]] = []
        for li, ln in enumerate(lines):
            lw = sum(widths[i] for i in ln) + space * (len(ln) - 1)
            cx = x - lw / 2
            y1 = top + li * lh
            line_boxes.append((x - lw / 2, y1, x + lw / 2, y1 + lh))
            for i in ln:
                boxes.append((cx, y1, cx + widths[i], y1 + lh))
                cx += widths[i] + space

        def joined(parts: List[str]) -> str:
            out = ""
            for i, p_ in enumerate(parts):
                if i:
                    out += "\\N" if line_of[i] != line_of[i - 1] else " "
                out += p_
            return out

        if st.mode == "lines":
            if plated_line:  # a picked plate goes under these styles too (it was on the phone but not in the clip)
                bp = st.outline
                plates(0, c_start, c_end, [(b[0] - bp, b[1] - bp * 0.55, b[2] + bp, b[3] + bp * 0.55) for b in line_boxes],
                       st.back_box[:6], 0, (lh + bp * 1.1) * radius_k, stroke, edge_w)
            # the whole chunk at once: first line in the accent colour, the rest in the text colour; a key word
            # (the user's «підсвітити») of a later line takes the accent too
            parts = []
            for wi, t in enumerate(texts):
                hot = line_of[wi] == 0 or ch[wi]["key"]
                parts.append("{\\c" + _ass_color(st.active if hot else st.primary) + "}" + t)
            if st.glow and not plated_line:  # two soft halos (wide, tight) under the letters
                for bord, blur, col, alpha in ((0.36, 0.34, _deep(st.active, 0.5), 0x70), (0.14, 0.12, _deep(st.active, 0.6), 0x40)):
                    ev(1, c_start, c_end, "Txt", "{" + pos + f"\\1a&HFF&\\bord{bord * st.size:.1f}\\blur{blur * st.size:.1f}\\shad0"
                       + f"\\3c{_ass_color(col)}\\3a&H{alpha:02X}&" + "}" + joined(texts))
            ev(2, c_start, c_end, "Txt", "{" + pos + "}" + joined(parts))
            continue
        if st.mode == "reveal":
            if plated_line:
                em = lh / line_ratio(st.font, st.bold)
                px, py = 0.44 * em, max(0.12 * em, (1.96 * em - lh) / 2)  # measured on an Edits export
                plates(0, c_start, c_end, [(b[0] - px, b[1] - py, b[2] + px, b[3] + py) for b in line_boxes],
                       st.back_box[:6], 0, max(0.1 * em, (lh + 2 * py) * radius_k), stroke, edge_w)
            parts = []
            for w, t in zip(ch, texts):
                t0 = max(0, int(round((w["start"] - c_start) * 1000)))
                parts.append("{\\alpha" + f"&H{REVEAL_DIM:02X}&" + "\\t(" + f"{t0},{t0 + REVEAL_MS}," + "\\alpha&H00&)}" + t)
            ev(2, c_start, c_end, "Txt", "{" + pos + "}" + joined(parts))
            continue
        if st.mode == "none":
            if plated_line:
                rgba = st.back_box
                bp = st.outline  # the block's own padding
                plates(0, c_start, c_end, [(b[0] - bp, b[1] - bp * 0.55, b[2] + bp, b[3] + bp * 0.55) for b in line_boxes],
                       rgba[:6], 0xFF - int(rgba[6:8], 16), (lh + bp * 1.1) * radius_k, stroke, edge_w)
            ev(2, c_start, c_end, "Txt", "{" + pos + "}" + joined(texts))
            continue
        if plated_line:  # a preset plate under the whole phrase (the style's own word plates stay on top of it)
            bp = st.outline
            plates(0, c_start, c_end, [(b[0] - bp, b[1] - bp * 0.55, b[2] + bp, b[3] + bp * 0.55) for b in line_boxes],
                   st.back_box[:6], 0, (lh + bp * 1.1) * radius_k, stroke, edge_w)
        for wi, w in enumerate(ch):
            a = w["start"] if wi else c_start
            b = ch[wi + 1]["start"] if wi + 1 < len(ch) else c_end
            if st.mode == "one":
                col = _ass_color(st.key) if w["key"] else _ass_color(st.primary)
                anim = "\\fscx70\\fscy70\\t(0,90,\\fscx112\\fscy112)\\t(90,170,\\fscx100\\fscy100)"
                ev(2, a, b, "Txt", "{" + pos + anim + f"\\c{col}" + "}" + disp(w))
                continue
            parts = []
            for wj, t in enumerate(texts):
                if st.mode == "box":
                    parts.append("{\\c&H000000&\\bord0\\shad0}" + t + "{\\r}" if wj == wi else t)
                elif st.mode == "color":
                    parts.append("{\\c" + _ass_color(st.active2 if st.active2 and ci % 2 else st.active) + "}" + t + "{\\r}" if wj == wi else t)
                elif st.mode == "fill":
                    parts.append("{\\c" + _ass_color(st.active) + "}" + t + "{\\r}" if wj <= wi else t)
            ev(2, a, b, "Txt", "{" + pos + "}" + joined(parts))
            if st.mode == "box":
                bx = boxes[wi]
                plates(0, a, b, [(bx[0] - pad, bx[1] - pad, bx[2] + pad, bx[3] + pad)], st.active, 0,
                       (lh + 2 * pad) * radius_k, stroke, edge_w)

    if hook and hook.strip():
        until = duration if hook_sec is None else min(hook_sec, duration)
        fade = "" if hook_sec is None else "\\fad(0,250)"
        hs = max(0.6, min(3.0, float(hook_size or 1.0)))
        hacc = hook_color  # the title's own accent colour (plate of «Кольорова», first line of «Два кольори»): never the subtitles'
        hook_bg = {"white": ("FFFFFF", "111111"), "black": ("000000", "FFFFFF"), "accent": (hacc or "FFE14D", "111111")}
        hpr = PRESETS.get(hook_preset or "")
        duo = hook_style == "duo"
        if hook_plate and not duo:
            hpr = (hook_plate, hook_fg or (hpr[1] if hpr else contrast_fg(hook_plate)))
        if hpr and not duo:  # a preset replaces the title's plate and letter colours
            hook_bg["preset"] = hpr
            hook_style = "preset" if hpr[0] else "outline"
        hfont = FONT_CHOICES[hook_font][0] if hook_font in FONT_CHOICES else "Montserrat Black"
        hlight = bool(hook_light and light_font(hfont))
        if hlight:
            hfont = light_font(hfont)[0]
        hook_marked, hemoji = emoji_plate.extract(hook)  # emoji of the bundled set become marks: gaps here, pictures overlaid later
        htxt = "\n".join(_ass_text(part) for part in hook_marked.split("\n"))  # Shift+Enter in the editor = a hard break
        if hook_caps == "low":
            htxt = htxt.lower()
        elif hook_caps == "cap":  # as in a sentence: a capital at the start and after . ! ?
            htxt = re.sub(r"(^|[.!?…]\s+)(\w)", lambda m: m.group(1) + m.group(2).upper(), htxt.lower())
        else:
            htxt = htxt.upper()
        hparas = [emoji_plate.glue_marks(pt.split()) for pt in htxt.split("\n")]
        hparas = [pt for pt in hparas if pt] or [[]]
        hwords = [w for pt in hparas for w in pt]
        hook_w = safe_line_width(safe, OUT_H * (9.9 if hook_pos is None else float(hook_pos)) / 100, HOOK_LINE_W, 1.05)
        # a big title must stay inside the frame: shrink it until its widest word fits between the side margins
        _em = HOOK_EM_PLATE if hook_style in hook_bg else HOOK_EM_OUTLINE  # letter size in px of the 1080-wide frame at 100 %, as in the preview
        _ratio = line_ratio(hfont, False)
        for _ in range(3):
            _base = _em * _ratio * hs
            _widest = max((tok_width(hfont, w, int(_base), _base / _ratio * emoji_plate.EMOJI_EM) for w in hwords), default=0.0)
            _room = hook_w - (2 * 18 * hs if hook_style in hook_bg else 0)
            if _widest <= _room or _widest <= 0:
                break
            hs = max(0.6, hs * _room / _widest * 0.98)
        if hook_style in hook_bg:
            bg, fg = hook_bg[hook_style]
            fg = hook_fg or fg
            hst = CaptionStyle("hook", "", hfont, int(_em * _ratio * hs), True, 0, 0, "none", primary=fg, outline=0, shadow=0)
            styles.append(_style_line("Hook", hst, align=8, italic=hook_italic, underline=hook_underline))
            hpad = 18 * hs
        else:  # "outline": big letters with an edge, no plate
            hst = CaptionStyle("hook", "", hfont, int(_em * _ratio * hs), True, 0, 0, "none", primary=hook_fg or (hpr[1] if hpr else None) or "FFFFFF",
                               outline=round((4 if duo else 6) * hs * (0.6 if hlight else 1), 1), shadow=round(3 * hs, 1))
            edge = hook_stroke if hook_stroke and not (hook_stroke == "FFFFFF" and hst.primary in LIGHT_TEXT) else "000000"
            styles.append(_style_line("Hook", hst, outline_col=edge, align=8, italic=hook_italic, underline=hook_underline))
            hpad = 0.0
        eside = hst.size / _ratio * emoji_plate.EMOJI_EM  # emoji side: the em of the letters × EMOJI_EM
        hw = [tok_width(hst.font, t, hst.size, eside) for t in hwords]
        hsp = text_width(hst.font, False, " ", hst.size)
        hlines, base = [], 0
        for pt in hparas:  # wrap every paragraph on its own, so a manual break always stays a break
            hlines += [[base + i for i in ln] for ln in wrap_lines(hw[base:base + len(pt)], hsp, hook_w - 2 * hpad)]
            base += len(pt)
        if info is not None:
            info["hook_lines"] = [len(ln) for ln in hlines]
            info["hook_scale"] = round(hs, 4)  # size after shrinking to the frame: the preview draws the title the same
            info["hook_plate_h"] = round(_ratio, 4)  # height of a line's plate in letter sizes, without the padding
        hlh = float(hst.size)
        # the preview's line step is CSS line-height 1.56 × the letter size × «Міжрядковий інтервал» whatever the font; libass's own line
        # height (hlh) depends on the font (Fira Condensed 1.2 of the letter, Montserrat 1.56), so the step is computed from the letter size
        hpitch = (hlh / _ratio) * HOOK_CSS_LINE * max(0.6, min(1.8, float(hook_lh or 1.0)))
        hoff = float(round((hpitch - hlh) / 2))  # a line sits in the middle of its step in the preview: the same for the drawn line
        htop = 190.0 if hook_pos is None else OUT_H * max(3.0, min(80.0, float(hook_pos))) / 100
        htop = max(0.0, min(htop, OUT_H - 60 - len(hlines) * hpitch - 2 * hpad))  # many big lines: lift the block so it never leaves the frame
        if hook_style in hook_bg:
            rects = []
            for li, ln in enumerate(hlines):
                lw = sum(hw[i] for i in ln) + hsp * (len(ln) - 1)
                y1 = htop + li * hpitch + hoff
                rects.append((x - lw / 2 - hpad, y1 - hpad, x + lw / 2 + hpad, y1 + hlh + hpad))
            # the fade must also apply to the plate, so it goes into the drawing too
            before = len(events)
            plates(3, 0.0, until, rects, bg, 0, (hlh + 2 * hpad) * (0.32 if hook_round else 0.0), hook_stroke, max(3.0, 5 * hs))
            if fade:
                events[before:] = [e.replace("{\\an7\\pos(0,0)", "{\\an7\\pos(0,0)" + fade, 1) for e in events[before:]]
        hrows = [" ".join(hwords[i] for i in ln) for ln in hlines]
        if duo:  # the first line takes the accent colour (orange unless one is picked), also when it is the only one, as in the preview
            hrows[0] = "{\\c" + _ass_color(hacc or "FF9F1C") + "}" + hrows[0] + "{\\r}"
        emo_items: List[Dict[str, Any]] = []
        hsink = letter_sink(hfont) * hlh / _ratio
        for li, row in enumerate(hrows):  # one event per row: libass cannot change the gap between lines of one event
            if hemoji:
                x = 540 - (sum(hw[i] for i in hlines[li]) + hsp * (len(hlines[li]) - 1)) / 2
                row, pics = emoji_gaps(row, [hwords[i] for i in hlines[li]], hst.font, hst.size, eside, x,
                                       htop + li * hpitch + hoff + hlh * (0.5 - emoji_plate.LIFT) - eside / 2, hemoji)
                emo_items += pics
            ev(5, 0.0, until, "Hook", "{\\an8\\pos(540," + str(int(round(htop + li * hpitch + hoff - hsink)) if hsink else int(htop + li * hpitch + hoff)) + ")" + fade + "}" + row)
        if emo_items:
            events.append(emoji_plate.encode(emo_items, 0.0, until, 0.25 if hook_sec is not None else 0.0))

    if plate and str(plate.get("text") or "").strip():
        # the letters are as big as on the phone (editor.css .vx-plate: 5 % of the width × scale, lines 1.1 of it, padding 0.5 of it);
        # an .ass size is the font's line height, so it is taken times the ratio
        pem = 54 * float(plate.get("scale") or 1.0)
        psz = max(24, int(round(pem * line_ratio("Montserrat Black", False))))
        pst = CaptionStyle("plate", "", "Montserrat Black", psz, True, 0, 0, "none", primary=plate["fg"], outline=0, shadow=0)
        styles.append(_style_line("Plate", pst, align=8))
        ptext, pemoji = emoji_plate.extract(str(plate["text"]))  # as in the title: gaps here, pictures overlaid later
        pwords = emoji_plate.glue_marks(_ass_text(ptext).upper().split()) or [""]
        pside = pem * emoji_plate.EMOJI_EM
        pw = [tok_width(pst.font, t, psz, pside) for t in pwords]
        psp = text_width(pst.font, False, " ", psz)
        ppad, pstep = pem * 0.5, pem * PLATE_CSS_LINE
        plines = wrap_lines(pw, psp, OUT_W * 0.86 - 2 * ppad)
        lws = [sum(pw[i] for i in ln) + psp * (len(ln) - 1) for ln in plines]
        bw, bh = max(lws), len(plines) * pstep
        cx = OUT_W * max(0.0, min(100.0, float(plate.get("x", 50)))) / 100
        top = OUT_H * max(0.0, min(100.0, float(plate.get("y", 72)))) / 100 - bh / 2
        top = max(ppad, min(OUT_H - bh - ppad, top))
        cx = max(bw / 2 + ppad, min(OUT_W - bw / 2 - ppad, cx))
        rect = (cx - bw / 2 - ppad, top - ppad, cx + bw / 2 + ppad, top + bh + ppad)
        pa, pb = float(plate.get("start", 0.0)), min(float(plate.get("end", duration)), duration)
        prad = pem * 1.1 * max(0.0, min(1.0, float(plate.get("round", 0.7))))
        plates(3, pa, pb, [rect], plate["bg"], 0, min(prad, bh / 2 + ppad, bw / 2 + ppad), None, 0)
        plate_pics: List[Dict[str, Any]] = []
        for li, ln in enumerate(plines):  # one event per row: libass's own line step is the font's, not the preview's
            row, ytop = " ".join(pwords[i] for i in ln), top + li * pstep + (pstep - psz) / 2
            if pemoji:
                row, pics = emoji_gaps(row, [pwords[i] for i in ln], pst.font, psz, pside, cx - lws[li] / 2,
                                       ytop + psz * (0.5 - emoji_plate.LIFT) - pside / 2, pemoji)
                plate_pics += pics
            ev(5, pa, pb, "Plate", "{\\an8\\pos(" + str(int(round(cx))) + "," + str(int(round(ytop))) + ")}" + row)
        if plate_pics:
            events.append(emoji_plate.encode(plate_pics, pa, pb, 0.0, "Plate"))

    if part_label and part_label.strip():
        pst = CaptionStyle("part", "", "Montserrat Black", 44, True, 0, 0, "none", primary="FFFFFF", outline=0, shadow=0)
        styles.append(_style_line("Part", pst, align=9))
        ptxt = _ass_text(part_label.strip().upper())
        pw = text_width(pst.font, False, ptxt, pst.size)
        right, top, ppad = OUT_W - 48, 64, 16
        plates(6, 0.0, duration, [(right - pw - ppad, top - ppad * 0.6, right + ppad, top + pst.size + ppad * 0.6)],
               "111111", 0x33, (pst.size + ppad) * 0.32, None, 0)
        ev(8, 0.0, duration, "Part", "{\\an9\\pos(" + str(right) + "," + str(top) + ")}" + ptxt)

    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
    )
    return head + "\n".join(styles) + "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(events) + "\n"


# ─── 2. Reframing ─────────────────────────────────────────────────────────────

@dataclass
class Layout:
    """How to turn the 16:9 frame into 9:16. Coordinates are fractions of the source frame."""
    kind: str                                   # track | split | blur | center | stream
    keyframes: List[Tuple[float, float]] = field(default_factory=list)  # (t, crop centre x) for track/center
    split: List[Tuple[float, float, float]] = field(default_factory=list)  # [(cx, cy, h)] top, bottom for split
    faces_found: float = 0.0                    # share of samples with a face
    note: str = ""
    stream: Dict[str, Any] = field(default_factory=dict)  # streamer.plan() for kind=stream
    # kind=mix («Авто» that changes along the clip): [{"t0", "t1", "kind": one|split|blur, "split": [...]}];
    # "one" parts follow keyframes
    parts: List[Dict[str, Any]] = field(default_factory=list)
    two: bool = False                           # some shot has two people (the «Кого показувати» choice matters)
    bg: Dict[str, Any] = field(default_factory=dict)  # «Весь кадр»: what is behind the picture (see normalize_bg); empty = blur
    fit: List[float] = field(default_factory=list)  # «Весь кадр»: the picture moved/zoomed by hand [dx, dy, zoom] (see normalize_fit); empty = centred, full width
    one: List[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])  # the single crop moved by hand: [dx, dy, zoom]
    duration: float = 0.0                       # length of the plan, set by plan_layout
    seg_frames: List[Dict[str, Any]] = field(default_factory=list)  # hand-moved frames of stretches (see normalize_seg_frames)
    # split screen, who is on top: `swap` = this stretch was turned over against the rest of the clip (focus «swap»),
    # `swapped` = the right person really is on top now (set by finish_layout; parts carry the same two keys)
    swap: bool = False
    swapped: bool = False
    # where the person on screen may change: [[time, mark]]; a «Кого показувати» mark at `mark` takes effect exactly at `time`
    edges: List[Tuple[float, float]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        box = lambda sp: [[round(a, 4), round(b, 4), round(c, 4)] for a, b, c in sp]
        return {"kind": self.kind, "keyframes": [[round(t, 3), round(x, 4)] for t, x in self.keyframes],
                "split": box(self.split), "faces_found": round(self.faces_found, 2), "note": self.note,
                "stream": self.stream, "two": self.two, "one": list(self.one),
                "bg": {k: v for k, v in self.bg.items() if k != "path"}, "fit": list(self.fit),
                "parts": [{"t0": round(p["t0"], 3), "t1": round(p["t1"], 3), "kind": p["kind"], "split": box(p["split"]),
                           **{k: True for k in ("swap", "swapped") if p.get(k)},
                           **({"one": [round(v, 4) for v in p["one"]]} if p.get("one") else {})}
                          for p in self.parts],
                "swap": self.swap, "swapped": self.swapped, "edges": [[round(t, 3), m] for t, m in self.edges]}

HALF_KEYS = ("top", "bot")
HAND_KEYS = (*HALF_KEYS, "one")  # "one": the single crop of «Авто» (one person on screen)


def normalize_halves(raw: Any) -> Dict[str, List[float]]:
    """Hand-moved halves of the split screen: {"top": [dx, dy, zoom], "bot": [...]}, dx/dy in source fractions;
    "one": the same for the single crop (one person on screen)."""
    out: Dict[str, List[float]] = {}
    if not isinstance(raw, dict):
        return out
    for k in HAND_KEYS:
        try:
            dx, dy, z = (float(v) for v in raw[k][:3])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        item = [round(max(-0.5, min(0.5, dx)), 4), round(max(-0.5, min(0.5, dy)), 4), round(max(1.0, min(3.0, z)), 3)]
        if item != [0.0, 0.0, 1.0]:
            out[k] = item
    return out


def normalize_seg_frames(raw: Any) -> List[Dict[str, Any]]:
    """Frames moved by hand for one stretch of the clip only: [{"t0", "t1", "halves": {"one"|"top"|"bot": [dx, dy, zoom]}}],
    clip-relative seconds, sorted and not overlapping. What a stretch does not list falls back to the whole-clip halves."""
    out: List[Dict[str, Any]] = []
    for item in (raw if isinstance(raw, list) else [])[:50]:
        try:
            t0, t1 = round(max(0.0, float(item["t0"])), 2), round(min(36000.0, float(item["t1"])), 2)
        except (KeyError, TypeError, ValueError):
            continue
        h = normalize_halves(item.get("halves") if isinstance(item, dict) else None)
        raw_h = item.get("halves") if isinstance(item, dict) else None
        if isinstance(raw_h, dict):  # a stretch may hold a key at its neutral value: it then overrides the whole-clip frame with «as planned»
            for k in HAND_KEYS:
                if k not in h and k in raw_h:
                    h[k] = [0.0, 0.0, 1.0]
        if t1 - t0 >= 0.2 and h:
            out.append({"t0": t0, "t1": t1, "halves": h})
    out.sort(key=lambda f: f["t0"])
    clean: List[Dict[str, Any]] = []
    for f in out:
        if not clean or f["t0"] >= clean[-1]["t1"] - 1e-6:
            clean.append(f)
    return clean


def _adj_boxes(boxes: Sequence[Tuple[float, float, float]], halves: Dict[str, Any]) -> List[Tuple[float, float, float]]:
    out = []
    for k, (cx, cy, hf) in zip(HALF_KEYS, boxes):
        dx, dy, z = halves.get(k, (0.0, 0.0, 1.0))
        out.append((max(0.0, min(1.0, cx + dx)), max(0.0, min(1.0, cy + dy)), max(0.08, hf / z)))
    return out


def _apply_seg_frames(layout: Layout, halves: Dict[str, Any]) -> bool:
    """
    Hand-moved frames of single stretches: the plan becomes parts (a hard cut at each edge), each part with the
    frame of its stretch (its own keys over the whole-clip ones). Returns False when there is nothing to do.
    """
    frames, dur = layout.seg_frames, layout.duration
    if not frames or dur <= 0 or layout.kind not in ("track", "split", "mix"):
        return False
    if layout.kind == "mix":
        parts = [dict(p) for p in layout.parts]
    elif layout.kind == "track":
        parts = [{"t0": 0.0, "t1": dur, "kind": "one", "split": []}]
    else:
        parts = [{"t0": 0.0, "t1": dur, "kind": "split", "split": list(layout.split), "swap": layout.swap}]
    edges = sorted({f["t0"] for f in frames} | {f["t1"] for f in frames})
    pieces: List[Dict[str, Any]] = []
    for p in parts:
        pts = [p["t0"]] + [e for e in edges if p["t0"] + 0.05 < e < p["t1"] - 0.05] + [p["t1"]]
        pieces.extend({**p, "t0": a, "t1": b} for a, b in zip(pts, pts[1:]))
    for p in pieces:
        mid = (p["t0"] + p["t1"]) / 2
        own = next((f["halves"] for f in frames if f["t0"] - 1e-6 <= mid < f["t1"]), {})
        h = {**halves, **own}
        if p["kind"] == "split" and len(p["split"]) == 2:
            p["split"] = _adj_boxes(p["split"], h)
        elif p["kind"] == "one":
            p["one"] = list(h.get("one", (0.0, 0.0, 1.0)))
    layout.parts, layout.kind, layout.split = pieces, "mix", []
    return True


SAFE_DEFAULT_GAP = 7.0  # % of the frame between the middle of the subtitles and the app's bottom panel: fits two big lines


def whole_split(layout: Layout) -> bool:
    """The screen is split for the whole clip (also when a half of one stretch was moved by hand: then the plan is parts)."""
    return layout.kind == "split" or (layout.kind == "mix" and bool(layout.parts) and all(p["kind"] == "split" for p in layout.parts))


def caption_pos(opts: Dict[str, Any], layout: Layout) -> float:
    """
    How low the subtitles stand, in % of the frame: the clip's own height, else a place off the faces — the seam
    between two people, the place the stream layout leaves, or the style's default — kept above the app's bottom
    panel when a safe zone is picked. The one rule for every render; vertical.js autoPos() is its twin for the phone.
    """
    if opts.get("pos") is not None:
        return float(opts["pos"])
    if whole_split(layout):
        return 50.0
    pos = layout.stream.get("pos")
    if pos is None:
        pos = (CAPTION_STYLES.get(opts.get("style") or "") or CAPTION_STYLES[DEFAULT_STYLE]).default_pos
    zone = SAFE_ZONES.get(opts.get("safe") or "")
    return float(min(pos, math.floor((1 - zone["bottom"]) * 100 - SAFE_DEFAULT_GAP + 1e-6)) if zone else pos)


def finish_layout(layout: Layout, opts: Dict[str, Any], bg_dir: Optional[Path] = None) -> Layout:
    """Puts the user's hand work over the automatic plan: moved halves of the split screen and the «Весь кадр» background."""
    halves = normalize_halves(opts.get("halves"))
    adj = lambda boxes: _adj_boxes(boxes, halves)  # noqa: E731
    if "one" in halves:
        layout.one = list(halves["one"])
    if _apply_seg_frames(layout, halves):
        pass
    elif halves:
        if len(layout.split) == 2:
            layout.split = adj(layout.split)
        for p in layout.parts:
            if p["kind"] == "split" and len(p.get("split") or []) == 2:
                p["split"] = adj(p["split"])
    # «Поміняти місцями»: last, so a half moved by hand goes to its new place together with its person
    if layout.kind in ("split", "mix"):
        turn = bool(opts.get("swap"))
        if len(layout.split) == 2 and layout.swap != turn:
            layout.split, layout.swapped = list(reversed(layout.split)), True
        for p in layout.parts:
            if p["kind"] == "split" and len(p.get("split") or []) == 2 and bool(p.get("swap")) != turn:
                p["split"], p["swapped"] = list(reversed(p["split"])), True
    bg = normalize_bg(opts.get("bg"))
    if bg and opts.get("frame") == "blur" and layout.kind == "blur":
        if bg["mode"] == "image":
            path = (bg_dir / bg["image"]) if bg_dir else None
            if path is None or not path.is_file():
                bg = {}  # the picture is gone: fall back to the blur
            else:
                bg["path"] = str(path)
        layout.bg = {"mode": "color", "c1": "000000", "dim": 0} if bg.get("mode") == "none" else bg
    if opts.get("frame") == "blur" and layout.kind == "blur":
        layout.fit = normalize_fit(opts.get("fit"))
    return layout


def probe_size(path: str) -> Tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation",
         "-of", "json", path], capture_output=True, text=True, timeout=30,
    )
    data = json.loads(out.stdout or "{}")
    s = (data.get("streams") or [{}])[0]
    w, h = int(s.get("width") or 0), int(s.get("height") or 0)
    rot = 0
    for sd in s.get("side_data_list") or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"]))
    if rot in (90, 270):
        w, h = h, w
    if not w or not h:
        raise RuntimeError("Не вдалося прочитати розмір відео.")
    return w, h


_detector_lock = threading.Lock()


def _make_detector(w: int, h: int):
    """detect(img) → [(x, y, w, h, score, landmarks or None)] in pixels; landmarks: 5 (x, y) points of YuNet
    (right eye, left eye, nose tip, right and left mouth corner)."""
    import cv2  # local import: the rest of the app works without OpenCV
    if YUNET_MODEL.exists() and hasattr(cv2, "FaceDetectorYN"):
        det = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (w, h), 0.6, 0.3, 5000)

        def detect(img):
            _, faces = det.detect(img)
            if faces is None:
                return []
            return [(float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[-1]), [float(v) for v in f[4:14]])
                    for f in faces]
        return detect
    cascade = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    log.warning("YuNet model missing, falling back to Haar cascade face detection")

    def detect_haar(img):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        found = cascade.detectMultiScale(gray, 1.1, 5, minSize=(24, 24))
        return [(float(x), float(y), float(fw), float(fh), 0.8, None) for (x, y, fw, fh) in found]
    return detect_haar


def _mouth_patch(gray, lm):
    """The mouth area of one face, warped to a fixed 32×16 patch (so head moves and size don't count)."""
    import cv2
    import numpy as np
    nx, ny, rx, ry, lx, ly = lm[4], lm[5], lm[6], lm[7], lm[8], lm[9]
    mw = max(4.0, abs(lx - rx))
    cx, my = (rx + lx) / 2, (ry + ly) / 2
    d = max(3.0, my - ny)
    x0, x1, y0, y1 = cx - mw * 0.8, cx + mw * 0.8, ny + d * 0.35, my + d * 1.3
    m = np.float32([[(x1 - x0) / 32, 0, x0], [0, (y1 - y0) / 16, y0]])
    return cv2.warpAffine(gray, m, (32, 16), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR).astype(np.float32)


def mouth_motion(gray_a, faces_a, gray_b, faces_b) -> List[Optional[float]]:
    """
    How much each face's mouth moves between two frames 1/8 s apart (talking makes it big, listening keeps it
    small). The face is found again on the second frame and both mouth patches are cut relative to their own
    landmarks, so a nod or a turn of the head doesn't look like speech. None: can't tell for that face.
    """
    import numpy as np
    out: List[Optional[float]] = []
    for f in faces_a:
        lm = f[5]
        if not lm:
            out.append(None)
            continue
        twin = min(faces_b, key=lambda g: abs(g[0] - f[0]) + abs(g[1] - f[1]), default=None)
        if twin is None or not twin[5] or abs(twin[0] - f[0]) > f[2] * 0.5 or abs(twin[1] - f[1]) > f[3] * 0.5:
            out.append(None)
            continue
        pa, pb = _mouth_patch(gray_a, lm), _mouth_patch(gray_b, twin[5])
        out.append(round(float(np.abs(pa - pb).mean() / (pa.std() + 4.0)), 3))
    return out


def detect_faces(source: str, start: float, end: float, sample_fps: float = 4.0, width: int = 640) -> Dict[str, Any]:
    """
    Samples frames from [start, end] and finds faces.
    Returns {"w", "h", "samples": [[t, [[cx, cy, w, h, score, mouth], ...]], ...], "cuts": [...]} with fractions of
    the frame. mouth: how much the mouth moves right after that frame (see mouth_motion), -1 when unknown; it
    tells the one who talks from the one who listens.
    Frames come in pairs 1/8 s apart (twice sample_fps); the camera cuts are found in the same ffmpeg run, so the
    whole thing costs one decode of the clip.
    """
    import cv2
    import numpy as np
    src_w, src_h = probe_size(source)
    sw = width
    sh = int(round(src_h * sw / src_w / 2)) * 2
    dur = max(0.5, end - start)
    pair_fps = sample_fps * 2
    # One decode for both jobs (a 4K source costs most in decoding): small frames for the faces go to the pipe,
    # the scene score of every frame is printed for the camera cuts. -t before -i: the decoder stops at the clip's end.
    # With the frames kept on the GPU, one small copy is scaled there first and both branches work from it.
    h192 = max(2, int(round(src_h * 192 / src_w / 2)) * 2)
    def build(hw):
        if "-hwaccel_output_format" in hw:
            graph = (f"[0:v]split[fa][ca];[fa]fps={pair_fps},{hw_scale(hw, sw, sh, 'bgr24')}[faces];"
                     f"[ca]{hw_scale(hw, 192, h192, 'yuv420p')},{_SCENE_PRINT}[cuts]")
        else:
            graph = (f"[0:v]split[fa][ca];[fa]fps={pair_fps},scale={sw}:{sh},format=bgr24[faces];"
                     f"[ca]scale=192:-2,{_SCENE_PRINT}[cuts]")
        return ["ffmpeg", "-hide_banner", "-nostats", *hw, "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
                "-i", source, "-an", "-filter_complex", graph,
                "-map", "[faces]", "-f", "rawvideo", "-", "-map", "[cuts]", "-f", "null", "-"]
    proc = run_decoding(build, timeout=max(300, int(dur * 10)), source=source, gpu_scale=True)
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError("ffmpeg не зміг прочитати кадри: " + " ".join(tail)[-300:])
    cuts = _cut_times(proc.stderr.decode("utf-8", "replace"), dur)
    frame_bytes = sw * sh * 3
    n = len(proc.stdout) // frame_bytes
    frame = lambda i: np.frombuffer(proc.stdout, dtype=np.uint8, count=frame_bytes, offset=i * frame_bytes).reshape(sh, sw, 3)
    samples: List[List[Any]] = []
    with _detector_lock:
        detect = _make_detector(sw, sh)
        for i in range(0, n, 2):
            img = frame(i)
            found = detect(img)
            mouths: List[Optional[float]] = [None] * len(found)
            if found and i + 1 < n and any(f[5] for f in found):
                nxt = frame(i + 1)
                mouths = mouth_motion(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), found,
                                      cv2.cvtColor(nxt, cv2.COLOR_BGR2GRAY), detect(nxt))
            faces = []
            for (x, y, fw, fh, score, _), m in zip(found, mouths):
                faces.append([round((x + fw / 2) / sw, 4), round((y + fh / 2) / sh, 4), round(fw / sw, 4), round(fh / sh, 4),
                              round(score, 3), -1 if m is None else m])
            samples.append([round(i / pair_fps, 3), faces])
    return {"w": src_w, "h": src_h, "samples": samples, "cuts": sorted(set(cuts))}


_PTS_RE = re.compile(r"pts_time:([0-9.]+)")


CUT_THRESHOLD = 0.3
CUT_SPIKE = 0.15         # a weaker cut counts when it is a one-frame spike ...
CUT_SPIKE_RATIO = 3.0    # ... this many times above every frame around it


# Every frame passes with its scene score printed (select itself would let almost none through, and ffmpeg 9 fails
# an output that got no frame).
_SCENE_PRINT = "select='gte(scene,0)',metadata=print:key=lavfi.scene_score"
_SCORE_RE = re.compile(r"lavfi\.scene_score=([0-9.]+)")


def _cut_times(stderr: str, dur: float, threshold: float = CUT_THRESHOLD) -> List[float]:
    """Camera cuts from the scene score of every frame: a score over threshold, or a lone spike over
    CUT_SPIKE that stands far above its neighbours (two cameras on the same set, e.g. one backdrop,
    score only ~0.2 at a cut, while motion raises the score over several frames, not one)."""
    pts: List[Tuple[float, float]] = []
    t = None
    for line in stderr.splitlines():
        m = _PTS_RE.search(line)
        if m:
            t = float(m.group(1))
            continue
        m = _SCORE_RE.search(line)
        if m and t is not None:
            pts.append((t, float(m.group(1))))
            t = None
    out = []
    for i, (t, sc) in enumerate(pts):
        if not 0.1 < t < dur - 0.1:
            continue
        near = [pts[j][1] for j in range(max(0, i - 3), min(len(pts), i + 4)) if j != i]
        if sc > threshold or (sc > CUT_SPIKE and sc >= CUT_SPIKE_RATIO * max(near or [0.0])):
            out.append(round(t, 3))
    return sorted(set(out))


def detect_cuts(source: str, start: float, end: float, threshold: float = CUT_THRESHOLD) -> List[float]:
    """Exact times (relative to start) where the source switches camera, via ffmpeg's scene score.
    -t goes before -i: as an output option with select letting almost no frame through it never ended, and ffmpeg
    decoded the rest of a 2-hour 4K video until the timeout."""
    dur = max(0.5, end - start)
    try:
        src_w, src_h = probe_size(source)
    except Exception:
        src_w, src_h = 16, 9
    h192 = max(2, int(round(src_h * 192 / src_w / 2)) * 2)
    proc = run_decoding(lambda hw: ["ffmpeg", "-hide_banner", "-nostats", *hw, "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
                                    "-i", source, "-an",
                                    "-vf", (hw_scale(hw, 192, h192, "yuv420p") if "-hwaccel_output_format" in hw
                                            else "scale=192:-2") + f",{_SCENE_PRINT}",
                                    "-f", "null", "-"], timeout=max(300, int(dur * 10)), source=source, gpu_scale=True)
    return _cut_times(proc.stderr.decode("utf-8", "replace"), dur, threshold)


def _crop_w_frac(src_w: int, src_h: int) -> float:
    return min(1.0, (src_h * 9 / 16) / src_w)


def _median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def plan_layout(faces: Dict[str, Any], mode: str = "auto", duration: Optional[float] = None) -> Layout:
    """Turns face samples into a crop plan. Pure function (easy to test)."""
    samples = faces.get("samples") or []
    layout = _plan_layout(faces, mode, duration)
    layout.duration = duration if duration is not None else (samples[-1][0] if samples else 0.0)
    layout.seg_frames = normalize_seg_frames(faces.get("seg_frames")) if layout.kind in ("track", "split", "mix") else []
    return layout


def _plan_layout(faces: Dict[str, Any], mode: str = "auto", duration: Optional[float] = None) -> Layout:
    src_w, src_h = int(faces["w"]), int(faces["h"])
    samples = faces.get("samples") or []
    duration = duration if duration is not None else (samples[-1][0] if samples else 0.0)
    cw = _crop_w_frac(src_w, src_h)
    if mode not in FRAME_MODES:
        mode = "auto"
    if cw >= 0.999:
        # Already vertical (or narrower): nothing to crop.
        return Layout("center", [(0.0, 0.5)], note="Відео вже вертикальне.")
    if mode == "blur":
        return Layout("blur")
    if mode == "center" or not samples:
        return Layout("center", [(0.0, 0.5)], note="" if mode == "center" else "Кадри не прочитано, показую центр.")

    # Keep only real people: drop faces much smaller than the biggest one in the same sample.
    clean: List[Tuple[float, List[List[float]]]] = []
    for t, fs in samples:
        fs = [f for f in fs if f[4] >= 0.6]
        if fs:
            big = max(f[2] * f[3] for f in fs)
            fs = [f for f in fs if f[2] * f[3] >= 0.3 * big]
        clean.append((float(t), fs))
    with_face = sum(1 for _, fs in clean if fs)
    found = with_face / len(clean)

    if mode == "auto":
        if found < 0.25:
            return Layout("blur", faces_found=found, note="Обличчя майже не видно, тому показую весь кадр.")
        return _plan_auto(clean, faces, cw, duration, found)

    # Two people talking (podcast, one camera): two close-ish faces of similar size, far apart, in most samples.
    if mode == "split":
        pairs = []
        for _, fs in clean:
            big = [f for f in fs if f[3] >= 0.10]  # background people are small; skip them
            if len(big) >= 2:
                a, b = sorted(sorted(big, key=lambda f: f[2] * f[3], reverse=True)[:2], key=lambda f: f[0])
                if b[0] - a[0] > cw * 0.9 and min(a[2] * a[3], b[2] * b[3]) >= 0.5 * max(a[2] * a[3], b[2] * b[3]):
                    pairs.append((a, b))
        if len(pairs) >= 0.7 * len(clean):
            out = []
            for k in (0, 1):
                fx = _median([p[k][0] for p in pairs])
                fy = _median([p[k][1] for p in pairs])
                fh = _median([p[k][3] for p in pairs])
                out.append((fx, fy, max(0.62, min(1.0, fh * 3.2))))
            return Layout("split", split=out, faces_found=found)
        if mode == "split":
            mode = "track"
            note = "У цьому кліпі двоє людей не сидять в одному кадрі, тому кадр слідкує за тим, хто в кадрі."
        else:
            note = ""
    else:
        note = ""

    if found < 0.25:
        if mode == "auto":
            return Layout("blur", faces_found=found, note="Обличчя майже не видно, тому показую весь кадр.")
        return Layout("center", [(0.0, 0.5)], faces_found=found, note="Обличчя не знайдено, тому кадр по центру.")

    keys = _track_keyframes(clean, [float(c) for c in faces.get("cuts") or []], cw, duration,
                            joins=[float(j) for j in faces.get("joins") or []])
    return Layout("track", keyframes=keys, faces_found=found, note=note)


# ─── Smart «Авто»: who is in each shot, who talks ────────────────────────────

# swap: both, with top and bottom turned over; p1 / p2: the 2nd / 3rd person from the left (3 or 4 people in a shot)
FOCUS_CHOICES = ("auto", "left", "right", "both", "swap", "p1", "p2")
MAX_PEOPLE = 4           # people «Авто» tells apart in one shot
SPEAKER_RATIO = 1.4      # one mouth moves this much more than the other's: that one talks
LOGIT_GAP = 2.0         # 3+ people: chances saturate near 1 (0.98 vs 0.83 is no 1.4x), so a lead is also read on the odds scale
MOUTH_QUIET = 0.25       # both mouths below this (smoothed): nobody visibly talks, keep what is on screen
MIN_SPEAKER_RUN = 1.5    # s; a shorter turn doesn't move the camera (a "yes" or a laugh of the listener)
MIN_BLUR_SHOT = 1.0      # s; a shot this long without faces (a graphic, the table) is shown whole


def _logit(p: float) -> float:
    p = min(0.995, max(0.005, p))
    return math.log(p / (1 - p))


def _merge_fragments(tracks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    One person can end up as two tracks (the track jumps to a neighbouring face for a moment and the person
    gets a new one when it comes back). Tracks that sit in about the same place and are never seen in the same
    sample are one person: a person is not in two places at once, two people at one place show up together.
    """
    tracks = sorted(tracks, key=lambda t: -len(t["hits"]))
    kept: List[Dict[str, Any]] = []
    for tr in tracks:
        cx = _median([f[0] for f in tr["hits"].values()])
        cy = _median([f[1] for f in tr["hits"].values()])
        w = _median([f[2] for f in tr["hits"].values()])
        h = _median([f[3] for f in tr["hits"].values()])
        for k in kept:
            if abs(cx - k["_cx"]) >= max(0.06, 1.3 * max(w, k["_w"])) or abs(cy - k["_cy"]) >= 1.5 * max(h, k["_h"]):
                continue
            both = len(set(tr["hits"]) & set(k["hits"]))  # a stray second detection on the same person may share a few samples
            if both <= 0.3 * min(len(tr["hits"]), len(k["hits"])):
                k["hits"].update({j: f for j, f in tr["hits"].items() if j not in k["hits"]})
                break
        else:
            kept.append({**tr, "hits": dict(tr["hits"]), "_cx": cx, "_cy": cy, "_w": w, "_h": h})
    return kept


def people_by_time(faces: Dict[str, Any]) -> List[Any]:
    """
    Who is on screen over time for the «Кадр по секундах» view: [[t, [[cx, cy, w, h], ...]], ...] with only the
    people «Авто» plans with (the tracks of _people, per shot, left to right), not every face the detector found.
    """
    samples = faces.get("samples") or []
    clean: List[Tuple[float, List[List[float]]]] = []
    for t, fs in samples:
        fs = [f for f in fs if f[4] >= 0.6]
        if fs:
            big = max(f[2] * f[3] for f in fs)
            fs = [f for f in fs if f[2] * f[3] >= 0.3 * big]
        clean.append((float(t), fs))
    if not clean:
        return []
    cuts = [float(c) for c in faces.get("cuts") or []]
    bounds = [0.0] + sorted({c for c in cuts if c > 0}) + [clean[-1][0] + 1.0]
    out: List[Any] = [[round(t, 2), []] for t, _ in clean]
    for s0, s1 in zip(bounds, bounds[1:]):
        idx = [i for i, (t, _) in enumerate(clean) if s0 <= t < s1]
        shot = [clean[i] for i in idx]
        if not shot:
            continue
        for tr in _people(shot):
            for j, f in tr["hits"].items():
                out[idx[j]][1].append([round(f[0], 4), round(f[1], 4), round(f[2], 4), round(f[3], 4)])
        for i in idx:
            out[i][1].sort(key=lambda f: f[0])
    return out


def _people(shot: List[Tuple[float, List[List[float]]]]) -> List[Dict[str, Any]]:
    """
    The people of one shot: faces of neighbouring samples are linked into tracks by where they sit.
    Background people (much smaller than the main ones) and faces seen only now and then are dropped.
    Returns at most MAX_PEOPLE, left to right: {"cx", "cy", "h", "w", "hits": {sample index: face}}.
    The two biggest are kept as before; a 3rd or 4th one must be close to their size and seen in half the shot
    (a host in the middle of a three-person podcast, not a passer-by).
    """
    tracks: List[Dict[str, Any]] = []
    for j, (_, fs) in enumerate(shot):
        taken = set()
        for f in sorted(fs, key=lambda f: f[2] * f[3], reverse=True):
            best = None
            for k, tr in enumerate(tracks):
                if k in taken or tr["last"] < j - 8:
                    continue
                d = abs(f[0] - tr["x"])
                if d < max(0.06, tr["fw"] * 1.3) and (best is None or d < best[0]):
                    best = (d, k)
            if best is None:
                tracks.append({"x": f[0], "fw": f[2], "last": j, "hits": {j: f}})
                taken.add(len(tracks) - 1)
            else:
                tr = tracks[best[1]]
                tr.update(x=f[0], fw=f[2], last=j)
                tr["hits"][j] = f
                taken.add(best[1])
    tracks = _merge_fragments(tracks)
    need = max(2, int(0.3 * len(shot) + 0.999))
    people = []
    for tr in tracks:
        if len(tr["hits"]) < need:
            continue
        hs = list(tr["hits"].values())
        people.append({"cx": _median([f[0] for f in hs]), "cy": _median([f[1] for f in hs]),
                       "h": _median([f[3] for f in hs]), "w": _median([f[2] for f in hs]), "hits": tr["hits"]})
    if not people:
        return []
    top = max(p["h"] for p in people)
    people = [p for p in people if p["h"] >= 0.45 * top and p["h"] >= 0.05]
    if not people:  # every face is tiny (a far-away shot): nobody to frame
        return []
    people = sorted(people, key=lambda p: p["h"] * p["w"], reverse=True)
    # People sit on one row: a face far above or below it is a poster, not a guest. The row is not the middle of
    # the two biggest faces: a standing host and a seated guest are far apart in height, and a standing woman next
    # to the host sat outside that middle. A 3rd/4th face counts when it is level with ANY person already kept.
    kept = people[:2]
    extra: List[Dict[str, Any]] = []
    for p in people[2:]:
        if len(kept) + len(extra) >= MAX_PEOPLE:
            break
        if p["h"] >= 0.6 * top and len(p["hits"]) >= 0.5 * len(shot) and min(abs(p["cy"] - q["cy"]) for q in kept + extra) <= top:
            extra.append(p)
    return sorted(kept + extra, key=lambda p: p["cx"])


def _together(a: Dict[str, Any], b: Dict[str, Any], cw: float) -> bool:
    """Both faces fit into one 9:16 crop with a little air around them."""
    return abs(b["cx"] - a["cx"]) + max(a["w"], b["w"]) * 1.4 <= cw * 0.95


def _in(t: float, spans: Optional[Sequence[Tuple[float, float]]], pad: float = 0.0) -> bool:
    return any(a - pad <= t <= b + pad for a, b in spans or [])


def _focus_at(t: float, focus: Sequence[Tuple[float, str]]) -> str:
    who = "auto"
    for ft, w in focus:
        if ft <= t + 1e-6:
            who = w
        else:
            break
    return who


def _runs(labels: List[Any]) -> List[List[int]]:
    """[start, end) index runs of equal labels."""
    out: List[List[int]] = []
    for i, lb in enumerate(labels):
        if out and labels[out[-1][0]] == lb:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return out


def _speaker_labels(shot: List[Tuple[float, List[List[float]]]], people: List[Dict[str, Any]],
                    speech: Optional[Sequence[Tuple[float, float]]], focus: Sequence[Tuple[float, str]],
                    solo: bool = False) -> List[Any]:
    """
    Per sample of a shot with two or more people: the index of the person on screen (0 = leftmost), or
    ("both", i, j) / ("swap", i, j) for the split screen of persons i < j (swap: person j on top).
    The one whose mouth moves clearly more than everybody else's while someone speaks is on screen; two talking
    (or no telling which of two) is the split screen of those two. The user's choice («Кого показувати») wins
    from its moment on.
    solo («Не ділити екран»): no telling which one = whoever is on the screen stays; only «Обидва» by hand splits.
    """
    n = len(shot)
    k_all = len(people)
    times = [t for t, _ in shot]

    def mouth(k: int, j: int) -> Optional[float]:
        vals = [people[k]["hits"][i][5] for i in range(n) if abs(times[i] - times[j]) <= 0.75 and i in people[k]["hits"]
                and len(people[k]["hits"][i]) > 5 and people[k]["hits"][i][5] >= 0]
        return sum(vals) / len(vals) if vals else None

    auto: List[Any] = []
    for j in range(n):
        if speech is not None and not _in(times[j], speech, 0.25):
            auto.append(None)
            continue
        known = sorted(((m, k) for k in range(k_all) if (m := mouth(k, j)) is not None), reverse=True)
        if not known or known[0][0] < MOUTH_QUIET:
            auto.append(None)
            continue
        (a, ka), b = known[0], (known[1] if len(known) > 1 else (0.0, None))
        if b[1] is None or a >= SPEAKER_RATIO * b[0] or (k_all >= 3 and _logit(a) - _logit(b[0]) >= LOGIT_GAP):
            auto.append(ka)
        elif solo:
            auto.append(None)
        else:
            auto.append(("both", min(ka, b[1]), max(ka, b[1])))
    # quiet moments keep what was on screen; a shot that starts quiet takes its first answer
    # nobody stands out in the whole shot: both, or with `solo` the one with the bigger face
    unsure = max(range(k_all), key=lambda k: people[k]["h"]) if solo else ("both", 0, k_all - 1)
    first = next((x for x in auto if x is not None), unsure)
    last: Any = first
    for j in range(n):
        if auto[j] is None:
            auto[j] = last
        last = auto[j]
    # a turn shorter than MIN_SPEAKER_RUN joins the one before it (the first one: the one after it)
    period = (times[-1] - times[0]) / max(1, n - 1) if n > 1 else 0.25
    changed = True
    while changed:
        changed = False
        runs = _runs(auto)
        if len(runs) < 2:
            break
        for r_i, (a0, a1) in enumerate(runs):
            if (a1 - a0) * period < MIN_SPEAKER_RUN:
                fill = auto[runs[r_i - 1][0]] if r_i > 0 else auto[runs[r_i + 1][0]]
                for j in range(a0, a1):
                    auto[j] = fill
                changed = True
                break
    # «Обидва» picked by hand: the two who talk now; one talking: that one and the one who talked before
    # (with two people in the shot that is always the left and the right one)
    pair_at: List[Tuple[int, int]] = []
    prev_other: Optional[int] = None
    cur: Optional[int] = None
    for j in range(n):
        lb = auto[j]
        if isinstance(lb, tuple):
            pair_at.append((lb[1], lb[2]))
            continue
        if cur is not None and lb != cur:
            prev_other = cur
        cur = lb
        other = prev_other if prev_other is not None and prev_other != lb else (lb + 1 if lb + 1 < k_all else lb - 1)
        pair_at.append((min(lb, other), max(lb, other)))
    pick = {"left": 0, "right": k_all - 1, "p1": 1 if k_all >= 3 else None, "p2": 2 if k_all >= 4 else None}
    out = []
    for j in range(n):
        who = _focus_at(times[j], focus)
        if who in ("both", "swap"):
            out.append((who, *pair_at[j]))
        elif pick.get(who) is not None:
            out.append(pick[who])
        else:
            out.append(auto[j])
    return out


def _snap_to_speech(t: float, lo: float, hi: float, speech: Optional[Sequence[Tuple[float, float]]]) -> float:
    """A switch to the other person lands on the start of a phrase nearby, if there is one."""
    best = None
    for a, _ in speech or []:
        if lo < a < hi and t - 0.6 <= a <= t + 0.3 and (best is None or abs(a - t) < abs(best - t)):
            best = a
    return best if best is not None else t


def _split_boxes(a: Dict[str, Any], b: Dict[str, Any]) -> List[Tuple[float, float, float]]:
    return [(p["cx"], p["cy"], max(0.62, min(1.0, p["h"] * 3.2))) for p in (a, b)]


def _plan_auto(clean: List[Tuple[float, List[List[float]]]], faces: Dict[str, Any], cw: float, duration: float,
               found: float) -> Layout:
    """
    «Авто», planned shot by shot (a shot: between two camera cuts, or two joins of «Прибрати паузи»):
      - one person in the shot: the crop follows that person;
      - two people far apart: the one who talks is on screen; both talk (or no telling who): split screen,
        left person on top; two people close together: one crop for both;
      - nobody (a graphic, the table): the whole frame on a blurred background.
    faces may carry "speech" ([(start, end)] when someone speaks) and "focus" ([(t, "auto"|"left"|"right"|"both"|"swap")],
    the user's «Кого показувати» from that moment on), and "solo": never split the screen by itself.
    """
    cuts = [float(c) for c in faces.get("cuts") or []]
    joins = [float(j) for j in faces.get("joins") or []]
    speech = [(float(a), float(b)) for a, b in faces["speech"]] if faces.get("speech") is not None else None
    focus = sorted((float(t), str(w)) for t, w in faces.get("focus") or [] if w in FOCUS_CHOICES)
    end = max(duration, clean[-1][0] + 0.25)
    bounds = [0.0] + sorted({c for c in [*cuts, *joins] if 0 < c < duration}) + [end]

    track: List[Tuple[float, List[List[float]]]] = []  # what the single crop follows, per sample
    parts: List[Dict[str, Any]] = []                     # {"t0", "t1", "kind": one|split|blur, "split"}
    switches: List[float] = []
    edges: List[Tuple[float, float]] = []
    two = False

    def add(t0: float, t1: float, kind: str, split: Optional[List[Tuple[float, float, float]]] = None, swap: bool = False) -> None:
        if t1 - t0 <= 1e-3:
            return
        if parts and parts[-1]["kind"] == kind and (kind != "split" or (parts[-1]["split"] == split and parts[-1]["swap"] == swap)):
            parts[-1]["t1"] = t1
        else:
            parts.append({"t0": t0, "t1": t1, "kind": kind, "split": split or [], "swap": swap and kind == "split"})

    def last_swap() -> bool:
        return bool(parts and parts[-1]["swap"])

    def edge(t: float, first: float) -> None:
        """The picture may change at t; `first` is the first sample after it. Marks are kept in tenths of a second:
        the mark is the tenth after the sample before `first` and not after `first`, so no sample falls on the wrong side."""
        prev = max((x for x, _ in clean if x < first - 1e-6), default=None)
        if prev is None:
            return
        tenths = [k / 10 for k in range(int(prev * 10) , int(first * 10) + 2) if prev + 1e-6 < k / 10 <= first + 1e-6]
        if tenths:
            edges.append((t, min(tenths, key=lambda m: abs(m - t))))

    for s0, s1 in zip(bounds, bounds[1:]):
        shot = [(t, fs) for t, fs in clean if s0 <= t < s1]
        if not shot:
            add(s0, s1, parts[-1]["kind"] if parts else "one", parts[-1]["split"] if parts else None, last_swap())
            continue
        if s0 > 0:
            edge(s0, shot[0][0])
        people = _people(shot)
        if not people:
            track.extend((t, []) for t, _ in shot)
            add(s0, s1, "blur" if s1 - s0 >= MIN_BLUR_SHOT else (parts[-1]["kind"] if parts else "one"),
                parts[-1]["split"] if parts else None, last_swap())
            continue
        if len(people) == 2:
            a, b = people
            both_seen = sum(1 for j in range(len(shot)) if j in a["hits"] and j in b["hits"])
            either = sum(1 for j in range(len(shot)) if j in a["hits"] or j in b["hits"])
            if both_seen < 0.4 * either:
                # two faces, but not at the same time: one person moving (or a cut nobody found);
                # the single crop picks who to follow sample by sample
                track.extend(shot)
                add(s0, s1, "one")
                continue
        if len(people) == 1:
            p = people[0]
            track.extend((t, [p["hits"][j]] if j in p["hits"] else []) for j, (t, _) in enumerate(shot))
            add(s0, s1, "one")
            continue
        two = True
        labels = _speaker_labels(shot, people, speech, focus, bool(faces.get("solo")))
        if len(people) == 2 and _together(*people, cw):
            a, b = people
            # one crop holds both; «left»/«right» still pick one of them
            for j, (t, _) in enumerate(shot):
                lb = labels[j] if _focus_at(t, focus) in ("left", "right") else "both"
                if not isinstance(lb, int):
                    fa, fb = a["hits"].get(j), b["hits"].get(j)
                    xa, xb = fa[0] if fa else a["cx"], fb[0] if fb else b["cx"]
                    track.append((t, [[(xa + xb) / 2, (a["cy"] + b["cy"]) / 2, max(a["w"], b["w"]), max(a["h"], b["h"]), 1.0]]))
                else:
                    f = people[lb]["hits"].get(j)
                    track.append((t, [f] if f else []))
            add(s0, s1, "one")
            continue
        for r0, r1 in _runs(labels):
            lb = labels[r0]
            t0 = s0 if r0 == 0 else _snap_to_speech((shot[r0 - 1][0] + shot[r0][0]) / 2, s0, s1, speech)
            t1 = s1 if r1 == len(shot) else _snap_to_speech((shot[r1 - 1][0] + shot[r1][0]) / 2, s0, s1, speech)
            if r0 > 0:
                switches.append(t0)
                edge(t0, shot[r0][0])
            if isinstance(lb, int):
                for j in range(r0, r1):
                    f = people[lb]["hits"].get(j)
                    track.append((shot[j][0], [f] if f else []))
                add(t0, t1, "one")
                continue
            a, b = people[lb[1]], people[lb[2]]
            if len(people) > 2 and _together(a, b, cw):
                # of three or more, the two who talk sit side by side: one crop holds both of them
                for j in range(r0, r1):
                    fa, fb = a["hits"].get(j), b["hits"].get(j)
                    xa, xb = fa[0] if fa else a["cx"], fb[0] if fb else b["cx"]
                    track.append((shot[j][0], [[(xa + xb) / 2, (a["cy"] + b["cy"]) / 2, max(a["w"], b["w"]), max(a["h"], b["h"]), 1.0]]))
                add(t0, t1, "one")
                continue
            for j in range(r0, r1):
                track.append((shot[j][0], []))
            add(t0, t1, "split", _split_boxes(a, b), lb[0] == "swap")

    keys = _track_keyframes(track, cuts, cw, duration, joins=sorted({*joins, *switches})) if track else [(0.0, 0.5)]
    kinds = {p["kind"] for p in parts}
    if kinds <= {"one"}:
        return Layout("track", keyframes=keys, faces_found=found, two=two, edges=edges)
    if kinds == {"split"} and len(parts) == 1:
        return Layout("split", split=parts[0]["split"], faces_found=found, two=two, swap=parts[0]["swap"], edges=edges)
    if kinds == {"blur"}:
        return Layout("blur", faces_found=found, two=two)
    parts[-1]["t1"] = max(parts[-1]["t1"], duration)
    return Layout("mix", keyframes=keys, faces_found=found, two=two, parts=parts, edges=edges)


def faces_on_cut_timeline(faces: Dict[str, Any], cuts_rel: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    """
    Face samples of a clip moved onto the timeline without the pauses («Прибрати паузи»), so the camera is
    planned for the video that is actually rendered. Samples inside a removed pause are dropped, camera cuts
    inside one are dropped too, and every join becomes a shot boundary ("joins"): the jump cut there is
    the place where the crop may switch, instead of gliding across it.
    """
    import pauses
    if not cuts_rel:
        return faces
    samples = []
    for t, fs in faces.get("samples") or []:
        m = pauses.map_time(float(t), cuts_rel)
        if m is not None:
            samples.append([round(m, 3), fs])
    cuts = []
    for c in faces.get("cuts") or []:
        m = pauses.map_time(float(c), cuts_rel)
        if m is not None:
            cuts.append(round(m, 3))
    joins = []
    for a, b in cuts_rel:
        j = round(pauses.map_time_clamped(a, cuts_rel), 3)
        if j > 0.05 and (not joins or j - joins[-1] > 0.05):
            joins.append(j)
    out = {**faces, "samples": samples, "cuts": sorted(set(cuts)), "joins": joins}
    if faces.get("speech") is not None:
        speech = [(pauses.map_time_clamped(float(a), cuts_rel), pauses.map_time_clamped(float(b), cuts_rel))
                  for a, b in faces["speech"]]
        out["speech"] = [(round(a, 3), round(b, 3)) for a, b in speech if b - a > 0.02]
    if faces.get("focus"):
        out["focus"] = [(round(pauses.map_time_clamped(float(t), cuts_rel), 3), w) for t, w in faces["focus"]]
    if faces.get("seg_frames"):
        out["seg_frames"] = [{**f, "t0": round(pauses.map_time_clamped(float(f["t0"]), cuts_rel), 3),
                              "t1": round(pauses.map_time_clamped(float(f["t1"]), cuts_rel), 3)} for f in faces["seg_frames"]]
    return out


def on_source_timeline(layout: Layout, faces: Dict[str, Any], cuts_rel: Sequence[Tuple[float, float]]) -> Layout:
    """
    The way back from faces_on_cut_timeline: a plan made without the pauses, with its times moved onto the clip as it
    lies in the source. The phone preview plays the source and jumps over the pauses, so it needs these times; planning
    it on the untouched clip gave another plan than the render's. What happens at a join happens where the next piece starts.
    faces: the samples of the untouched clip.
    """
    import pauses
    if not cuts_rel:
        return layout
    joins = [(pauses.map_time_clamped(a, cuts_rel), b) for a, b in cuts_rel]  # (time in the cut clip, start of the next piece)

    def back(t: float) -> float:
        if t <= 0:
            return 0.0
        for j, b in reversed(joins):
            if t >= j - 0.01:  # a switch at a join ends 5 ms before it (_track_keyframes)
                return b + (t - j)
        return t

    keys: List[Tuple[float, float]] = []
    for i, (t, x) in enumerate(layout.keyframes):
        after = layout.keyframes[i + 1][0] if i + 1 < len(layout.keyframes) else None
        # the two ends of one switch stay together, also when a join falls between them
        keys.append((back(after) - (after - t) if t > 0 and after is not None and after - t <= JUMP_SPAN else back(t), x))
    layout.keyframes = keys
    for p in layout.parts:
        p["t0"], p["t1"] = back(p["t0"]), back(p["t1"])

    times = [(float(t), pauses.map_time(float(t), cuts_rel)) for t, _ in faces.get("samples") or []]
    kept = [(t, m) for t, m in times if m is not None]
    edges = []
    for t, mark in layout.edges:  # the mark again in tenths of a second between the same two samples (edge() in _plan_auto)
        prev = max((s for s, m in kept if m < mark - 1e-3), default=0.0)
        first = min((s for s, m in kept if m >= mark - 1e-3), default=None)
        if first is None:
            continue
        at = back(t)
        tenths = [k / 10 for k in range(int(prev * 10), int(first * 10) + 2) if prev + 1e-6 < k / 10 <= first + 1e-6]
        if tenths:
            edges.append((at, min(tenths, key=lambda m: abs(m - at))))
    layout.edges = edges
    return layout


HOLD_BEFORE_JUMP = 1.0  # s the person must stay away from the crop's centre before it jumps to them


def _track_keyframes(clean: List[Tuple[float, List[List[float]]]], cuts: List[float], cw: float,
                     duration: float, joins: Sequence[float] = ()) -> List[Tuple[float, float]]:
    """
    Camera path for one followed person, like a calm camera operator:
      - at a camera cut in the source, the crop switches exactly on that frame (the jump hides in the cut);
        the joins left by «Прибрати паузи» (joins) count as cuts too;
      - inside one shot it stands still; when the person has clearly moved away it jumps in one frame (never slides).
    """
    lo, hi = cw / 2, 1 - cw / 2
    clamp = lambda v: max(lo, min(hi, v))
    dead = cw * 0.2    # how far the face may drift before the camera moves

    # Split samples into shots.
    bounds = [0.0] + sorted({c for c in [*cuts, *joins] if 0 < c < duration}) + [max(duration, clean[-1][0] + 1)]
    shots = []
    for s0, s1 in zip(bounds, bounds[1:]):
        idx = [i for i, (t, _) in enumerate(clean) if s0 <= t < s1]
        if idx:
            shots.append((s0, s1, idx))

    keys: List[Tuple[float, float]] = []
    cam: Optional[float] = None
    for si, (s0, s1, idx) in enumerate(shots):
        # Pick the person per sample: sticky to the current one unless another is clearly bigger.
        targets: List[Optional[float]] = []
        prev: Optional[float] = None
        for i in idx:
            fs = clean[i][1]
            if not fs:
                targets.append(None)
                continue
            biggest = max(fs, key=lambda f: f[2] * f[3])
            choice = biggest
            if prev is not None:
                near = min(fs, key=lambda f: abs(f[0] - prev))
                if near[2] * near[3] >= 0.7 * biggest[2] * biggest[3]:
                    choice = near
            prev = choice[0]
            targets.append(choice[0])
        known = [x for x in targets if x is not None]
        if not known:
            if cam is None:
                cam = 0.5
            if not keys:
                keys.append((0.0, cam))
            continue
        filled, last = [], known[0]
        for x in targets:
            last = x if x is not None else last
            filled.append(last)
        k = 2
        smooth = [clamp(_median(filled[max(0, j - k): j + k + 1])) for j in range(len(filled))]
        times = [clean[i][0] for i in idx]

        hold = max(2, int(round(HOLD_BEFORE_JUMP / max(1e-3, (times[-1] - times[0]) / max(1, len(times) - 1)))))
        start_x = clamp(_median(smooth[: hold * 2]))
        if cam is None:
            keys.append((0.0, start_x))
        elif abs(start_x - cam) > dead * 0.5:
            # Hard switch exactly on the cut frame.
            # (the move is complete a few ms before the cut frame's timestamp, so that frame already shows the new crop)
            keys.append((max(keys[-1][0], s0 - 0.025), cam))
            keys.append((max(keys[-1][0] + 0.001, s0 - 0.005), start_x))
        else:
            start_x = cam
        cam = start_x

        # Inside the shot the crop stands still. Only when the person has clearly moved away for a while
        # (HOLD_BEFORE_JUMP) does it jump to them in one frame, like a cut; it never slides.
        j = 0
        while j < len(smooth):
            run = smooth[j: j + hold]
            if len(run) == hold and all(abs(h - cam) > dead for h in run) and max(run) - min(run) < dead:
                tgt = clamp(_median(smooth[j: j + hold * 2]))
                t = max(times[j], keys[-1][0] + 0.03)
                keys.append((t - 0.02, cam))
                keys.append((t, tgt))
                cam = tgt
                j += hold
                continue
            j += 1
    return keys or [(0.0, 0.5)]


def _ease(u: str) -> str:
    """smoothstep(u) = u²(3−2u): starts and stops gently (ffmpeg expression)."""
    return f"({u})*({u})*(3-2*({u}))"


JUMP_SPAN = 0.0255  # s; keyframes this close are one instant switch (the preview does the same: cropX in vertical.js)


def _x_expr(keys: Sequence[Tuple[float, float]], src_w: int, crop_px: int, tvar: str = "t") -> str:
    """ffmpeg expression for the crop's left edge: eased moves between keyframes, as a flat sum (no nesting).
    tvar: the time it follows (an expression of t when the frames are a piece of the clip, see segment_frames)."""
    def px(cx: float) -> float:
        return max(0.0, min(src_w - crop_px, cx * src_w - crop_px / 2))
    base = px(keys[0][1])
    terms = [f"{base:.1f}"]
    for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
        d = px(x1) - px(x0)
        if abs(d) < 0.5:
            continue
        if t1 - t0 <= JUMP_SPAN:  # a switch, not a move: a frame that falls inside it must not show the crop half way
            terms.append(f"{d:+.1f}*gte({tvar},{t1 - 0.0005:.4f})")
            continue
        span = max(0.02, t1 - t0)
        terms.append(f"{d:+.1f}*{_ease(f'clip(({tvar}-{t0:.3f})/{span:.3f},0,1)')}")
    return "".join(terms)


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def _one_crop(keys: Sequence[Tuple[float, float]], src_w: int, src_h: int, one: Optional[Sequence[float]] = None,
              tvar: str = "t") -> str:
    """The single 9:16 crop following keys (unlabelled filter), moved and zoomed by hand (one = [dx, dy, zoom])."""
    dx, dy, z = (list(one) if one else [0.0, 0.0, 1.0])[:3]
    z = max(1.0, z)
    crop_px = _even(min(src_w, src_h * 9 / 16) / z)
    ch = _even(src_h) if z < 1.001 else _even(min(src_h, crop_px * 16 / 9))
    y = int(max(0, min(src_h - ch, (0.5 + dy) * src_h - ch / 2)))
    keys = [(t, x + dx) for t, x in (keys or [(0.0, 0.5)])]
    return f"crop={crop_px}:{ch}:x='{_x_expr(keys, src_w, crop_px, tvar)}':y={y}"


def _key_window(keys: Sequence[Tuple[float, float]], lo: float, hi: float) -> List[Tuple[float, float]]:
    """The keyframes that matter between lo and hi (the expression stays short)."""
    keys = list(keys) or [(0.0, 0.5)]
    i0 = max([i for i, (t, _) in enumerate(keys) if t <= lo] or [0])
    i1 = min([i for i, (t, _) in enumerate(keys) if t >= hi] or [len(keys) - 1])
    return keys[i0: i1 + 1] or keys[:1]


def _split_chain(split: Sequence[Tuple[float, float, float]], src_w: int, src_h: int, tag: str) -> str:
    """Two people stacked (top: first box). Unlabelled input and output, 1080×1920."""
    parts = []
    for name, (cx, cy, hf) in zip(("t", "b"), split):
        ch = _even(src_h * hf)
        cwp = _even(min(src_w, ch * OUT_W / (OUT_H / 2)))
        ch = _even(min(ch, cwp * (OUT_H / 2) / OUT_W))
        x = max(0, min(src_w - cwp, int(cx * src_w - cwp / 2)))
        y = max(0, min(src_h - ch, int(cy * src_h - ch * 0.42)))
        parts.append(f"[{tag}{name}i]crop={cwp}:{ch}:{x}:{y},scale={OUT_W}:{OUT_H // 2}:flags=lanczos+accurate_rnd,setsar=1[{tag}{name}]")
    return f"split=2[{tag}ti][{tag}bi];" + ";".join(parts) + f";[{tag}t][{tag}b]vstack=2"


BG_MODES = ("none", "blur", "color", "gradient", "image")
BG_DIMS = (0, 25, 50, 75)
BG_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def _hex6(v: Any) -> Optional[str]:
    c = str(v or "").upper().lstrip("#")
    return c if re.fullmatch(r"[0-9A-F]{6}", c) else None


def normalize_bg(raw: Any) -> Dict[str, Any]:
    """«Весь кадр» background: {"mode": none|blur|color|gradient|image, "c1", "c2", "image", "dim"}. none = black (what new clips
    get), {} = the blur of the clips made before the switch «Фон»."""
    if not isinstance(raw, dict):
        return {}
    mode = raw.get("mode")
    if mode not in BG_MODES:
        return {}
    try:
        dim = int(raw.get("dim") or 0)
    except (TypeError, ValueError):
        dim = 0
    out: Dict[str, Any] = {"mode": mode, "dim": dim if dim in BG_DIMS and mode != "none" else 0}
    if mode in ("color", "gradient"):
        out["c1"] = _hex6(raw.get("c1")) or "000000"
    if mode == "gradient":
        out["c2"] = _hex6(raw.get("c2")) or "000000"
    if mode == "image":
        name = str(raw.get("image") or "")
        if not re.fullmatch(r"[0-9a-f]{10}\.(jpg|jpeg|png|webp)", name):
            return {}
        out["image"] = name
    return out


FIT_ZOOM = (0.5, 4.0)


def normalize_fit(raw: Any) -> List[float]:
    """«Весь кадр» hand frame: [dx, dy, zoom]. dx, dy move the picture's centre (fractions of the screen's width and height,
    -1..1), zoom 0.5..4 scales it (1 = the picture as wide as the screen). [] = the default, untouched."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        return []
    try:
        dx, dy, z = (float(v) for v in raw)
    except (TypeError, ValueError):
        return []
    if not all(math.isfinite(v) for v in (dx, dy, z)):
        return []
    dx, dy = round(max(-1.0, min(1.0, dx)), 4), round(max(-1.0, min(1.0, dy)), 4)
    z = round(max(FIT_ZOOM[0], min(FIT_ZOOM[1], z)), 3)
    return [] if abs(dx) < 0.0005 and abs(dy) < 0.0005 and abs(z - 1) < 0.0005 else [dx, dy, z]



# ─── «Обрізка джерела»: the frame is trimmed before any framing mode works on it ─────────────────────────

CROP_MIN = 0.15  # the kept part is at least this share of the frame's width and height


def normalize_crop(raw: Any) -> List[float]:
    """Source crop [x, y, w, h] as fractions of the frame; [] = the whole frame (stored only when used, so untouched
    clips keep their cached renders)."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return []
    try:
        x, y, w, h = (float(v) for v in raw)
    except (TypeError, ValueError):
        return []
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        return []
    w, h = max(CROP_MIN, min(1.0, w)), max(CROP_MIN, min(1.0, h))
    x, y = max(0.0, min(1.0 - w, x)), max(0.0, min(1.0 - h, y))
    x, y, w, h = (round(v, 4) for v in (x, y, w, h))
    return [] if x < 0.003 and y < 0.003 and w > 0.994 and h > 0.994 else [x, y, w, h]


def crop_px(crop: Sequence[float], src_w: int, src_h: int) -> Tuple[int, int, int, int]:
    """The crop in even pixels (x, y, w, h); vertical.js (cropPx) rounds the same way."""
    def two(v: float) -> int:
        return int(math.floor(v / 2 + 0.5)) * 2
    w, h = max(2, min(src_w, two(crop[2] * src_w))), max(2, min(src_h, two(crop[3] * src_h)))
    x, y = max(0, min(src_w - w, two(crop[0] * src_w))), max(0, min(src_h - h, two(crop[1] * src_h)))
    return x, y, w, h


def crop_faces(faces: Dict[str, Any], crop: Sequence[float], src_w: int, src_h: int) -> Dict[str, Any]:
    """Face samples (fractions of the whole frame) moved to the cropped frame; faces whose centre fell outside are dropped."""
    x, y, w, h = crop_px(crop, src_w, src_h)
    fx, fy, fw, fh = x / src_w, y / src_h, w / src_w, h / src_h
    samples = []
    for t, fs in faces.get("samples") or []:
        kept = []
        for f in fs:
            cx, cy = (f[0] - fx) / fw, (f[1] - fy) / fh
            if 0 <= cx <= 1 and 0 <= cy <= 1:
                kept.append([round(cx, 4), round(cy, 4), round(f[2] / fw, 4), round(f[3] / fh, 4), *f[4:]])
        samples.append([t, kept])
    return {**faces, "w": w, "h": h, "samples": samples}


def crop_box(box: Optional[Sequence[float]], crop: Sequence[float], src_w: int, src_h: int) -> Optional[List[float]]:
    """A rectangle [x, y, w, h] of the whole frame as it lies in the cropped frame; None when most of it is cut off."""
    if not box:
        return None
    x, y, w, h = crop_px(crop, src_w, src_h)
    fx, fy, fw, fh = x / src_w, y / src_h, w / src_w, h / src_h
    x0, y0 = max(box[0], fx), max(box[1], fy)
    x1, y1 = min(box[0] + box[2], fx + fw), min(box[1] + box[3], fy + fh)
    if x1 <= x0 or y1 <= y0 or (x1 - x0) * (y1 - y0) < 0.5 * box[2] * box[3]:
        return None
    return [round((x0 - fx) / fw, 4), round((y0 - fy) / fh, 4), round((x1 - x0) / fw, 4), round((y1 - y0) / fh, 4)]


def crop_look(look: Dict[str, Any], crop: Sequence[float], src_w: int, src_h: int) -> Dict[str, Any]:
    """«Стрім»: the look keeps where the game is looked at (game_x, game_y) as fractions of the WHOLE frame; the plan on the
    trimmed frame needs them in the trimmed one (else the game window slides over the webcam). vertical.js lookC is its twin."""
    x, y, w, h = crop_px(crop, src_w, src_h)
    out = dict(look)
    for key, off, size, total in (("game_x", x, w, src_w), ("game_y", y, h, src_h)):
        if out.get(key) is not None:
            out[key] = round(max(0.0, min(1.0, (out[key] * total - off) / size)), 4)
    if out.get("game_box"):
        out["game_box"] = crop_box(out["game_box"], crop, src_w, src_h)
    if out.get("wins"):  # «Моя»: the game's centre, the boxes of the added windows
        wins = out["wins"] = dict(out["wins"])
        if wins.get("game"):
            c = wins["game"]["c"]
            wins["game"] = {**wins["game"], "c": [round(max(0.0, min(1.0, (c[0] * src_w - x) / w)), 4), round(max(0.0, min(1.0, (c[1] * src_h - y) / h)), 4)]}
        cut = [(e, crop_box(e["b"], crop, src_w, src_h)) for e in wins.get("extra") or []]
        wins["extra"] = [{**e, "b": b} if b else {**e, "off": True} for e, b in cut]
    return out


def crop_point(pt: Optional[Sequence[float]], crop: Sequence[float], src_w: int, src_h: int) -> Optional[List[float]]:
    if not pt:
        return None
    x, y, w, h = crop_px(crop, src_w, src_h)
    cx, cy = (pt[0] - x / src_w) / (w / src_w), (pt[1] - y / src_h) / (h / src_h)
    return [round(cx, 4), round(cy, 4)] if 0 <= cx <= 1 and 0 <= cy <= 1 else None


def _bg_file(bg: Dict[str, Any]) -> str:
    """The name of the picture in the render's work folder (see prepare_bg)."""
    return "bg_user" + Path(bg["image"]).suffix if bg.get("mode") == "image" else "bg_gen.png"


def _write_gradient_png(path: Path, c1: str, c2: str, w: int = 288, h: int = 512) -> None:
    """A vertical gradient c1 (top) to c2 (bottom) as a small 9:16 PNG; ffmpeg scales it to fill the screen and cuts what sticks out,
    so a picture of another shape would lose its ends."""
    import struct
    import zlib
    a, b = [int(c1[i:i + 2], 16) for i in (0, 2, 4)], [int(c2[i:i + 2], 16) for i in (0, 2, 4)]
    rows = bytearray()
    for y in range(h):
        u = y / (h - 1)
        rows += b"\x00" + bytes(int(round(a[k] + (b[k] - a[k]) * u)) for k in range(3)) * w

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def prepare_bg(layout: "Layout", work: Path) -> None:
    """Puts the background picture next to the render (the filters read it by its short name)."""
    bg = layout.bg
    if not bg or bg.get("mode") in (None, "blur"):
        return
    if bg["mode"] == "image":
        shutil.copyfile(bg["path"], work / _bg_file(bg))
    else:
        _write_gradient_png(work / _bg_file(bg), bg["c1"], bg.get("c2") or bg["c1"])


BLUR_DOWN = 4  # the blurred background is made at 1/4 size (270×480) and stretched back: same look, ~10× less work


def blurred_fill(brightness: float) -> str:
    """Filter that fills the 9:16 frame with a blurred, darkened copy of its input. Blurring a 270×480 copy
    with a 4× smaller radius looks like boxblur=25:2 at full size (the old way), but costs the CPU far less."""
    w, h = OUT_W // BLUR_DOWN, OUT_H // BLUR_DOWN
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur={25 // BLUR_DOWN}:2,"
            f"eq=brightness={brightness},scale={OUT_W}:{OUT_H}:flags=bicubic")


def _blur_chain(tag: str, bg: Optional[Dict[str, Any]] = None, fit: Optional[Sequence[float]] = None) -> str:
    """The whole frame over a blurred copy of itself (or over the user's background). Unlabelled input and output, 1080×1920."""
    mode = (bg or {}).get("mode", "blur")
    dim = float((bg or {}).get("dim") or 0)
    if mode == "blur":
        back = f"[{tag}bga]{blurred_fill(-0.08)}"
    else:
        # the picture sits on a copy of the clip (so it lasts as long as the clip and keeps its frame times), black underneath.
        # The copy is painted over anyway, so it is made tiny first: stretching every frame of the clip to the whole
        # screen only to paint it black made these backgrounds render twice as long as the blurred one
        back = (f"[{tag}bga]scale=16:16:flags=neighbor,drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill,"
                f"scale={OUT_W}:{OUT_H}:flags=neighbor[{tag}bgz];"
                f"movie={_bg_file(bg)},scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},setsar=1[{tag}bgi];"
                f"[{tag}bgz][{tag}bgi]overlay=0:0")
    if dim:
        # black over the picture: every plane goes to black by the same share (a half-transparent drawbox takes the colour
        # out of yuv420p several times per pixel, and the background came out grey, unlike the preview)
        k = 1 - dim / 100
        mid = "(minval+maxval)/2"
        back += f",lutyuv=y='minval+(val-minval)*{k:.2f}':u='{mid}+(val-{mid})*{k:.2f}':v='{mid}+(val-{mid})*{k:.2f}'"
    dx, dy, z = fit if fit else (0.0, 0.0, 1.0)
    fw = _even(OUT_W * z) if fit else OUT_W
    return (f"split=2[{tag}bga][{tag}fga];"
            f"{back}[{tag}bg];"
            f"[{tag}fga]scale={fw}:-2:flags=lanczos+accurate_rnd[{tag}fg];"
            f"[{tag}bg][{tag}fg]overlay=(W-w)/2+({dx * OUT_W:.1f}):(H-h)/2+({dy * OUT_H:.1f})")


def _part_chain(part: Dict[str, Any], keys: Sequence[Tuple[float, float]], src_w: int, src_h: int,
                lo: float, hi: float, tvar: str, tag: str, bg: Optional[Dict[str, Any]] = None,
                one: Optional[Sequence[float]] = None) -> str:
    """One part of a «mix» plan over [lo, hi] of the timeline, as 1080×1920 (tvar: that timeline's time)."""
    if part["kind"] == "split" and len(part.get("split") or []) == 2:
        return _split_chain(part["split"], src_w, src_h, tag) + ",setsar=1,format=yuv420p"
    if part["kind"] == "blur":
        return _blur_chain(tag, bg) + ",setsar=1,format=yuv420p"
    return (_one_crop(_key_window(keys, lo, hi), src_w, src_h, part.get("one") or one, tvar) + ","
            f"scale={OUT_W}:{OUT_H}:flags=lanczos+accurate_rnd,setsar=1,format=yuv420p")


PART_EDGE = 0.025  # s; see mix_graph


def mix_graph(layout: Layout, src_w: int, src_h: int) -> str:
    """
    A «mix» plan (one person / split screen / whole frame changing along the clip) of a clip without cut pauses (with
    them: segment_frames). Each part gets its own crop over its own frames (trim) and the pieces are joined again
    (concat). Unlabelled input and output, 1080×1920.
    """
    ps = layout.parts

    def chain(p: Dict[str, Any], tag: str) -> str:
        a, b = max(0.0, p["t0"]), p["t1"]
        return _part_chain(p, layout.keyframes, src_w, src_h, a, b, f"clip(t,{a:.3f},{max(a, b - 0.03):.3f})", tag, layout.bg, layout.one)

    if len(ps) == 1:
        return chain(ps[0], "m")
    # a part starts PART_EDGE before its time, like the crop's switch at a cut, so the cut frame itself
    # (whose time may come out a hair late) already gets the new part's framing
    starts = [0.0] + [max(0.0, p["t0"] - PART_EDGE) for p in ps[1:]]
    out = [f"split={len(ps)}" + "".join(f"[mi{j}]" for j in range(len(ps)))]
    for j, p in enumerate(ps):
        rng = (f"start={starts[j]:.3f}" if j else "") + (":" if j and j < len(ps) - 1 else "") + \
              (f"end={starts[j + 1]:.3f}" if j < len(ps) - 1 else "")
        # trim keeps each frame's own time, so the crop follows the real time of every frame; the part's clock is
        # reset only after it (resetting before made the crop run up to a frame late: the new shot showed the old crop)
        out.append(f"[mi{j}]trim={rng},{chain(p, f'm{j}')},setpts=PTS-STARTPTS[mo{j}]")
    return ";".join(out) + ";" + "".join(f"[mo{j}]" for j in range(len(ps))) + f"concat=n={len(ps)}:v=1:a=0"


def _snap_jumps(keys: Sequence[Tuple[float, float]], spans: Sequence[Tuple[float, float]], rate: float) -> List[Tuple[float, float]]:
    """The instant switches of a camera path moved between two frames of a steady rate. There a frame stands up to half a
    frame off its own time, so a switch at the time of a camera cut could come one frame early or late.
    A switch at a join of the pieces (spans) stays: there every piece holds its own framing anyway."""
    out = [tuple(k) for k in keys]
    for i in range(len(out) - 1):
        (t0, x0), (t1, x1) = out[i], out[i + 1]
        cut = t1 + 0.005  # see _track_keyframes: the switch is done 5 ms before the cut
        if t1 - t0 > JUMP_SPAN or abs(x1 - x0) < 1e-9 or not any(lo + 0.5 / rate < cut < hi - 0.5 / rate for lo, hi in spans):
            continue
        edge = frame_edge(cut, rate)
        if i + 2 < len(out):
            edge = min(edge, out[i + 2][0])
        out[i + 1] = (edge, x1)
        out[i] = (max(out[i - 1][0] if i else 0.0, edge - 0.02), x0)
    return out


def frame_edge(t: float, rate: float) -> float:
    """The moment between two frames of a steady rate after which the source frame of time t is shown (fps rounds to the nearest)."""
    return (math.floor(t * rate + 0.5 + 1e-3) - 0.5) / rate


def segment_frames(layout: Layout, segments_rel: Sequence[Tuple[float, float]], src_w: int, src_h: int, fps: str = "30"):
    """
    «Прибрати паузи» + «Авто» framing («track» or «mix»): every kept piece is framed before the pieces are joined.
    The plan is on the cut timeline. Each piece follows the camera only over its own stretch of that timeline and holds
    the edge value in the bit it lends to a crossfade, so a switch at a join never lands on the wrong piece.
    Returns (frame, marks) for pauses.concat_filter: frame(k, at, tag) makes 1080×1920 of piece k's frames around the
    moment at, marks are the moments where the framing changes. fps: the source's frame rate, as for concat_filter.
    """
    num, _, den = fps.partition("/")
    rate = float(num) / float(den or 1)
    spans, pos = [], 0.0
    for a, b in segments_rel:
        spans.append((pos, pos + (b - a)))
        pos += b - a
    parts = layout.parts if layout.kind == "mix" else []
    edges = [frame_edge(p["t0"], rate) for p in parts]
    keys = _snap_jumps(layout.keyframes, spans, rate)

    def frame(k: int, at: float, tag: str) -> str:
        lo, hi = spans[k]
        at = min(max(at, lo), hi - 0.001)
        p = next((p for p, edge in zip(reversed(parts), reversed(edges)) if min(edge, p["t0"]) <= at and p["t0"] < hi - 1e-3),
                 parts[0] if parts else {"kind": "one", "t0": lo, "t1": hi})
        a, b = max(lo, p["t0"]), min(hi, p["t1"])
        return _part_chain(p, keys, src_w, src_h, a, b, f"clip(t,{a:.3f},{max(a, b - 0.03):.3f})", tag, layout.bg, layout.one)
    return frame, edges[1:]


# A still picture is laid over the video in the video's own format. With overlay=format=auto and an RGBA picture ffmpeg
# turned every frame of the video into RGBA and back: a third of the filter time of a clip with an emoji in the title.
STILL_FORMAT = "scale=out_color_matrix=bt709:out_range=tv,format=yuva420p"


def video_filter(layout: Layout, src_w: int, src_h: int, ass_name: Optional[str], fonts_rel: str,
                 framed: bool = False, fx: Optional[Dict[str, Any]] = None,
                 plate_pic: Optional[Dict[str, Any]] = None, emoji: Optional[Dict[str, Any]] = None,
                 chat: Optional[Dict[str, Any]] = None) -> str:
    """chat: {"idx": ffmpeg input, "x", "y", "w": width px or None = as drawn} of the stream chat (chat_plate.frames), under the subtitles.
    emoji: {"t0", "t1", "fade"} of the title's emoji layer (input #1, see emoji_plate); the plate picture is then input #2.
    filter_complex string producing [v] (1080×1920, 30 fps, optional burned subtitles).
    framed: the 9:16 picture of a «track» or «mix» layout is already made, piece by piece (segment_frames)."""
    even = _even
    if framed:
        chain = f"[0:v]setsar=1,fps={OUT_FPS}[base]"
    elif layout.kind == "mix":
        chain = "[0:v]" + mix_graph(layout, src_w, src_h) + f",fps={OUT_FPS}[base]"
    elif layout.kind == "stream":
        import streamer
        chain = streamer.video_filter(layout.stream, src_w, src_h, OUT_FPS)
    elif layout.kind == "blur":
        chain = "[0:v]" + _blur_chain("v", layout.bg, layout.fit) + f",setsar=1,fps={OUT_FPS}[base]"
    elif layout.kind == "split":
        parts = []
        for name, (cx, cy, hf) in zip(("top", "bot"), layout.split):
            ch = even(src_h * hf)
            cwp = even(min(src_w, ch * OUT_W / (OUT_H / 2)))
            ch = even(min(ch, cwp * (OUT_H / 2) / OUT_W))
            x = max(0, min(src_w - cwp, int(cx * src_w - cwp / 2)))
            y = max(0, min(src_h - ch, int(cy * src_h - ch * 0.42)))
            parts.append(f"[{name}in]crop={cwp}:{ch}:{x}:{y},scale={OUT_W}:{OUT_H // 2}:flags=lanczos+accurate_rnd,setsar=1[{name}]")
        chain = "[0:v]split=2[topin][botin];" + ";".join(parts) + f";[top][bot]vstack=2,fps={OUT_FPS}[base]"
    else:
        chain = (
            f"[0:v]{_one_crop(layout.keyframes, src_w, src_h, layout.one)},"
            f"scale={OUT_W}:{OUT_H}:flags=lanczos+accurate_rnd,setsar=1,fps={OUT_FPS}[base]"
        )
    cur = "base"
    effects = fx_graph(fx)
    if effects:
        chain += ";" + effects
        cur = "fxo"
    if chat:
        small = f"scale={chat['w']}:-2:flags=area," if chat.get("w") else ""
        chain += f";[{chat['idx']}:v]format=rgba,{small}{STILL_FORMAT}[cht];[{cur}][cht]overlay={int(chat.get('x') or 0)}:{int(chat['y'])}:format=yuv420:eof_action=repeat[wch]"
        cur = "wch"
    last = "pv" if plate_pic else "v"
    after_ass = "ev" if emoji else last
    if ass_name:
        chain += f";[{cur}]ass={ass_name}:fontsdir={fonts_rel}[{after_ass}]"
    else:
        chain += f";[{cur}]null[{after_ass}]"
    if emoji:
        t0, t1, fade = float(emoji["t0"]), float(emoji["t1"]), float(emoji.get("fade") or 0)
        # the picture is read and converted once; only a fading one needs a stream of frames (loop repeats the ready frame)
        pic = f"[1:v]format=rgba,{STILL_FORMAT}" + (f",loop=loop=-1:size=1,fade=t=out:st={max(0.0, t1 - fade):.3f}:d={fade:.3f}:alpha=1" if fade > 0 else "")
        chain += f";{pic}[emo];[{after_ass}][emo]overlay=0:0:format=yuv420:enable='between(t,{t0:.3f},{t1:.3f})'[{last}]"
    if plate_pic:
        chain += ";" + plate_overlay(plate_pic, "pv", "v", input_idx=2 if emoji else 1)
    return chain



# ─── «Унікалізація»: mirror, 4K HDR, vignette, plate picture ─────────────────

# «Колір»: CapCut-style looks; every preset is (colour balance, eq filter text) for strength k = 0..1
# (same looks as VxColor in frontend/js/vx/fx.js). The balance is {rs, rm, rh, bs, bm, bh} for ffmpeg's colorbalance.
_COLOR_LOOKS = {
    "warm": (lambda k: dict(rs=0.06 * k, rm=0.05 * k, bs=-0.07 * k, bm=-0.05 * k),
             lambda k: f"eq=saturation={1 + 0.12 * k:.3f}"),
    "cold": (lambda k: dict(rs=-0.05 * k, rm=-0.03 * k, bs=0.08 * k, bm=0.05 * k),
             lambda k: f"eq=contrast={1 + 0.04 * k:.3f}:saturation={1 - 0.05 * k:.3f}"),
    "cinema": (lambda k: dict(rs=-0.08 * k, bs=0.1 * k, rh=0.1 * k, bh=-0.08 * k),
               lambda k: f"eq=contrast={1 + 0.1 * k:.3f}:saturation={1 - 0.08 * k:.3f}"),
    "vivid": (lambda k: {}, lambda k: f"eq=saturation={1 + 0.45 * k:.3f}:contrast={1 + 0.08 * k:.3f}"),
}


def _balance_text(b: Dict[str, float]) -> str:
    return ":".join(f"{n}={v:.3f}" for n, v in b.items())


# The text form (ffmpeg's own colorbalance + eq): what the preview matches and what the tests read.
COLOR_PRESETS = {
    name: (lambda k, bal=bal, eqf=eqf: (f"colorbalance={_balance_text(bal(k))}," if bal(k) else "") + eqf(k))
    for name, (bal, eqf) in _COLOR_LOOKS.items()
}


def _balance_graph(b: Dict[str, float], src: str, dst: str) -> str:
    """The same shift as ffmpeg's colorbalance (rs/rm/rh = red, bs/bm/bh = blue in shadows/mids/highlights) done as
    table lookups on the YUV planes. colorbalance weighs the shift by max+min of the pixel's RGB (about twice its
    luma), so the shift depends on luma only: one lut2 per plane, with the luma (halved in size for U, V) as the
    second input. The real colorbalance computes floats on every pixel and cost half of the whole clean render."""
    kr, kb = 0.2126, 0.0722  # BT.709
    g = "clip((y-16)/219,0,1)"
    w_s = f"clip((0.333-2*{g})*4+0.5,0,1)*0.7"
    w_m = f"clip((2*{g}-0.333)*4+0.5,0,1)*clip((1-2*{g}-0.333)*4+0.5,0,1)*0.7"
    w_h = f"clip((2*{g}+0.333-1)*4+0.5,0,1)*0.7"

    def shift(c: str) -> str:
        return (f"({b.get(c + 's', 0.0):.4f}*{w_s}+{b.get(c + 'm', 0.0):.4f}*{w_m}+{b.get(c + 'h', 0.0):.4f}*{w_h})")

    dr, db = shift("r"), shift("b")
    dy = f"({kr}*{dr}+{kb}*{db})*219"
    du = f"({-kr / (2 * (1 - kb)):.5f}*{dr}+0.5*{db})*224"
    dv = f"(0.5*{dr}+{-kb / (2 * (1 - kr)):.5f}*{db})*224"
    return (f"[{src}]format=yuv420p,split=2[{dst}a][{dst}b];"
            f"[{dst}b]extractplanes=y,split=3[{dst}y0][{dst}y1][{dst}y2];"
            f"[{dst}y1]scale=iw/2:ih/2:flags=area[{dst}l1];[{dst}y2]scale=iw/2:ih/2:flags=area[{dst}l2];"
            f"[{dst}y0][{dst}l1][{dst}l2]mergeplanes=map0s=0:map0p=0:map1s=1:map1p=0:map2s=2:map2p=0:format=yuv420p[{dst}ref];"
            f"[{dst}a][{dst}ref]lut2=c0='clip(x+{dy},16,235)':c1='clip(x+{du},16,240)':c2='clip(x+{dv},16,240)'[{dst}]")


# «4K HDR» at 100 %: one wide-radius unsharp mask (same values in the preview, vertical.js, which does it on R, G, B).
# The render does it on Y, U, V and blurs a smaller copy: nearly the same picture, several times faster.
HDR_AMOUNT = 2.1  # result = picture * (1 + amount) - blur * amount
HDR_SIGMA = 12.34  # blur sigma in pixels of the OUT_W-wide frame
HDR_SHRINK = 4  # the blur is computed on a copy this many times smaller

# Vignette as CapCut draws it: a black layer whose alpha (0..255, at 100 %) depends on the distance from the centre,
# r = 1 at the middle of every edge and 1.414 in the corners. Same points in the preview (VIG_CURVE in vertical.js).
VIG_CURVE = ((0.56, 0), (0.65, 11.5), (0.75, 27.1), (0.85, 47.2), (0.95, 72.5), (1.05, 99.3), (1.15, 125.9),
             (1.25, 155.3), (1.35, 186.7), (1.414, 203.3))


def _vignette_alpha(strength: float) -> str:
    """geq expression for VIG_CURVE at strength 0..1: straight lines between the points, as a sum of bends."""
    bends, prev = [], 0.0
    for (r0, a0), (r1, a1) in zip(VIG_CURVE, VIG_CURVE[1:]):
        slope = (a1 - a0) / (r1 - r0)
        bends.append(f"{slope - prev:+.2f}*max(ld(0)-{r0},0)")
        prev = slope
    return f"st(0,hypot((X+0.5)/W*2-1,(Y+0.5)/H*2-1));{strength:.3f}*({''.join(bends)})"


def fx_graph(fx: Optional[Dict[str, Any]], src: str = "base", dst: str = "fxo") -> str:
    """Filter graph piece from [src] to [dst] for the «Унікалізація» effects ("" when nothing is on).
    Order: mirror → 4K HDR (wide-radius sharpening) → colour look → grain → vignette."""
    fx = fx or {}
    parts: List[str] = []
    cur = src
    count = [0]

    def nxt() -> str:
        count[0] += 1
        return f"fx{count[0]}"

    def simple(f: str) -> None:
        nonlocal cur
        out = nxt()
        parts.append(f"[{cur}]{f}[{out}]")
        cur = out

    if fx.get("mirror"):
        simple("hflip")
    h = fx.get("hdr") or {}
    if h.get("on"):
        # one «Різкість» slider 0..100 drives both the strength and the radius
        t = max(0.0, min(100.0, float(h.get("sharp", 0)))) / 100
        if t > 0:
            pic, copy, blurred = nxt(), nxt(), nxt()
            sigma = HDR_SIGMA * t / HDR_SHRINK
            parts.append(f"[{cur}]format=yuv420p,split=2[{pic}][{copy}]")
            # the colour planes are half the size of the luma plane, so they get half the sigma
            parts.append(f"[{copy}]scale=iw/{HDR_SHRINK}:ih/{HDR_SHRINK}:flags=area,"
                         f"gblur=sigma={sigma:.3f}:steps=3:planes=1,gblur=sigma={sigma / 2:.3f}:steps=3:planes=6,"
                         f"scale=iw*{HDR_SHRINK}:ih*{HDR_SHRINK}:flags=bilinear[{blurred}]")
            amount = HDR_AMOUNT * t
            mix = f"x*{1 + amount:.3f}-y*{amount:.3f}"
            out = nxt()
            # limits of video-range Y (16..235) and U, V (16..240)
            parts.append(f"[{pic}][{blurred}]lut2=c0='clip({mix},16,235)':c1='clip({mix},16,240)':c2='clip({mix},16,240)'[{out}]")
            cur = out
    c = fx.get("color") or {}
    if c.get("on") and c.get("preset") in COLOR_PRESETS:
        k = max(0.0, min(100.0, float((c.get("powers") or {}).get(c["preset"], 60)))) / 100
        if k > 0:
            bal_f, eq_f = _COLOR_LOOKS[c["preset"]]
            bal = bal_f(k)
            if bal:
                out = nxt()
                parts.append(_balance_graph(bal, cur, out))
                cur = out
            simple(eq_f(k))
    gr = fx.get("grain") or {}
    if gr.get("on") and float(gr.get("power", 0)) > 0:
        # temporal luma+chroma noise, like film grain; 100 % = alls 40
        simple(f"noise=alls={max(0.0, min(100.0, float(gr['power']))) * 0.4:.1f}:allf=t")
    g = fx.get("vig") or {}
    if g.get("on"):
        k = max(0.0, min(100.0, float(g.get("strength", 100)))) / 100
        if k > 0:
            # the layer is computed for one frame only; overlay repeats it for the whole clip
            layer, out = nxt(), nxt()
            parts.append(f"color=c=black:s={OUT_W}x{OUT_H}:r={OUT_FPS}:d={1 / OUT_FPS:.6f},format=yuva420p,"
                         f"geq=lum=16:cb=128:cr=128:a='{_vignette_alpha(k)}'[{layer}]")
            parts.append(f"[{cur}][{layer}]overlay=0:0:format=yuv420[{out}]")
            cur = out
    if not parts:
        return ""
    parts[-1] = parts[-1].rsplit("[", 1)[0] + f"[{dst}]"
    return ";".join(parts)


def plate_overlay(plate: Dict[str, Any], src: str, dst: str, input_idx: int = 1) -> str:
    """[src] + the plate picture (input #input_idx) → [dst]; chroma key for a green background."""
    w = int(OUT_W * (0.2 + max(0.0, min(100.0, float(plate.get("size", 55)))) / 100 * 0.8)) // 2 * 2
    pic = f"[{input_idx}:v]format=rgba"
    if plate.get("key"):
        sim = 0.06 + max(0.0, min(100.0, float(plate.get("keysens", 40)))) / 100 * 0.34
        pic += f",chromakey=0x00FF00:{sim:.3f}:0.08"
    pic += f",scale={w}:-2:flags=lanczos+accurate_rnd,setsar=1,{STILL_FORMAT}[pl]"
    x = max(0.0, min(100.0, float(plate.get("x", 50)))) / 100
    y = max(0.0, min(100.0, float(plate.get("y", 72)))) / 100
    en = "" if plate.get("all", True) else f":enable='between(t,{plate['start']:.3f},{plate['end']:.3f})'"
    return (f"{pic};[{src}][pl]overlay=x='max(0,min(W-w,{x:.4f}*W-w/2))':y='max(0,min(H-h,{y:.4f}*H-h/2))'"
            f":format=yuv420{en}[{dst}]")

# ─── 3. Rendering ─────────────────────────────────────────────────────────────

VIDEO_MAXRATE = "10M"  # a vertical clip for phones: 1080x1920 needs no more, and grain/sharpening can make x264 spend 25+ Mbit/s


def _encoders(has_nvenc: bool) -> List[List[str]]:
    cap = ["-maxrate", VIDEO_MAXRATE, "-bufsize", "20M"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", *cap, "-pix_fmt", "yuv420p", "-profile:v", "high"]
    if has_nvenc:
        nv = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "22", "-b:v", "8M", *cap, "-pix_fmt", "yuv420p", "-profile:v", "high"]
        return [nv, x264]
    return [x264]


SEAM_MARGIN = 0.6  # s of the real video kept on both sides of a glued clip's seam (the smooth joins borrow a little)


def seam_read_plan(dur: float, seams_rel: Sequence[Tuple[float, float]]) -> Tuple[List[Tuple[float, float]], List[float]]:
    """A glued clip spans the video between its pieces, minutes of 4K that are cut out anyway. Returns the stretches
    (clip-relative) that are really read and the length of the filler that stands in for each skipped middle
    (len(gaps) == len(stretches) - 1), so the clip's own timeline stays the same."""
    stretches: List[Tuple[float, float]] = []
    gaps: List[float] = []
    cur = 0.0
    for x, y in sorted(seams_rel):
        if y - x <= 2 * SEAM_MARGIN + 0.5:
            continue  # too short to skip anything
        # whole seconds for every stretch and filler: the joined filler is made of 1-fps frames, so its length
        # must be whole seconds or everything after it slides by the rest of a frame
        b = min(dur, cur + math.ceil(x + SEAM_MARGIN - cur))
        stretches.append((cur, b))
        gap = max(0, math.floor(y - SEAM_MARGIN - b))
        cur = b + gap
        gaps.append(float(gap))
    stretches.append((cur, dur))
    return stretches, gaps


def seam_prefix(stretches: Sequence[Tuple[float, float]], gaps: Sequence[float], src_w: int, src_h: int, audio: bool,
                fps: str = "30", idx: Optional[Sequence[int]] = None, steady: str = "") -> str:
    """filter_complex head: input idx[k] (default k) is stretch k; the joined [sv] (+ [sa]) is the whole span again, the skipped middles
    replaced by cheap black / silence of the same length, so every later time (layout, subtitles, cuts) still fits."""
    n = len(stretches)
    parts, vin, ain = [], [], []
    idx = list(idx) if idx else list(range(n))
    for k in range(n):
        parts.append(f"[{idx[k]}:v]{steady + ',' if steady else ''}setsar=1,format=yuv420p[sv{k}]")
        vin.append(f"[sv{k}]")
        if audio:
            parts.append(f"[{idx[k]}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[sa{k}]")
            ain.append(f"[sa{k}]")
        if k < n - 1:
            g = max(0.05, gaps[k])
            parts.append(f"color=c=black:s={src_w}x{src_h}:r=1:d={g:.3f},format=yuv420p,setsar=1[sf{k}]")
            vin.append(f"[sf{k}]")
            if audio:
                parts.append(f"anullsrc=r=48000:cl=stereo:d={g:.3f},aformat=sample_fmts=fltp[sg{k}]")
                ain.append(f"[sg{k}]")
    parts.append("".join(vin) + f"concat=n={len(vin)}:v=1:a=0,fps={fps}[sv]")  # a steady rate: the smooth joins (xfade) refuse a variable one
    if audio:
        parts.append("".join(ain) + f"concat=n={len(ain)}:v=0:a=1[sa]")
    return ";".join(parts) + ";"


ENTRY_MARGIN = 1.0  # source pixels per shown pixel kept when a 4K picture is scaled down at the entrance


def blur_entry_size(layout: "Layout", src_w: int, src_h: int, crop: Optional[Sequence[float]] = None) -> Optional[Tuple[int, int]]:
    """For a «Весь кадр» layout: the (even) size the whole source frame can be scaled to before anything else, so that
    the picture (OUT_W × the hand zoom wide, from the cropped part of the source) is still shown at full sharpness.
    None when that saves little (source already small) or the layout cuts the source into smaller windows."""
    if layout.kind != "blur" or src_w < 2000:
        return None
    fit_w = _even(OUT_W * (layout.fit[2] if layout.fit else 1.0))
    crop_w = crop_px(crop, src_w, src_h)[2] if crop else src_w
    f = fit_w * ENTRY_MARGIN / crop_w
    if f > 0.85:
        return None
    w = max(2, int(round(src_w * f / 2)) * 2)  # nearest even: the picture keeps its height to the pixel (ffmpeg's -2 rounds so too)
    h = max(2, int(round(src_h * f / 2)) * 2)
    return (w, h) if w >= 2 and h >= 2 else None


def render_vertical(
    source: str,
    start: float,
    end: float,
    output_path: str,
    layout: Layout,
    ass_text: Optional[str],
    has_nvenc: bool = False,
    timeout: int = 900,
    cuts_rel: Optional[Sequence[Tuple[float, float]]] = None,
    fx: Optional[Dict[str, Any]] = None,
    plate_pic: Optional[Dict[str, Any]] = None,
    mute_filter: str = "",
    music: Optional[Dict[str, Any]] = None,
    crop: Optional[Sequence[float]] = None,
    seams_rel: Optional[Sequence[Tuple[float, float]]] = None,
    task: Any = None,
    job: Any = None,
    chat: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Renders one vertical clip. chat: the stream chat on the finished clip's timeline (see chat_plate.frames). task: the backend.activity.Task that shows the percent (ffmpeg writes it to a file). seams_rel: the clip-relative gaps of a glued clip (already in cuts_rel): the video inside them is not decoded. crop: «Обрізка джерела» (normalize_crop): the frame is trimmed first and the layout,
    planned on the trimmed frame, works on the rest. music: «Музика» settings (music.normalize) plus "path" of the track, mixed under the speech. mute_filter: ffmpeg audio filter that silences swear words (finished-clip timeline). fx: «Унікалізація» effects (see fx_graph); plate_pic: {"path", ...plate_overlay fields}. Writes to a temp file and renames, so a half-written file is never served.
    cuts_rel: clip-relative pauses to take out («Прибрати паузи»); layout and subtitles must already be
    on the cut timeline (see pauses.map_time).
    """
    src_w, src_h = probe_size(source)
    full_w, full_h = src_w, src_h
    # a «Весь кадр» picture needs only as many pixels as it is shown with: a 4K source is scaled down where it enters
    # the graph (on the GPU) and everything after works on that smaller picture
    entry = None if (cuts_rel and seams_rel and len(seam_read_plan(max(0.5, end - start), seams_rel)[0]) > 1) \
        else blur_entry_size(layout, src_w, src_h, crop)
    if entry:
        src_w, src_h = entry
        full_w, full_h = entry
    pre = ""
    if crop:
        cx, cy, src_w, src_h = crop_px(crop, src_w, src_h)
        pre = f"[0:v]crop={src_w}:{src_h}:{cx}:{cy}[cin];"
    work = RENDER_TMP / uuid.uuid4().hex[:10]
    work.mkdir(parents=True, exist_ok=True)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f"tmp_{uuid.uuid4().hex[:6]}_{out.name}")
    try:
        ass_name = None
        emoji_pic = None
        if ass_text:
            (work / "subs.ass").write_text(ass_text, encoding="utf-8")
            ass_name = "subs.ass"
            spec = emoji_plate.decode(ass_text)
            if spec.get("items") and emoji_plate.compose(spec["items"], work / "emoji.png"):
                emoji_pic = {"t0": spec["t0"], "t1": spec["t1"], "fade": spec.get("fade", 0)}
            spec = emoji_plate.decode(ass_text, "Plate")  # emoji of a text plate: a whole-frame picture in the place of the plate's own one
            if not plate_pic and spec.get("items") and emoji_plate.compose(spec["items"], work / "plate_emoji.png"):
                plate_pic = {"path": str(work / "plate_emoji.png"), "size": 100, "x": 50, "y": 50, "all": False,
                             "start": spec["t0"], "end": spec["t1"]}
        fonts_rel = os.path.relpath(FONTS_DIR, work).replace("\\", "/")
        prepare_bg(layout, work)
        dur = max(0.5, end - start)
        chat_pic = None
        if chat:
            import chat_plate
            chat_pic = chat_plate.frames(chat, max(0.5, dur - sum(b - a for a, b in cuts_rel or [])), work)
            if chat_pic:  # its input goes after the emoji, the plate and the music
                chat_pic["idx"] = 1 + int(bool(emoji_pic)) + int(bool(plate_pic)) + int(bool(music))
        fc = video_filter(layout, src_w, src_h, ass_name, fonts_rel, fx=fx, plate_pic=plate_pic, emoji=emoji_pic, chat=chat_pic)
        amap = ["-map", "0:a?"]
        filters = [fc]
        final_dur = dur
        import pauses
        has_source_audio = bool(music) and pauses.has_audio(source)
        if cuts_rel:
            audio = pauses.has_audio(source)
            segs = pauses.relative(pauses.kept_segments(0.0, dur, cuts_rel), 0.0)
            final_dur = max(0.5, sum(b - a for a, b in segs))
            frame, marks = None, []
            fps = pauses.source_fps(source)
            if layout.kind in ("track", "mix"):
                # crop each piece before joining: the camera stays in step with the jump cuts
                frame, marks = segment_frames(layout, segs, src_w, src_h, fps)
                fc = video_filter(layout, src_w, src_h, ass_name, fonts_rel, framed=True, fx=fx, plate_pic=plate_pic, emoji=emoji_pic, chat=chat_pic)
            # smooth joins first, the plain jump if this ffmpeg refuses them
            filters = list(dict.fromkeys(pauses.concat_filter(segs, audio, smooth=s, frame=frame, marks=marks, fps=fps) + ";"
                                         + fc.replace("[0:v]", "[cv]") for s in (pauses.SMOOTH, 0)))
            amap = ["-map", "[ca]"] if audio else []
        if pre:
            filters = [pre + f.replace("[0:v]", "[cin]") for f in filters]
        stretches = [(0.0, dur)]
        if cuts_rel and seams_rel:
            stretches, gaps = seam_read_plan(dur, seams_rel)
        glued = len(stretches) > 1
        steady = pauses.steady_filter(source, start, dur)
        if glued:
            # the picture / plate / music inputs keep the numbers video_filter gives them (1, 2, ...): the stretches after
            # the first one come after them
            n_extra = int(bool(emoji_pic)) + int(bool(plate_pic)) + int(bool(music)) + int(bool(chat_pic))
            head = seam_prefix(stretches, gaps, full_w, full_h, audio, pauses.source_fps(source),
                               [0] + [n_extra + k for k in range(1, len(stretches))], steady)
            filters = [head + f.replace("[0:v]", "[sv]").replace("[0:a]", "[sa]") for f in filters]
        else:
            filters = [pauses.on_grid(f, steady) for f in filters]
        a_in = "[sa]" if glued else "[0:a]"
        last_err = ""
        progress = task.watch_ffmpeg((work / "progress.txt").resolve(), final_dur) if task is not None else []
        for fc, enc in ((f, e) for f in filters for e in _encoders(has_nvenc)):
            amap_now, af = list(amap), []
            if mute_filter and amap_now:
                if amap_now[-1] == "[ca]":
                    fc += f";[ca]{mute_filter}[cam]"
                    amap_now = ["-map", "[cam]"]
                else:
                    af = ["-af", mute_filter]
            extra: List[str] = []
            if emoji_pic:
                extra += ["-framerate", str(OUT_FPS), "-i", str((work / "emoji.png").resolve())]
            if plate_pic:
                pp = os.path.abspath(plate_pic["path"])
                is_video = Path(pp).suffix.lower() in (".mp4", ".mov", ".webm", ".m4v", ".gif")
                extra += ["-stream_loop", "-1", "-i", pp] if is_video else ["-i", pp]  # overlay keeps showing a still
            if music:
                # the track mixed under the speech (the swear-word mute stays on the speech only)
                speech = None
                if amap_now and amap_now[-1] in ("[ca]", "[cam]"):
                    speech = amap_now[-1]
                elif amap_now and has_source_audio:
                    fc += f";{a_in}{mute_filter or 'anull'}[spm]"
                    speech = "[spm]"
                m_idx = 1 + (1 if plate_pic else 0) + (1 if emoji_pic else 0)
                fc += ";" + music_mod.graph(music, m_idx, final_dur, speech)
                extra += music_mod.input_args(music, Path(music["path"]))
                amap_now, af = ["-map", "[aout]"], []
            if chat_pic:
                extra += ["-f", "concat", "-safe", "0", "-i", str((work / chat_pic["list"]).resolve())]
            def inputs(hw, extra):
                if not glued:
                    return [*hw, "-ss", f"{start:.3f}", "-t", f"{dur + pauses.READ_MARGIN:.3f}", "-i", os.path.abspath(source), *extra]
                piece = lambda a, b: (*hw, "-ss", f"{start + a:.3f}", "-t", f"{b - a:.3f}", "-i", os.path.abspath(source))
                return [*piece(*stretches[0]), *extra, *[x for a, b in stretches[1:] for x in piece(a, b)]]
            # frames stay on the GPU until the whole graph needs them (a glued clip reads several inputs: the old way)
            cmd = lambda hw, fc=fc, extra=extra, amap_now=amap_now, af=af, enc=enc: [
                "ffmpeg", "-y", "-v", "error", *progress, *inputs(hw, extra), "-t", f"{final_dur:.3f}",
                "-filter_complex", fc if glued else frames_to_cpu(hw, fc, entry), "-map", "[v]", *amap_now, *af, *enc,
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", *clean_metadata_args(), str(tmp_out.resolve())]
            proc = run_decoding(cmd, timeout=timeout, source=source, gpu_scale=not glued, job=job, cwd=str(work), text=True, encoding="utf-8", errors="replace")
            if proc.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 1000:
                os.replace(tmp_out, out)
                return str(out)
            last_err = (proc.stderr or "")[-600:]
            log.warning(f"Vertical render with {enc[1]} failed: {last_err}")
        raise RuntimeError("Не вдалося зібрати вертикальне відео: " + last_err.strip()[-300:])
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass


# ─── Options / cache keys ─────────────────────────────────────────────────────

DEFAULT_OPTS: Dict[str, Any] = {"style": DEFAULT_STYLE, "frame": "auto", "pos": None, "hook": False, "edits": {},
                                "size": 1.0, "color": None, "text": None,
                                "hook_text": None, "hook_style": "white", "hook_size": 1.0, "hook_full": False,
                                "round": False, "stroke": None, "hook_round": False, "hook_stroke": None, "hook_pos": None,
                                "stream_look": None, "stream_cam": None, "focus": [], "fx": None}
# The look a named template carries («Подкаст», «Стрім»). Per-clip things (word edits, the title text) stay with the clip.
TEMPLATE_FIELDS = ("style", "frame", "pos", "hook", "size", "color", "text", "hook_style", "hook_size", "hook_full",
                   "round", "stroke", "hook_round", "hook_stroke", "hook_pos", "fx")


def frame_group(frame: Any) -> str:
    """The framing family a template belongs to: «auto» (Авто), «blur» (Весь кадр) or «stream» (Стрім)."""
    return "stream" if frame == "stream" else "blur" if frame in ("blur", "center") else "auto"


def template_mode(saved: Optional[Dict[str, Any]]) -> str:
    """Framing family of a SAVED template. Templates saved before «mode» existed: by their frame; none = saved on a stream."""
    saved = saved or {}
    if saved.get("mode") in ("auto", "blur", "stream"):
        return saved["mode"]
    return frame_group(saved["frame"]) if "frame" in saved else "stream"


def template_of(opts: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Only the template part of clip options, cleaned."""
    clean = normalize_opts(opts)
    tpl = {k: clean[k] for k in TEMPLATE_FIELDS}
    tpl["mode"] = frame_group(clean["frame"])  # a template is offered only for clips in the same framing family
    tpl.update({k: clean[k] for k in ("font", "hook_font", "music", "caps", "ital", "under", "light", "hook_caps", "hook_ital", "hook_under", "hook_light", "hook_sec", "preset", "hook_preset", "hook_lh", "hook_color", "hook_fg", "plate_bg", "hook_plate") if k in clean})  # only when a font was picked or music set
    tpl["fx"] = {**tpl["fx"], "plate": None}  # the plate (its phrase, its picture) belongs to one clip, not to a look
    if tpl["frame"] == "stream":
        del tpl["frame"]  # «Стрім» belongs to the video (its webcam frame), not to a look shared with podcasts
    return tpl


def apply_template(opts: Optional[Dict[str, Any]], template: Dict[str, Any], frame: Optional[str] = None) -> Dict[str, Any]:
    """Clip options with the template's look put over them (word edits and the title text kept).
    The framing is never changed by a template; `frame` is the clip's current one when the clip has no saved options yet."""
    merged = dict(normalize_opts(opts))
    if frame in FRAME_MODES and not (opts or {}).get("frame"):
        merged["frame"] = frame
        if frame == "blur":
            merged.setdefault("bg", {"mode": "none", "dim": 0})  # as the phone shows it for a clip nobody touched
    look = template_of(template)
    look.pop("mode", None)
    if not isinstance((template or {}).get("fx"), dict):
        look.pop("fx", None)  # a template saved before «Унікалізація» keeps the clip's own effects
    else:
        look["fx"] = {**look["fx"], "plate": merged.get("fx", {}).get("plate")}
    look.pop("frame", None)  # the framing (Авто / Весь кадр / Стрім) always stays the clip's own
    for k in ("font", "hook_font", "caps", "ital", "under", "light", "hook_caps", "hook_ital", "hook_under", "hook_light", "hook_sec", "preset", "hook_preset", "hook_lh", "hook_color", "hook_fg", "plate_bg", "hook_plate"):
        merged.pop(k, None)  # a template without a font puts the style's own back
    merged.update(look)
    return normalize_opts(merged)


# Colour presets offered in the editor (RGB hex). None = the style's own colour.
_HEX6 = re.compile(r"^[0-9A-F]{6}$")


def _hex(v: Any) -> Optional[str]:
    """'#ff4d4d' → 'FF4D4D'; anything that is not a six-digit hex colour → None."""
    s = str(v or "").strip().lstrip("#").upper()
    return s if _HEX6.match(s) else None


ACCENT_COLORS = ("FFE14D", "7CFF4F", "FF4D4D", "4DC3FF", "FF5EC4", "E6C068", "FF9F1C", "3FA0FF", "D4FF00", "FF2D6F")  # as the editor offers them
HOOK_LETTER_COLORS = ("FFFFFF", "111111") + ACCENT_COLORS  # the title has its own letter and accent colours
TEXT_COLORS = ("FFFFFF", "FFE14D", "FFF8EC")
HOOK_STYLES = ("white", "black", "accent", "outline", "duo")  # duo: first line in the accent colour, the rest white, no plate
STROKE_COLORS = ("000000", "FFFFFF")


PLATE_COLORS = ("6A1FD0", "E6C068", "FFFFFF", "111111", "DD3333")
LIGHT_PLATES = ("FFFFFF", "E6C068")
PLATE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".webm")
HDR_KEYS = ("sharp",)
HDR_DEFAULTS = {"sharp": 30}


def _pct(v: Any, default: float, lo: float = 0.0, hi: float = 100.0) -> float:
    try:
        return round(max(lo, min(hi, float(v))), 1)
    except (TypeError, ValueError):
        return default


def normalize_fx(raw: Any) -> Dict[str, Any]:
    """Cleans the «Унікалізація» settings. Mirror is on by default; HDR, vignette and plate are off until switched on."""
    raw = raw if isinstance(raw, dict) else {}
    h = raw.get("hdr") if isinstance(raw.get("hdr"), dict) else {}
    g = raw.get("vig") if isinstance(raw.get("vig"), dict) else {}
    co = raw.get("color") if isinstance(raw.get("color"), dict) else {}
    gr = raw.get("grain") if isinstance(raw.get("grain"), dict) else {}
    pl = raw.get("plate") if isinstance(raw.get("plate"), dict) else None
    out: Dict[str, Any] = {
        "mirror": bool(raw.get("mirror", True)),
        "hdr": {"on": bool(h.get("on", False)), **{k: _pct(h.get(k, HDR_DEFAULTS[k]), HDR_DEFAULTS[k]) for k in HDR_KEYS}},
        # «strength» replaced the old «power» + «size»: those meant a different vignette and are dropped
        "vig": {"on": bool(g.get("on", False)), "strength": _pct(g.get("strength", 100), 100)},
        "color": {"on": bool(co.get("on", False)), "preset": co.get("preset") if co.get("preset") in COLOR_PRESETS else "warm",
                  "powers": {k: _pct((co.get("powers") if isinstance(co.get("powers"), dict) else {}).get(k, 60), 60) for k in COLOR_PRESETS}},
        "grain": {"on": bool(gr.get("on", False)), "power": _pct(gr.get("power", 25), 25)},
        "plate": None,
    }
    if pl is not None:
        text = pl.get("text")
        color = str(pl.get("color") or "").upper().lstrip("#")
        img = str(pl.get("img") or "")
        a, b = _pct(pl.get("from", 0), 0, 0, 36000), _pct(pl.get("to", 3), 3, 0, 36000)
        out["plate"] = {
            "on": bool(pl.get("on", False)),
            "text": str(text).strip()[:120] if isinstance(text, str) and text.strip() else None,
            "color": color if color in PLATE_COLORS else PLATE_COLORS[0],
            "size": _pct(pl.get("size", 55), 55), "round": _pct(pl.get("round", 70), 70),
            "x": _pct(pl.get("x", 50), 50), "y": _pct(pl.get("y", 72), 72),
            "all": bool(pl.get("all", True)), "from": min(a, b), "to": max(a, b, min(a, b) + 0.5),
            "img": img if re.fullmatch(r"[\w.\-]{1,80}", img) and Path(img).suffix.lower() in PLATE_EXTS else None,
            "key": bool(pl.get("key", False)), "keysens": _pct(pl.get("keysens", 40), 40),
        }
    return out



def normalize_chat(raw: Any) -> Optional[Dict[str, Any]]:
    """«Стрім» → «Чат»: {"mode": strip | replies | pic (a piece of the picture), "src": "pic" (the messages were read from the
    picture; missing = from the recording by its link), "x", "y": left and top in % (missing = by itself), "picks": ids of the replies the
    author ticked (missing = the studio's own choice), "size": width in % (missing = as designed); for «Як у відео» "all": True = also where it
    cannot be read; "off": True = kept but hidden}; None = no chat."""
    if not isinstance(raw, dict) or raw.get("mode") not in ("strip", "replies", "pic"):
        return None
    o: Dict[str, Any] = {"mode": raw["mode"]}
    if raw.get("off") is True:
        o["off"] = True
    if raw.get("src") == "pic":
        o["src"] = "pic"
    if o["mode"] == "pic" and raw.get("all") is True:
        o["all"] = True

    def num(k: str) -> bool:
        return isinstance(raw.get(k), (int, float)) and not isinstance(raw.get(k), bool) and math.isfinite(raw[k])
    if num("size"):
        o["size"] = int(min(100, max(40, raw["size"])))
    for k, top in (("x", 60.0), ("y", 90.0)):
        if num(k):
            o[k] = round(min(top, max(0.0, float(raw[k]))), 1)
    if isinstance(raw.get("picks"), list):
        o["picks"] = [p for p in raw["picks"][:60] if isinstance(p, str) and 0 < len(p) <= 120]
    return o


def normalize_opts(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Cleans user-provided vertical options (unknown values fall back to defaults)."""
    o = dict(DEFAULT_OPTS)
    raw = raw or {}
    style = raw.get("style", o["style"])
    o["style"] = style if style in CAPTION_STYLES or style == "none" else DEFAULT_STYLE
    frame = raw.get("frame", o["frame"])
    o["frame"] = frame if frame in FRAME_MODES else "auto"
    pos = raw.get("pos")
    pos_max = SAFE_POS_MAX if raw.get("safe") in SAFE_ZONES else 85.0  # lower only under a picked safe zone, so other renders keep their cache
    try:
        o["pos"] = None if pos in (None, "") else max(20.0, min(pos_max, float(pos)))
    except (TypeError, ValueError):
        o["pos"] = None
    o["hook"] = bool(raw.get("hook", False))
    if isinstance(raw.get("stream_look"), dict):  # «Стрім»: this clip's own look instead of the video's
        import streamer
        o["stream_look"] = streamer.clean_look(raw["stream_look"])
    if raw.get("stream_cam") is False:  # «Стрім»: this clip has no webcam frame (the video's one is not used)
        o["stream_cam"] = False
    elif isinstance(raw.get("stream_cam"), (list, tuple)):  # …or its own webcam frame instead of the video's
        import streamer
        o["stream_cam"] = streamer.clean_cam(raw["stream_cam"])

    def num(key: str, lo: float, hi: float) -> float:
        try:
            return round(max(lo, min(hi, float(raw.get(key, 1.0)))), 2)
        except (TypeError, ValueError):
            return 1.0
    o["size"] = num("size", 0.1, 1.6)
    o["hook_size"] = num("hook_size", 0.6, 3.0)
    o["color"] = _hex(raw.get("color"))  # any colour from the picker, not only the old swatches
    o["text"] = _hex(raw.get("text"))
    ht = raw.get("hook_text")
    o["hook_text"] = str(ht).strip()[:120] if isinstance(ht, str) and ht.strip() else None
    for k in ("font", "hook_font"):  # stored only when picked, so untouched clips keep their cached renders
        if raw.get(k) in FONT_CHOICES:
            o[k] = raw[k]
    for k in ("preset", "hook_preset"):
        if raw.get(k) in PRESETS:
            o[k] = raw[k]
    if raw.get("hook_caps") in ("up", "low", "cap"):
        o["hook_caps"] = raw["hook_caps"]
    for k in ("hook_ital", "hook_under", "hook_light"):
        if raw.get(k) is True:
            o[k] = True
    if raw.get("caps") in ("up", "low", "cap"):  # letter case / slant / underline: stored only when picked (cached renders stay)
        o["caps"] = raw["caps"]
    for k in ("ital", "under", "light"):
        if raw.get(k) is True:
            o[k] = True
    o["hook_style"] = raw.get("hook_style") if raw.get("hook_style") in HOOK_STYLES else "white"
    o["hook_full"] = bool(raw.get("hook_full", False))
    if raw.get("hook_sec") in (5, 5.0, "5"):
        o["hook_sec"] = 5  # only «Перші 5 с» is stored; 3 s and the whole clip leave no key, so old clips and cached renders stay as they were
    o["round"] = bool(raw.get("round", False))
    hp = raw.get("hook_pos")
    try:
        o["hook_pos"] = None if hp in (None, "") else round(max(3.0, min(80.0, float(hp))), 1)
    except (TypeError, ValueError):
        o["hook_pos"] = None
    o["hook_round"] = bool(raw.get("hook_round", False))
    for k in ("hook_color", "hook_fg", "plate_bg", "hook_plate"):  # stored only when picked (cached renders stay)
        v = _hex(raw.get(k))
        if v:
            o[k] = v
    try:  # stored only when moved, so untouched clips keep their cached renders
        lh = float(raw.get("hook_lh"))
        if abs(lh - 1.0) > 0.01:
            o["hook_lh"] = round(max(0.6, min(1.8, lh)), 2)
    except (TypeError, ValueError):
        pass
    # the plate/letter edge has no control any more (the «Обведення» rows were removed), so an old saved edge is dropped:
    # nobody could see where it came from or switch it off
    for k in ("stroke", "hook_stroke"):
        o[k] = None
    # «Кого показувати» in «Авто»: [[t, who], ...], clip seconds, each from t until the next one
    focus: Dict[float, str] = {}
    for item in (raw.get("focus") if isinstance(raw.get("focus"), list) else [])[:50]:
        try:
            t, who = round(max(0.0, min(36000.0, float(item[0]))), 1), str(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if who in FOCUS_CHOICES:
            focus[t] = who
    o["focus"] = [[t, focus[t]] for t in sorted(focus)]
    if raw.get("safe") in SAFE_ZONES:  # stored only when picked (cached renders stay)
        o["safe"] = raw["safe"]
    else:
        o.pop("safe", None)
    # hand work is stored only when used, so clips nobody touched keep their cached renders
    halves = normalize_halves(raw.get("halves"))
    if halves:
        o["halves"] = halves
    if raw.get("swap") is True:  # «Поміняти місцями»: the right person on top wherever the screen is split
        o["swap"] = True
    else:
        o.pop("swap", None)
    if raw.get("solo") is True:  # «Авто»: «Не ділити екран на двох»
        o["solo"] = True
    else:
        o.pop("solo", None)
    seg_frames = normalize_seg_frames(raw.get("seg_frames"))
    if seg_frames:
        o["seg_frames"] = seg_frames
    bg = normalize_bg(raw.get("bg"))
    if bg:
        o["bg"] = bg
    fit = normalize_fit(raw.get("fit"))
    if fit:
        o["fit"] = fit
    crop = normalize_crop(raw.get("crop"))
    if crop:
        o["crop"] = crop
    chat = normalize_chat(raw.get("chat"))
    if chat:
        o["chat"] = chat
    mus = music_mod.normalize(raw.get("music"))
    if mus:
        o["music"] = mus
    o["fx"] = normalize_fx(raw.get("fx"))
    edits = raw.get("edits") or {}
    clean: Dict[str, Dict[str, Any]] = {}
    if isinstance(edits, dict):
        for k, v in list(edits.items())[:2000]:
            if not re.fullmatch(r"\d+\.\d{2}", str(k)) or not isinstance(v, dict):
                continue
            e: Dict[str, Any] = {}
            if "w" in v:
                e["w"] = str(v["w"])[:60]
            if "k" in v:
                e["k"] = bool(v["k"])
            if v.get("s"):
                e["s"] = True  # «Це мат» only in the captions: starred out, the sound stays
            if "orig" in v and e.get("w") == "":
                e["orig"] = str(v["orig"])[:60]  # shown struck-through in the editor so it can be restored
            if e:
                clean[str(k)] = e
    o["edits"] = clean
    return o


def hook_fit(text: str, raw_opts: Optional[Dict[str, Any]], hook_pos: Optional[float] = None) -> Dict[str, Any]:
    """How the render breaks this title into lines: the number of words on each line (all paragraphs, in order).
    The phone preview asks for it and breaks the title in the same places, so the clip and the preview never wrap differently
    (the browser and libass measure letters a little differently, and a line of 900-945 px fits in one and not in the other).
    Also «scale»: the title size after the render shrank it so the longest word fits between the margins; the preview draws that size.
    «plate_h»: how high the render makes a line's plate, in letter sizes (it depends on the font; the browser's own line box is lower)."""
    o = normalize_opts(raw_opts)
    pos = o["hook_pos"] if hook_pos is None else max(3.0, min(80.0, float(hook_pos)))
    info: Dict[str, Any] = {}
    build_ass(
        [], 1.0, o["style"], None, hook=str(text or "")[:120], hook_sec=None, size=o["size"],
        hook_style=o["hook_style"], hook_size=o["hook_size"], hook_round=o["hook_round"], hook_lh=o.get("hook_lh"),
        hook_color=o.get("hook_color"), hook_fg=o.get("hook_fg"), plate_bg=o.get("plate_bg"), hook_plate=o.get("hook_plate"),
        hook_pos=pos, font=o.get("font"), hook_font=o.get("hook_font"), caps=o.get("caps"), hook_caps=o.get("hook_caps"),
        preset=o.get("preset"), hook_preset=o.get("hook_preset"), hook_light=bool(o.get("hook_light")),
        hook_italic=bool(o.get("hook_ital")), hook_underline=bool(o.get("hook_under")), safe=o.get("safe"), info=info,
    )
    return {"lines": list(info.get("hook_lines") or []), "scale": info.get("hook_scale"), "plate_h": info.get("hook_plate_h")}


def hook_lines(text: str, raw_opts: Optional[Dict[str, Any]], hook_pos: Optional[float] = None) -> List[int]:
    """Only the words per line of hook_fit."""
    return hook_fit(text, raw_opts, hook_pos)["lines"]


def _text_plate(opts: Dict[str, Any]) -> bool:
    plate = (opts.get("fx") or {}).get("plate") or {}
    return bool(plate.get("on")) and not plate.get("img")


def cache_key(start: float, end: float, opts: Dict[str, Any], subs: bool, title: str = "", title_only: bool = False) -> str:
    if not subs and not title_only and (opts.get("fx") or {}).get("plate"):
        opts = {**opts, "fx": {**opts["fx"], "plate": None}}  # a plate is a title: the clean video has none
    payload = json.dumps({"v": RENDER_VERSION, "s": round(start, 2), "e": round(end, 2), "o": opts, "subs": subs,
                          "t": (opts.get("hook_text") or title) if opts.get("hook") else "",
                          # a clip without a height of its own follows the style's: a new default makes a new file, the rest keep theirs
                          **({"dp": CaptionStyle.default_pos} if subs and opts.get("pos") is None else {}),
                          # «Два кольори» in one line is coloured now: only clips with this title get a new file
                          **({"duo1": True} if opts.get("hook") and opts.get("hook_style") == "duo" else {}),
                          # titles in some fonts stood lower than in the preview: only clips with one of them get a new file
                          **({"sink": True} if opts.get("hook") and letter_sink(FONT_CHOICES.get(opts.get("hook_font") or "", ("",))[0]) else {}),
                          # «Плашка» with text is as big as in the preview now and draws its emoji: only clips with one get a new file
                          **({"plate2": 2} if _text_plate(opts) else {}),
                          # a gradient shows whole and a darkened background keeps its colour now: only clips with these get a new file
                          **({"bg2": True} if opts.get("frame") == "blur" and ((opts.get("bg") or {}).get("mode") == "gradient" or (opts.get("bg") or {}).get("dim")) else {}),
                          # a ready plate under «Неон» and «Подкаст» is in the clip now: only clips with one get a new file
                          **({"lp": True} if subs and opts.get("style") in ("neon", "pod") and opts.get("preset") else {}),
                          **({"to": True} if title_only else {})}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]
