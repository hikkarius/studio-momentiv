"""
emoji_plate.py — colour emoji on the 9:16 title and on the text plate («Плашка»).

Montserrat has no emoji glyphs and libass cannot draw colour ones, so the render does it in two steps:
the ASS line keeps an invisible gap of the emoji's width, and the emoji pictures (frontend/emoji/*.png,
Twemoji, see THIRD_PARTY_NOTICES.md) are composed into one transparent 1080×1920 layer that ffmpeg overlays.
The browser preview draws the same pictures inline (frontend/js/vertical.js, keep both in step).
Only emoji of the bundled set are drawn; any other emoji is dropped from the title in both places.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

EMOJI_DIR = Path(__file__).resolve().parent / "frontend" / "emoji"
MARK0 = 0xE100          # private-use chars stand for the emoji inside a title while it is laid out
MAX_EMOJI = 24
EMOJI_EM = 0.85         # emoji side / visual letter size (em) of the title: a bit taller than the capitals, as in the reference titles
LIFT = 0.02             # picture centre above the capitals' centre, in em (tuned on a real render)

_SYM = "‼⁉⌚-⏿Ⓜ▪-◾☀-➿⤴⤵⬅-⭕〰〽㊗㊙\U0001F000-\U0001FAFF"
_ONE = f"[{_SYM}](?:️|[\U0001F3FB-\U0001F3FF])?⃣?"
EMOJI_RE = re.compile(rf"[\U0001F1E6-\U0001F1FF]{{2}}|{_ONE}(?:‍{_ONE})*")
_STRAY = re.compile("[️‍⃣]")


def cluster_key(cluster: str) -> str:
    """File name of an emoji picture: its code points in hex, without the variation selector."""
    return "-".join(f"{ord(c):x}" for c in cluster if c != "️")


@lru_cache(maxsize=1)
def bundled() -> Dict[str, Path]:
    """key → PNG of every emoji of the set (empty if the folder is missing: the title then simply has no emoji)."""
    try:
        items = json.loads((EMOJI_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {it["k"]: EMOJI_DIR / f"{it['k']}.png" for it in items if (EMOJI_DIR / f"{it['k']}.png").exists()}


def allowed_text() -> str:
    """The emoji of the set as one string, for the AI prompts."""
    try:
        items = json.loads((EMOJI_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return " ".join(it["c"] for it in items)


def mark_of(i: int) -> str:
    return chr(MARK0 + i)


def is_mark(ch: str) -> bool:
    return MARK0 <= ord(ch) < MARK0 + 256


def extract(text: str) -> Tuple[str, List[str]]:
    """Title → (text where each known emoji is one private mark set apart by spaces, the emoji keys in order).
    Emoji outside the set are removed. Lines (\\n) are kept."""
    known = bundled()
    keys: List[str] = []

    def sub(m: "re.Match[str]") -> str:
        k = cluster_key(m.group(0))
        if k not in known or len(keys) >= MAX_EMOJI:
            return " "
        keys.append(k)
        return " " + mark_of(len(keys) - 1) + " "

    out = _STRAY.sub("", EMOJI_RE.sub(sub, text))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in out.replace("\r", "").split("\n")]
    return "\n".join(lines), keys


def keys_in(text: str) -> List[str]:
    """Keys of the known emoji in a text, in order (for tests and for the prompt check)."""
    known = bundled()
    return [k for k in (cluster_key(m.group(0)) for m in EMOJI_RE.finditer(text)) if k in known]


def clean(text: str) -> str:
    """The text with emoji outside the set removed (what the title may keep)."""
    known = bundled()
    return _STRAY.sub("", EMOJI_RE.sub(lambda m: m.group(0) if cluster_key(m.group(0)) in known else "", text)).strip()


def glue_marks(tokens: Sequence[str]) -> List[str]:
    """Words of one line → the same, but emoji never stand alone: an emoji token joins the word before it
    (so a wrap never leaves it on a line of its own, and two in a row stay together)."""
    out: List[str] = []
    for t in tokens:
        if out and t and all(is_mark(c) for c in t):
            out[-1] += " " + t
        else:
            out.append(t)
    return out


def compose(items: Sequence[Dict[str, Any]], path: Path, size: Tuple[int, int] = (1080, 1920)) -> bool:
    """Draws [{"k", "x", "y", "s"}] (x, y = top-left, s = side in px) onto a transparent layer; False if nothing was drawn."""
    from PIL import Image
    known = bundled()
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    drawn = 0
    for it in items:
        p = known.get(str(it.get("k")))
        if not p:
            continue
        s = max(8, int(round(float(it["s"]))))
        pic = Image.open(p).convert("RGBA").resize((s, s), Image.LANCZOS)
        layer.alpha_composite(pic, (int(round(float(it["x"]))), int(round(float(it["y"])))))
        drawn += 1
    if drawn:
        layer.save(path)
    return bool(drawn)


def _marker(style: str) -> str:
    return f"Comment: 0,0:00:00.00,0:00:00.00,{style},EMOJI,0,0,0,,"


def encode(items: Sequence[Dict[str, Any]], t0: float, t1: float, fade: float, style: str = "Hook") -> str:
    """ASS comment line (ignored by libass) carrying the pictures of one title («Hook») or plate («Plate») for render_vertical."""
    return _marker(style) + json.dumps({"t0": round(t0, 3), "t1": round(t1, 3), "fade": fade, "items": list(items)}, separators=(",", ":"))


def decode(ass_text: str, style: str = "Hook") -> Dict[str, Any]:
    """Pictures put there by encode(); {} if the subtitles carry none."""
    mark = _marker(style)
    for ln in (ass_text or "").splitlines():
        if ln.startswith(mark):
            try:
                return json.loads(ln[len(mark):])
            except ValueError:
                return {}
    return {}
