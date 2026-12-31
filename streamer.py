"""
streamer.py — «Стрім: вебка + гра»: vertical 9:16 clips from stream recordings.

A stream recording is a game (or screen) with the streamer's webcam pasted into a corner.
  1. detect_webcam(): once per video, finds the webcam rectangle. A webcam is a face that sits in the
     same small spot in most frames; the rectangle's edges are lines that stay put in every frame
     (the overlay border) with changing game picture outside and a calmer room inside.
  2. plan(): turns the rectangle + chosen layout into «parts»: which piece of the source goes where
     on the 1080×1920 phone. The browser preview (vertical.js) and the renderer draw the same parts.
  3. video_filter(): the ffmpeg filter_complex for those parts.

Layouts (the «look», see LOOK_DEFAULT: size, zoom and position of both pictures, window, styling):
  top  — webcam on top (share of the height), game below, cropped around game_x;
  full — webcam on top, the whole 16:9 game under it, blurred game behind;
  pip  — game on the whole phone, webcam as a small window in the corner;
  game — no webcam (none found or switched off): the game only;
  free — «Моя»: the author moved or resized something. Every picture is a window of its own (look «wins», _free_plan).
In every layout the webcam inside the game picture is blurred, so the face is not shown twice.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

OUT_W, OUT_H = 1080, 1920
LAYOUTS = ("top", "full", "pip")
DEFAULT_LAYOUT = "top"
SHARE_MIN, SHARE_MAX, DEFAULT_SHARE = 0.22, 0.6, 0.34
PIP_BORDER, PIP_RADIUS = 6, 28
FRAME_COLORS = {"none": None, "white": "FFFFFF", "cam": "9146FF", "gold": "E6C068"}
# How the stream looks on the phone. Kept per video (stream.json «look»); one clip may have its own (opts «stream_look»).
LOOK_DEFAULT: Dict[str, Any] = {
    "layout": DEFAULT_LAYOUT, "share": DEFAULT_SHARE,        # webcam's share of the phone height (top / full)
    "cam_zoom": 1.0, "game_zoom": 1.0,                        # 1 = the whole webcam / the most of the game
    "cam_fx": None, "cam_fy": None,                           # centre of the webcam crop inside its frame (None = face)
    "game_x": 0.5, "game_y": 0.5,                             # centre of the game crop
    "pip_x": 0.04, "pip_y": 0.035, "pip_w": 0.48,             # «Гра на весь екран»: the window, fractions of the phone
    "game_w": None, "game_cx": 0.5, "game_cy": 0.5,           # «Гра на весь екран»: the game as a window too (None = whole
                                                              # phone); its width and centre in phone widths/heights
    "game_box": None,  # free game frame [x, y, w, h], fractions of the whole source frame (None = auto: the whole frame)
    "full_win": None,  # «Вебка + вся гра»: both pictures are windows; None = webcam full width on top, the game under it.
                       # Moved: {"cam_w", "cam_x", "cam_y", "game_w", "game_cx", "game_cy"} (same units as above)
    "round": False, "frame": "white", "divider": False,
    "nick": "", "nick_style": "twitch", "nick_x": None, "nick_y": None,  # nick_x/y: top-left on the phone (None = auto)
}
# Keys a look has only when they are set, so looks saved before them stay the same (and their finished clips too):
#   "free": True: the windows in "wins" are shown instead of the layout; "wins" stay kept when a layout is picked again
#   "wins": {"cam": win, "game": win, "extra": [win, ...]}; win = {"d": where on the phone [x, y, w, h],
#           "c": centre of what is shown, "z": zoom (1 = the most that fits), "r": round corners, "f": frame colour, "off": hidden}
#           "c" is a point of the webcam frame, of the whole source frame (game) or of the window's own box "b" (extra)
#   "nick_off": True: the nick is kept but not shown
LOOK_EXTRA = ("free", "wins", "nick_off")
WIN_MIN, WIN_ZOOM_MAX, EXTRA_MAX = 0.1, 16.0, 3
GRABS_AT_ONCE = 3
SAMPLES = 20
GAME_BOX_MIN = 0.06  # the smallest side of the free game frame, a fraction of the source frame
NICK_TOP = (36, 48)  # default top-left corner of the nick on the phone
# How the nick looks: (ASS font, size in px like CSS, uppercase, padding x, padding y, icon width)
NICK_STYLES: Dict[str, Tuple[str, int, bool, int, int, int]] = {
    "twitch": ("Rubik Black", 42, False, 18, 8, 44),    # purple plate with a chat-bubble icon
    "neon": ("Unbounded Black", 38, True, 12, 10, 0),     # glowing cyan
    "pill": ("Montserrat Black", 40, False, 26, 8, 0),    # white pill, black letters
    "bold": ("Rubik Black", 52, True, 8, 4, 0),          # yellow, black edge and shadow
    "tape": ("Oswald SemiBold", 48, True, 20, 4, 0),      # yellow sticker, slightly tilted
}
# libass sizes a font by its whole height (ascent + descent), CSS by the em: ASS size = CSS size / this
FONT_EM = {"Rubik Black": 0.653, "Unbounded Black": 0.646, "Montserrat Black": 0.64, "Oswald SemiBold": 0.588}

Box = Tuple[float, float, float, float]  # x, y, w, h

# How much more the picture around a webcam changes than the webcam itself (std over the sampled frames)
CAM_CALM_RATIO = 1.6
NO_CAM_EDGES = "Не вдалося знайти межі вебки."
DETECT_VERSION = 2  # kept in stream.json; older searches took some talks and interviews for streams
MIN_CAM = 0.08  # a box narrower or lower than this share of the frame is a false «face», not a webcam
NOT_A_STREAM = "Схоже на подкаст чи інтерв'ю, а не на стрім із вебкою."


def stale(info: Dict[str, Any]) -> bool:
    """A webcam found by an older, more trusting search (a box set by hand is never stale): worth another look."""
    return bool(info.get("cam")) and info.get("auto") is True and info.get("v", 1) < DETECT_VERSION


def save_info(path: str, info: Dict[str, Any]) -> None:
    """Writes stream.json whole or not at all: a reader never sees half a file (fast clicks send several saves)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(info), encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:  # Windows: someone is reading the old file right now
            if attempt == 9:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def _even(v: float) -> int:
    return max(2, int(round(v)) // 2 * 2)


def _jsround(v: float) -> int:
    """JavaScript's Math.round (halves go up). Python's round() sends halves to the even number, so
    52.5 became 52 here and 53 in the preview: the twin streamPlan() in vertical_geometry.js uses Math.round."""
    return math.floor(v + 0.5)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# ─── 1. Finding the webcam ────────────────────────────────────────────────────

def _duration(source: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", source],
                         capture_output=True, text=True, timeout=30)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def _grab(source: str, t: float, w: int, h: int):
    import numpy as np
    proc = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", source, "-frames:v", "1",
                           "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                          capture_output=True, timeout=60)
    if proc.returncode != 0 or len(proc.stdout) < w * h * 3:
        return None
    return np.frombuffer(proc.stdout, dtype=np.uint8, count=w * h * 3).reshape(h, w, 3)


def detect_webcam(source: str, samples: int = SAMPLES, width: int = 640) -> Dict[str, Any]:
    """
    Looks at `samples` frames spread over the whole video. Returns
    {"cam": [x, y, w, h] | None, "face": [cx, cy] | None, "w", "h", "note"} with fractions of the frame.
    """
    import numpy as np
    from vertical_render import _detector_lock, _make_detector, probe_size
    src_w, src_h = probe_size(source)
    dur = _duration(source)
    sw = width
    sh = _even(src_h * sw / src_w)
    times = [dur * (0.05 + 0.9 * i / max(1, samples - 1)) for i in range(samples)] if dur > 1 else [0.0]
    frames, faces = [], []
    with ThreadPoolExecutor(max_workers=GRABS_AT_ONCE) as pool:  # each frame is its own ffmpeg, which mostly waits for the disk and the decoder
        images = list(pool.map(lambda t: _grab(source, t, sw, sh), times))
    with _detector_lock:
        detect = _make_detector(sw, sh)
        for img in images:
            if img is None:
                continue
            k = len(frames)
            frames.append(img.mean(axis=2).astype(np.float32))
            for x, y, fw, fh, score, *_ in detect(img):  # detect() also gives landmarks
                if score >= 0.6:
                    faces.append(((x + fw / 2) / sw, (y + fh / 2) / sh, fw / sw, fh / sh, k))
    res = {"cam": None, "face": None, "w": src_w, "h": src_h, "note": ""}
    if len(frames) < 3:
        res["note"] = "Не вдалося прочитати кадри відео."
        return res
    found = find_cam_box(faces, np.stack(frames))
    res.update(found)
    return res


def find_cam_box(faces: Sequence[Tuple[float, float, float, float, int]], frames) -> Dict[str, Any]:
    """
    Pure part of detect_webcam (easy to test). faces: (cx, cy, w, h, frame_no) as fractions;
    frames: grey frames, shape (n, H, W).
    """
    rest, first = list(faces), None
    for _ in range(3):
        # The face that stays in one spot in most frames.
        best: List[Tuple[float, float, float, float, int]] = []
        for f in rest:
            group = [g for g in rest if abs(g[0] - f[0]) < 0.05 and abs(g[1] - f[1]) < 0.07]
            if len({g[4] for g in group}) > len({g[4] for g in best}):
                best = group
        if len({g[4] for g in best}) < max(3, 0.3 * frames.shape[0]):
            break
        out = _cam_around(best, frames)
        first = first or out
        if out["note"] != NO_CAM_EDGES:
            return out
        # a false «face» (a pattern on the wall, a corner of the picture) gave no real box: ask the next face
        rest = [f for f in rest if f not in best]
    return first or {"cam": None, "face": None, "note": "Вебку не знайдено: обличчя не з'являється в одному місці."}


def _cam_around(best: Sequence[Tuple[float, float, float, float, int]], frames) -> Dict[str, Any]:
    """The webcam box around one face that keeps its place (best: that face, frame by frame)."""
    import numpy as np
    _, H, W = frames.shape
    out: Dict[str, Any] = {"cam": None, "face": None, "note": ""}
    med = lambda i: float(np.median([g[i] for g in best]))
    fx, fy, fw, fh = med(0), med(1), med(2), med(3)
    if fh > 0.3:
        out["note"] = "Обличчя займає великий шмат кадру: це звичайне відео, а не стрім із вебкою."
        return out

    # Lines that are there in every frame: the median of the gradient over frames.
    dx = np.median(np.abs(np.diff(frames, axis=2)), axis=0)  # (H, W-1): vertical edges
    dy = np.median(np.abs(np.diff(frames, axis=1)), axis=0)  # (H-1, W): horizontal edges
    std = frames.std(axis=0)                                  # how much each pixel changes over the video
    px, py, pw, ph = fx * W, fy * H, fw * W, fh * H

    def band(lo: float, hi: float, size: int) -> slice:
        return slice(int(_clamp(lo, 0, size - 1)), int(_clamp(hi, 1, size)))

    rows = band(py - ph, py + ph, H)
    cols = band(px - pw, px + pw, W)
    prof_x = dx[rows, :].mean(axis=0)
    prof_y = dy[:, cols].mean(axis=1)
    std_x = std[rows, :].mean(axis=0)
    std_y = std[:, cols].mean(axis=1)

    def edge(prof, stdp, lo: float, hi: float, inside_is_right: bool) -> Optional[int]:
        lo_i, hi_i = int(_clamp(lo, 1, len(prof) - 2)), int(_clamp(hi, 1, len(prof) - 2))
        if hi_i - lo_i < 3:
            return None
        k = 4
        best_i, best_s = None, 0.0
        for i in range(lo_i, hi_i + 1):
            a = stdp[max(0, i - k):i].mean() if i > 0 else 0.0
            b = stdp[i + 1:i + 1 + k].mean() if i + 1 < len(stdp) else 0.0
            outside, inside = (a, b) if inside_is_right else (b, a)
            step = max(0.0, (outside - inside) / (outside + inside + 1.0))
            s = float(prof[i]) * (0.25 + step)
            if s > best_s:
                best_i, best_s = i, s
        base = float(np.median(prof[lo_i:hi_i + 1])) * 0.25 + 0.5
        return best_i if best_i is not None and best_s > max(3.0, 2 * base) else None

    # Where to look: a webcam is a few faces wide around the face.
    left = edge(prof_x, std_x, px - 5 * pw, px - 0.55 * pw, True)
    right = edge(prof_x, std_x, px + 0.55 * pw, px + 5 * pw, False)
    top = edge(prof_y, std_y, py - 4 * ph, py - 0.55 * ph, True)
    bottom = edge(prof_y, std_y, py + 0.55 * ph, py + 4 * ph, False)

    # Missing edge: guess from the face; close to the frame border → the webcam touches it.
    def guess(v: float, size: int) -> float:
        if v < 0.05 * size:
            return 0.0
        if v > 0.95 * size:
            return float(size)
        return v
    x0 = (left + 1) if left is not None else guess(px - 2.2 * pw, W)
    x1 = (right + 1) if right is not None else guess(px + 2.2 * pw, W)
    y0 = (top + 1) if top is not None else guess(py - 1.6 * ph, H)
    y1 = (bottom + 1) if bottom is not None else guess(py + 2.0 * ph, H)
    x0, x1 = _clamp(x0, 0, W), _clamp(x1, 0, W)
    y0, y1 = _clamp(y0, 0, H), _clamp(y1, 0, H)
    if x1 - x0 < max(pw * 1.2, MIN_CAM * W) or y1 - y0 < max(ph * 1.2, MIN_CAM * H):
        out["note"] = NO_CAM_EDGES
        return out
    # A podcast or interview is no stream: the «webcam» would be half the frame, or the person sits in a room
    # as calm as everything around them. A stream's webcam is a small calm box over a busy game.
    # (Measured on real videos: streams ≈2.0, podcasts 0.75–1.5.)
    inside = np.zeros((H, W), dtype=bool)
    inside[int(y0):int(y1), int(x0):int(x1)] = True
    if inside.mean() > 0.5:
        out["note"] = NOT_A_STREAM
        return out
    calm_in, busy_out = float(std[inside].mean()), float(std[~inside].mean())
    if busy_out < CAM_CALM_RATIO * calm_in:
        out["note"] = NOT_A_STREAM
        return out
    out["cam"] = [round(x0 / W, 4), round(y0 / H, 4), round((x1 - x0) / W, 4), round((y1 - y0) / H, 4)]
    out["face"] = [round(fx, 4), round(fy, 4)]
    edges = sum(e is not None for e in (left, right, top, bottom))
    out["note"] = "" if edges >= 2 else "Межі вебки вгадано за обличчям, перевір рамку."
    return out


def clean_cam(cam: Any) -> Optional[List[float]]:
    """A user-sent rectangle → [x, y, w, h] inside the frame, or None."""
    if not isinstance(cam, (list, tuple)) or len(cam) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in cam)
    except (TypeError, ValueError):
        return None
    x, y = _clamp(x, 0, 0.98), _clamp(y, 0, 0.98)
    w, h = _clamp(w, 0.02, 1 - x), _clamp(h, 0.02, 1 - y)
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


# ─── 2. Layout plan ───────────────────────────────────────────────────────────

FULL_WIN_RANGES = {"cam_w": (0.25, 1.0), "cam_x": (0.0, 1.0), "cam_y": (0.0, 1.0),
                   "game_w": (0.2, 4.0), "game_cx": (-1.0, 2.0), "game_cy": (-1.0, 2.0)}


def _clean_full_win(v: Any) -> Optional[Dict[str, float]]:
    """«Вебка + вся гра» windows the user moved: only known keys, in range; nothing left → None (the preset)."""
    if not isinstance(v, dict):
        return None
    out: Dict[str, float] = {}
    for k, (lo, hi) in FULL_WIN_RANGES.items():
        try:
            if v.get(k) is not None:
                out[k] = round(_clamp(float(v[k]), lo, hi), 4)
        except (TypeError, ValueError):
            pass
    return out or None


def clean_game_box(v: Any) -> Optional[List[float]]:
    """Free game frame [x, y, w, h] in fractions of the source frame → clamped, or None (auto)."""
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        x, y, w, h = (float(t) for t in v)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(t) for t in (x, y, w, h)):
        return None
    x = _clamp(x, 0.0, 1.0 - GAME_BOX_MIN)
    y = _clamp(y, 0.0, 1.0 - GAME_BOX_MIN)
    w = _clamp(w, GAME_BOX_MIN, 1.0 - x)
    h = _clamp(h, GAME_BOX_MIN, 1.0 - y)
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def _nums(v: Any, n: int) -> Optional[List[float]]:
    if not isinstance(v, (list, tuple)) or len(v) != n:
        return None
    if not all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) for t in v):
        return None
    return [float(t) for t in v]


def _clean_win(v: Any, own_box: bool = False) -> Optional[Dict[str, Any]]:
    """One window of «Моя»: always inside the phone; None = nothing to show."""
    d = _nums(v.get("d"), 4) if isinstance(v, dict) else None
    b = clean_game_box(v.get("b")) if d and own_box else None
    if not d or (own_box and not b):
        return None
    fine = lambda t, k: _jsround(t * k) / k
    w, h = _clamp(d[2], WIN_MIN, 1.0), _clamp(d[3], WIN_MIN / 2, 1.0)
    c = _nums(v.get("c"), 2) or [0.5, 0.5]
    z = (_nums([v.get("z")], 1) or [1.0])[0]
    out: Dict[str, Any] = {"d": [fine(t, 1e5) for t in (_clamp(d[0], 0.0, 1 - w), _clamp(d[1], 0.0, 1 - h), w, h)],
                           "c": [fine(_clamp(t, 0.0, 1.0), 1e4) for t in c], "z": fine(_clamp(z, 1.0, WIN_ZOOM_MAX), 1e4),
                           "r": v.get("r") is True, "f": v["f"] if isinstance(v.get("f"), str) and v["f"] in FRAME_COLORS else "none"}
    if v.get("off") is True:
        out["off"] = True
    if own_box:
        out["b"] = b
    return out


def _clean_wins(v: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(v, dict):
        return None
    out: Dict[str, Any] = {k: w for k in ("cam", "game") for w in [_clean_win(v.get(k))] if w}
    extra = v.get("extra") if isinstance(v.get("extra"), list) else []
    out["extra"] = [w for w in (_clean_win(e, True) for e in extra[:EXTRA_MAX]) if w]
    return out if len(out) > 1 or out["extra"] else None


def clean_look(raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """User-sent look (may be partial) over `base` (default LOOK_DEFAULT) → every key, in range."""
    o = dict(LOOK_DEFAULT)
    if base:
        o.update({k: v for k, v in base.items() if k in LOOK_DEFAULT or k in LOOK_EXTRA})
    raw = raw if isinstance(raw, dict) else {}
    for k in LOOK_EXTRA:
        v = _clean_wins(raw.get(k, o.get(k))) if k == "wins" else raw.get(k, o.get(k)) is True
        o.pop(k, None)
        if v:
            o[k] = v
    if "wins" not in o:
        o.pop("free", None)

    def num(k: str, lo: float, hi: float, nullable: bool = False) -> None:
        if k not in raw:
            return
        v = raw[k]
        if v is None or v == "":
            if nullable:
                o[k] = None
            return
        try:
            o[k] = round(_clamp(float(v), lo, hi), 4)
        except (TypeError, ValueError):
            pass
    if raw.get("layout") in LAYOUTS:
        o["layout"] = raw["layout"]
    num("share", SHARE_MIN, SHARE_MAX)
    num("cam_zoom", 1.0, 3.0)
    num("game_zoom", 1.0, 3.0)
    num("cam_fx", 0.0, 1.0, True)
    num("cam_fy", 0.0, 1.0, True)
    num("game_x", 0.0, 1.0)
    num("game_y", 0.0, 1.0)
    num("pip_w", 0.25, 1.0)
    num("game_w", 0.2, 4.0, True)
    num("game_cx", -1.0, 2.0)
    num("game_cy", -1.0, 2.0)
    num("nick_x", 0.0, 1.0, True)
    num("nick_y", 0.0, 1.0, True)
    if "game_box" in raw:
        o["game_box"] = clean_game_box(raw["game_box"])
    if "full_win" in raw:
        o["full_win"] = _clean_full_win(raw["full_win"])
    if raw.get("nick_style") in NICK_STYLES:
        o["nick_style"] = raw["nick_style"]
    num("pip_x", 0.0, 1.0)
    num("pip_y", 0.0, 1.0)
    if "round" in raw:
        o["round"] = bool(raw["round"])
    if raw.get("frame") in FRAME_COLORS:
        o["frame"] = raw["frame"]
    if "divider" in raw:
        o["divider"] = bool(raw["divider"])
    if "nick" in raw:
        o["nick"] = re.sub(r"[{}\\\n\r]", "", str(raw.get("nick") or "")).strip()[:30]
    if o["layout"] not in LAYOUTS:
        o["layout"] = DEFAULT_LAYOUT
    return o


def _fit(aspect: float, box: Box, focus: Tuple[float, float], zoom: float = 1.0, bias: float = 0.45) -> Box:
    """The biggest piece of `box` with this aspect (w/h), made `zoom` times smaller, around focus (px)."""
    bx, by, bw, bh = box
    if bw / bh > aspect:
        w, h = bh * aspect, bh
    else:
        w, h = bw, bw / aspect
    w, h = w / zoom, h / zoom
    x = _clamp(focus[0] - w / 2, bx, bx + bw - w)
    y = _clamp(focus[1] - h * bias, by, by + bh - h)
    return (x, y, w, h)


PIP_POS = 80.0  # where the subtitles stand by default (vertical_render.CaptionStyle.default_pos)


def _off_window(pos: float, y: int, h: int) -> float:
    """Subtitles never stand on the streamer's face by default: over the webcam window they go right above it."""
    above = 100 * y / OUT_H - 6
    if 100 * y / OUT_H < pos + 5 and 100 * (y + h) / OUT_H > pos - 5 and above >= 20:
        return _jsround(10 * above) / 10
    return pos


def plan(cam: Optional[Sequence[float]], face: Optional[Sequence[float]], src_w: int, src_h: int,
         look: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Pure function (vertical.js streamPlan() is its twin for the live preview). Returns
    {"layout", "bg", "parts": [{"role", "src": [x,y,w,h] fractions, "dst": [x,y,w,h] px, "border", "radius", "color"}],
     "blur": [x,y,w,h] fractions | None, "pos": subtitle height in % | None, "hook_pos", "divider", "nick", "look"}.
    Parts are listed in drawing order.
    """
    lk = clean_look(look)
    W, H = float(src_w), float(src_h)
    layout = "free" if lk.get("free") else lk["layout"] if cam else "game"
    share = lk["share"]
    game_focus = (lk["game_x"] * W, lk["game_y"] * H)
    frame = (0.0, 0.0, W, H)
    gbx = lk["game_box"]
    gframe = (gbx[0] * W, gbx[1] * H, gbx[2] * W, gbx[3] * H) if gbx else frame
    m = 0.0
    if cam:
        cb = (cam[0] * W, cam[1] * H, cam[2] * W, cam[3] * H)
        m = 0.004 * W  # leave out the overlay's own border line
        if cb[2] > 8 * m and cb[3] > 8 * m:
            cb = (cb[0] + m, cb[1] + m, cb[2] - 2 * m, cb[3] - 2 * m)
        if lk["cam_fx"] is not None and lk["cam_fy"] is not None:
            f = (cb[0] + lk["cam_fx"] * cb[2], cb[1] + lk["cam_fy"] * cb[3])
        elif face:
            f = (face[0] * W, face[1] * H)
        else:
            f = (cb[0] + cb[2] / 2, cb[1] + cb[3] / 2)
        f = (_clamp(f[0], cb[0], cb[0] + cb[2]), _clamp(f[1], cb[1], cb[1] + cb[3]))
    color = FRAME_COLORS.get(lk["frame"])

    def frac(b: Box) -> List[float]:
        return [round(b[0] / W, 5), round(b[1] / H, 5), round(b[2] / W, 5), round(b[3] / H, 5)]

    def part(role: str, src: Box, dst: Tuple[int, int, int, int], border: int = 0, radius: int = 0, col: Optional[str] = None) -> Dict[str, Any]:
        return {"role": role, "src": frac(src), "dst": [int(v) for v in dst], "border": border, "radius": radius,
                "color": (col or color) if border else None}

    parts: List[Dict[str, Any]] = []
    bg, pos, hook_pos, divider, nick_at = False, None, None, None, None
    cam_off = False
    if layout == "free":
        wins = lk["wins"]
        cam_win = (wins.get("cam") or default_win("cam", cb)) if cam else None
        cam_off = bool(cam_win and cam_win.get("off"))
        todo = [("game", wins.get("game") or default_win("game"), frame), ("cam", cam_win, cb if cam else None)]
        todo += [("extra", w, (w["b"][0] * W, w["b"][1] * H, w["b"][2] * W, w["b"][3] * H)) for w in wins["extra"]]
        at: Dict[str, Tuple[int, int, int, int]] = {}
        for role, win, box in todo:
            if not win or win.get("off"):
                continue
            x, y, w, h = dst = _win_px(win["d"])
            col = FRAME_COLORS[win["f"]]
            b = PIP_BORDER if col else 0
            c = (win["c"][0] * W, win["c"][1] * H) if role == "game" else (box[0] + win["c"][0] * box[2], box[1] + win["c"][1] * box[3])
            parts.append(part(role, _fit((w - 2 * b) / (h - 2 * b), box, c, win["z"], 0.5), dst, b, PIP_RADIUS if win["r"] else 0, col))
            if role != "extra":
                at[role] = dst
        # a small picture is never lost behind a big one
        parts.sort(key=lambda p: -p["dst"][2] * p["dst"][3])
        cd, gd = at.get("cam"), at.get("game")
        seam = _seam(cd, gd)
        bg = not (any(p["dst"] == [0, 0, OUT_W, OUT_H] and not p["radius"] for p in parts)
                  or (seam is not None and min(cd[1], gd[1]) == 0 and cd[3] + gd[3] == OUT_H and cd[2] == gd[2] == OUT_W
                      and not any(p["radius"] for p in parts if p["role"] != "extra")))
        low = max([d[1] + d[3] for d in at.values()] or [OUT_H])
        nick_at = NICK_TOP
        if seam is not None:
            pos = _jsround(1000 * seam / OUT_H) / 10
            if lk["divider"]:
                divider = [cd[0], seam - 3, cd[2], 6]
        else:
            if low < OUT_H * 0.9:
                pos = _jsround(10 * min(85.0, 100 * (low + 150) / OUT_H)) / 10  # under the windows
            if cd and _off_window(pos or PIP_POS, cd[1], cd[3]) != (pos or PIP_POS):
                pos = _off_window(pos or PIP_POS, cd[1], cd[3])
        if cd and cd[2] < OUT_W * 0.9:
            if cd[1] < OUT_H * 0.3:
                hook_pos = _jsround(10 * min(80.0, 100 * (cd[1] + cd[3] + 40) / OUT_H)) / 10
            nh = nick_size(lk["nick"] or "x", lk["nick_style"])[1]
            nick_at = (cd[0] + 8, cd[1] + cd[3] + 14) if cd[1] + cd[3] + 14 + nh < OUT_H - 40 else (cd[0] + 8, max(0, cd[1] - 14 - nh))
        elif cd:
            nick_at = (cd[0] + NICK_TOP[0], cd[1] + NICK_TOP[1])
    elif layout == "game":
        parts.append(part("game", _fit(OUT_W / OUT_H, gframe, game_focus, lk["game_zoom"], 0.5), (0, 0, OUT_W, OUT_H)))
        nick_at = NICK_TOP
    elif layout == "top":
        if gbx:  # the game frame sets the game's height: the webcam gets what is left
            share = _clamp(1 - OUT_W * gframe[3] / gframe[2] / OUT_H, SHARE_MIN, SHARE_MAX)
        ch = _even(OUT_H * share)
        parts.append(part("cam", _fit(OUT_W / ch, cb, f, lk["cam_zoom"]), (0, 0, OUT_W, ch)))
        gh = OUT_H - ch
        parts.append(part("game", _fit(OUT_W / gh, gframe, game_focus, lk["game_zoom"], 0.5), (0, ch, OUT_W, gh)))
        pos = _jsround(1000 * ch / OUT_H) / 10
        if lk["divider"]:
            divider = [0, ch - 3, OUT_W, 6]
        nick_at = NICK_TOP  # top-left of the webcam: the subtitles sit on the seam
    elif layout == "full":
        # two windows: the webcam (full width on top at first) and the whole game under it, without the strip
        # where the webcam sits (no blurred streamer in the game); both can be resized and moved like in «pip»
        fw = lk["full_win"] or {}
        pw = _even(OUT_W * fw.get("cam_w", 1.0))
        ph = _even(pw * cb[3] / cb[2])
        px = int(_clamp(fw.get("cam_x", 0.0) * OUT_W, 0, OUT_W - pw))
        py = int(_clamp(fw.get("cam_y", 0.0) * OUT_H, 0, OUT_H - ph))
        gbox = gframe
        cam_l, cam_r = cam[0], cam[0] + cam[2]
        if not gbx:
            if cam_r <= 0.4:
                gbox = (cam_r * W + 2, 0.0, W - cam_r * W - 2, H)
            elif cam_l >= 0.6:
                gbox = (0.0, 0.0, cam_l * W - 2, H)
        gw = fw.get("game_w", 1.0)
        gh0 = OUT_W * gw * gbox[3] / gbox[2]
        gl = {**lk, "game_w": gw, "game_cx": fw.get("game_cx", 0.5),
              "game_cy": fw.get("game_cy", (py + ph + gh0 / 2) / OUT_H)}  # right under the webcam
        game, bg = _game_window(gl, gbox, game_focus)
        parts.append({**part("game", game["src"], game["dst"]), "win": game["win"]})
        parts.append(part("cam", _fit(cb[2] / cb[3], cb, f, lk["cam_zoom"]), (px, py, pw, ph)))
        gd = game["dst"]
        pos = _jsround(10 * min(85.0, 100 * (max(py + ph, gd[1] + gd[3]) + 150) / OUT_H)) / 10  # under both
        if lk["divider"]:
            divider = [px, py + ph - 3, pw, 6]
        pos = _off_window(pos, py, ph)
        nick_at = (px + NICK_TOP[0], py + NICK_TOP[1])
    else:  # pip
        b = PIP_BORDER if color else 0
        pw = min(_even(OUT_W * lk["pip_w"]), OUT_W - 2 * b)
        ph = _even(pw * cb[3] / cb[2])
        ow, oh = pw + 2 * b, ph + 2 * b
        px = int(_clamp(lk["pip_x"] * OUT_W, 0, OUT_W - ow))
        py = int(_clamp(lk["pip_y"] * OUT_H, 0, OUT_H - oh))
        game, bg = _game_window(lk, gframe, game_focus)
        parts.append({**part("game", game["src"], game["dst"]), "win": game["win"]})
        parts.append(part("cam", _fit(cb[2] / cb[3], cb, f, lk["cam_zoom"]), (px, py, ow, oh), b,
                          PIP_RADIUS if lk["round"] else 0))
        if _off_window(PIP_POS, py, oh) != PIP_POS:
            pos = _off_window(PIP_POS, py, oh)  # the window was moved down, where the subtitles stand
        if py < OUT_H * 0.3:
            hook_pos = _jsround(10 * min(80.0, 100 * (py + oh + 40) / OUT_H)) / 10  # the title goes under the window
        # under the window, or above it when the window is at the bottom
        nh = nick_size(lk["nick"] or "x", lk["nick_style"])[1]
        nick_at = (px + 8, py + oh + 14) if py + oh + 14 + nh < OUT_H - 40 else (px + 8, max(0, py - 14 - nh))
    blur = None
    if cam and not cam_off:
        mm = m + 4.0  # a few px around, so the overlay border goes too
        bx, by = max(0.0, cb[0] - mm), max(0.0, cb[1] - mm)
        blur = frac((bx, by, min(W, cb[0] + cb[2] + mm) - bx, min(H, cb[1] + cb[3] + mm) - by))
    nick = None
    if lk["nick"] and nick_at and not lk.get("nick_off"):
        nw, nh = nick_size(lk["nick"], lk["nick_style"])
        x, y = nick_at
        if lk["nick_x"] is not None and lk["nick_y"] is not None:
            x, y = lk["nick_x"] * OUT_W, lk["nick_y"] * OUT_H
        nick = {"text": lk["nick"], "style": lk["nick_style"], "w": nw, "h": nh,
                "x": int(_clamp(x, 0, OUT_W - nw)), "y": int(_clamp(y, 0, OUT_H - nh))}
    return {"layout": layout, "bg": bg, "parts": parts, "blur": blur, "pos": pos, "hook_pos": hook_pos,
            "divider": divider, "divider_color": color or "FFFFFF", "nick": nick, "look": lk}


def _win_px(d: Sequence[float]) -> Tuple[int, int, int, int]:
    """A window of «Моя» in even px of the phone; windows that share an edge still share it."""
    x0, y0, x1, y1 = (2 * _jsround(v) for v in (d[0] * OUT_W / 2, d[1] * OUT_H / 2, (d[0] + d[2]) * OUT_W / 2, (d[1] + d[3]) * OUT_H / 2))
    return x0, y0, x1 - x0, y1 - y0


def _seam(cam: Optional[Sequence[int]], game: Optional[Sequence[int]]) -> Optional[int]:
    """Height (px) of the line where the webcam and the game stand one right on the other, both almost as wide as the phone."""
    if not cam or not game or min(cam[2], game[2]) < OUT_W * 0.9:
        return None
    for top, low in ((cam, game), (game, cam)):
        if abs(top[1] + top[3] - low[1]) <= 6:
            return low[1]
    return None


def default_win(role: str, box: Optional[Box] = None) -> Dict[str, Any]:
    """The window of a picture that «Моя» does not know yet (the webcam was found later)."""
    d = [0.0, 0.0, 1.0, 1.0] if role == "game" else [0.04, 0.035, 0.48, 0.48 * OUT_W * box[3] / box[2] / OUT_H]
    return _clean_win({"d": d})


WIN_KEEP = 120  # px of the game window that always stay on the phone


def _game_window(lk: Dict[str, Any], frame: Box, focus: Tuple[float, float]) -> Tuple[Dict[str, Any], bool]:
    """«Гра на весь екран»: the game is a 16:9 window on the phone (CapCut-like). Returns
    ({"src": visible piece of the source (px), "dst": where it lands, "win": the whole window, may stick out}, needs bg).
    game_w None: the game fills the phone, as before (win = the same picture as a window)."""
    W, H = frame[2], frame[3]
    shown = _fit(W / H, frame, focus, lk["game_zoom"], 0.5)  # the window shows this (the whole game at zoom 1)
    if lk["game_w"] is None:
        r = _fit(OUT_W / OUT_H, frame, focus, lk["game_zoom"], 0.5)
        k = OUT_H / r[3]
        win = [(shown[0] - r[0]) * k, (shown[1] - r[1]) * k, shown[2] * k, shown[3] * k]
        return {"src": r, "dst": (0, 0, OUT_W, OUT_H), "win": [round(v, 1) for v in win]}, False
    ww = lk["game_w"] * OUT_W
    wh = ww * shown[3] / shown[2]
    cx = _clamp(lk["game_cx"] * OUT_W, WIN_KEEP - ww / 2, OUT_W - WIN_KEEP + ww / 2)
    cy = _clamp(lk["game_cy"] * OUT_H, WIN_KEEP - wh / 2, OUT_H - WIN_KEEP + wh / 2)
    wx, wy = cx - ww / 2, cy - wh / 2
    x0, y0, x1, y1 = max(0.0, wx), max(0.0, wy), min(float(OUT_W), wx + ww), min(float(OUT_H), wy + wh)
    src = (shown[0] + (x0 - wx) / ww * shown[2], shown[1] + (y0 - wy) / wh * shown[3],
           (x1 - x0) / ww * shown[2], (y1 - y0) / wh * shown[3])
    covers = x0 <= 0 and y0 <= 0 and x1 >= OUT_W and y1 >= OUT_H
    dst = (0, 0, OUT_W, OUT_H) if covers else (x0, y0, x1 - x0, y1 - y0)
    return {"src": src, "dst": dst, "win": [round(v, 1) for v in (wx, wy, ww, wh)]}, not covers


def _nick_text(text: str, style: str) -> str:
    return text.upper() if NICK_STYLES[style][2] else text


def nick_size(text: str, style: str) -> Tuple[int, int]:
    """Width and height (px on the 1080×1920 phone) of the nick in this style."""
    import vertical_render
    font, size, _, px, py, icon = NICK_STYLES.get(style) or NICK_STYLES["twitch"]
    style = style if style in NICK_STYLES else "twitch"
    tw = vertical_render.text_width(font, False, _nick_text(text, style), size / FONT_EM[font])
    return _jsround(tw + 2 * px + icon), _jsround(size * 1.25) + 2 * py


def _ass_color(rgb: str) -> str:
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def nick_events(nk: Dict[str, Any]) -> List[str]:
    """ASS Dialogue lines that draw the nick (plate shapes + text), layers 7-9, for the whole clip."""
    from vertical_render import rounded_rect
    style = nk.get("style") if nk.get("style") in NICK_STYLES else "twitch"
    font, size, _, padx, pady, icon = NICK_STYLES[style]
    x, y, w, h = nk["x"], nk["y"], nk["w"], nk["h"]
    text = _nick_text(nk["text"], style)
    span = "0:00:00.00,9:59:59.00"

    def shape(layer: int, path: str, color: str, extra: str = "") -> str:
        return f"Dialogue: {layer},{span},NickShape,,0,0,0,,{{\\an7\\pos(0,0){extra}\\p1\\1c{_ass_color(color)}\\bord0\\shad0}}{path}{{\\p0}}"

    fs = round(size / FONT_EM[font])

    def label(layer: int, tx: float, ty: float, tags: str) -> str:  # ty is ignored: the text is centred in the plate
        return f"Dialogue: {layer},{span},Nick,,0,0,0,,{{\\an4\\pos({tx:.0f},{y + h / 2:.0f}){tags}\\fn{font}\\fs{fs}}}{text}"

    out: List[str] = []
    if style == "twitch":
        out.append(shape(7, rounded_rect(x, y, x + w, y + h, 14), "9146FF"))
        ix, iy = x + padx, y + (h - 34) / 2
        bubble = rounded_rect(ix, iy, ix + 32, iy + 26, 5) + f" m {ix + 6:.0f} {iy + 25:.0f} l {ix + 6:.0f} {iy + 34:.0f} l {ix + 15:.0f} {iy + 25:.0f}"
        out.append(shape(8, bubble, "FFFFFF"))
        out.append(shape(9, f"m {ix + 11:.0f} {iy + 7:.0f} l {ix + 15:.0f} {iy + 7:.0f} l {ix + 15:.0f} {iy + 17:.0f} l {ix + 11:.0f} {iy + 17:.0f} "
                            f"m {ix + 20:.0f} {iy + 7:.0f} l {ix + 24:.0f} {iy + 7:.0f} l {ix + 24:.0f} {iy + 17:.0f} l {ix + 20:.0f} {iy + 17:.0f}", "9146FF"))
        out.append(label(9, x + padx + icon, y + pady, "\\1c&HFFFFFF&\\bord0\\shad0"))
    elif style == "neon":
        out.append(label(7, x + padx, y + pady, "\\1c&HFFFFFF&\\3c&HFFE500&\\bord7\\blur14\\shad0"))
        out.append(label(8, x + padx, y + pady, "\\1c&HFFFFFF&\\3c&HFFE500&\\bord2\\blur1\\shad0"))
    elif style == "pill":
        out.append(shape(7, rounded_rect(x, y + 5, x + w, y + h + 5, h / 2), "000000"))
        out.append(shape(8, rounded_rect(x, y, x + w, y + h, h / 2), "FFFFFF"))
        out.append(label(9, x + padx, y + pady, "\\1c&H111111&\\bord0\\shad0"))
    elif style == "bold":
        out.append(label(8, x + padx, y + pady, "\\i1\\1c&H00D4FF&\\3c&H000000&\\4c&H000000&\\bord4\\shad5"))
    else:  # tape
        org = f"\\org({x + w / 2:.0f},{y + h / 2:.0f})\\frz4"
        out.append(shape(7, rounded_rect(x + 7, y + 7, x + w + 7, y + h + 7, 2), "111111", org))
        out.append(shape(8, rounded_rect(x, y, x + w, y + h, 2), "FFD400", org))
        out.append(label(9, x + padx, y + pady, org + "\\1c&H111111&\\bord0\\shad0"))
    return out


def nick_ass(ass_text: Optional[str], sp: Dict[str, Any]) -> Optional[str]:
    """Adds the streamer's nick (all clip long) to the subtitle document, or makes one just for it."""
    nk = sp.get("nick")
    if not nk:
        return ass_text
    styles = ("Style: Nick,Rubik Black,44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n"
              "Style: NickShape,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1")
    lines = "\n".join(nick_events(nk))
    if not ass_text:
        return ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
                "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
                "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding\n" + styles + "\n\n[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + lines + "\n")
    out = re.sub(r"(\[V4\+ Styles\]\nFormat:[^\n]*\n)", lambda mt: mt.group(1) + styles + "\n", ass_text, count=1)
    return out.rstrip("\n") + "\n" + lines + "\n"


# ─── 2b. Scenes inside a clip ─────────────────────────────────────────────────

CHAT_FACE_H = 0.2     # a face this tall (share of the frame) is the streamer on the whole screen («Just Chatting»)
SCENE_MIN = {"chat": 2.0, "cam": 3.0}  # shorter runs are noise (a game cutscene, a passing character)


def _inside(cam: Sequence[float], f: Sequence[float], m: float = 0.03) -> bool:
    return cam[0] - m <= f[0] <= cam[0] + cam[2] + m and cam[1] - m <= f[1] <= cam[1] + cam[3] + m


def _median(v: List[float]) -> float:
    v = sorted(v)
    return v[len(v) // 2]


def scenes(samples: Sequence[Sequence[Any]], cam: Optional[Sequence[float]], face: Optional[Sequence[float]] = None
           ) -> List[Dict[str, Any]]:
    """
    Pure. Face samples of one clip ([[t, [[cx, cy, w, h, score], ...]], ...] as vertical_render.detect_faces gives)
    → the parts of the clip that are not the usual «webcam + game»:
      {"kind": "chat", "start", "end", "x"}  — the streamer fills the screen (no game): a 9:16 crop around the face;
      {"kind": "cam",  "start", "end", "cam", "face"} — the webcam moved to another spot: the same layout with it.
    Times are seconds from the clip start; the rest of the clip keeps the video's layout.
    """
    if not samples or not cam:
        return []
    step = samples[1][0] - samples[0][0] if len(samples) > 1 else 0.25
    labels: List[Optional[Tuple[str, Tuple[float, float]]]] = []
    for _, faces in samples:
        faces = [f for f in faces if len(f) >= 4]
        in_cam = [f for f in faces if _inside(cam, f)]
        big = [f for f in faces if f[3] >= CHAT_FACE_H and not _inside(cam, f)]
        small_out = [f for f in faces if f[3] < CHAT_FACE_H and not _inside(cam, f)]
        if big and not in_cam:
            b = max(big, key=lambda f: f[3])
            labels.append(("chat", (b[0], b[1])))
        elif in_cam:
            labels.append(("normal", (0.0, 0.0)))
        elif small_out and len(small_out) == 1:
            labels.append(("cam", (small_out[0][0], small_out[0][1])))
        else:
            labels.append(None)  # no face (or a crowd): the scene goes on
    # a sample without a face keeps the scene around it
    last = next((lb for lb in labels if lb), ("normal", (0.0, 0.0)))
    for i, lb in enumerate(labels):
        if lb is None:
            labels[i] = last
        else:
            last = lb
    runs: List[Dict[str, Any]] = []
    for i, (kind, pt) in enumerate(labels):  # type: ignore[misc]
        if runs and runs[-1]["kind"] == kind:
            runs[-1]["n"] += 1
            runs[-1]["pts"].append(pt)
        else:
            runs.append({"kind": kind, "i": i, "n": 1, "pts": [pt]})
    out: List[Dict[str, Any]] = []
    for r in runs:
        if r["kind"] == "normal" or r["n"] * step < SCENE_MIN[r["kind"]]:
            continue
        xs, ys = [p[0] for p in r["pts"]], [p[1] for p in r["pts"]]
        if r["kind"] == "cam" and (max(xs) - min(xs) > 0.06 or max(ys) - min(ys) > 0.06):
            continue  # a moving face is someone in the game, not a webcam
        start = round(samples[r["i"]][0], 3)
        end = round(samples[r["i"] + r["n"] - 1][0] + step, 3)
        fx, fy = _median(xs), _median(ys)
        if r["kind"] == "chat":
            out.append({"kind": "chat", "start": start, "end": end, "x": round(fx, 4)})
        else:
            ox, oy = (face[0], face[1]) if face else (cam[0] + cam[2] / 2, cam[1] + cam[3] * 0.45)
            nx = _clamp(cam[0] + fx - ox, 0.0, 1.0 - cam[2])
            ny = _clamp(cam[1] + fy - oy, 0.0, 1.0 - cam[3])
            out.append({"kind": "cam", "start": start, "end": end, "cam": [round(nx, 4), round(ny, 4), cam[2], cam[3]],
                        "face": [round(fx, 4), round(fy, 4)]})
    return out


def with_scenes(sp: Dict[str, Any], found: List[Dict[str, Any]], src_w: int, src_h: int) -> Dict[str, Any]:
    """Adds each scene's own picture to the plan: «chat» a 9:16 crop, «cam» a plan with the moved webcam."""
    out = []
    for sc in found:
        sc = dict(sc)
        if sc["kind"] == "chat":
            w = min(1.0, (src_h * OUT_W / OUT_H) / src_w)
            sc["src"] = [round(_clamp(sc["x"] - w / 2, 0.0, 1.0 - w), 5), 0.0, round(w, 5), 1.0]
        else:
            sub = plan(sc["cam"], sc["face"], src_w, src_h, sp.get("look"))
            sc["plan"] = {k: sub[k] for k in ("layout", "bg", "parts", "blur", "divider", "divider_color")}
        out.append(sc)
    return {**sp, "scenes": out}


# ─── 3. ffmpeg ────────────────────────────────────────────────────────────────

def _px(fr: Sequence[float], src_w: int, src_h: int) -> Tuple[int, int, int, int]:
    w = _even(min(src_w, fr[2] * src_w))
    h = _even(min(src_h, fr[3] * src_h))
    x = int(_clamp(fr[0] * src_w, 0, src_w - w))
    y = int(_clamp(fr[1] * src_h, 0, src_h - h))
    return x, y, w, h


def _overlap(crop: Sequence[int], blur: Sequence[int], min_px: int = 8) -> Optional[Tuple[int, int, int, int]]:
    """Where the webcam blur box lies inside a game crop, in the crop's own pixels (None if less than min_px either way)."""
    cx, cy, cw, ch = crop
    bx, by, bw, bh = blur
    x0, y0 = max(cx, bx), max(cy, by)
    x1, y1 = min(cx + cw, bx + bw), min(cy + ch, by + bh)
    if x1 - x0 < min_px or y1 - y0 < min_px:
        return None
    return x0 - cx, y0 - cy, x1 - x0, y1 - y0


def _bg_chain(inp: str, blur_px: Optional[Sequence[int]], src_w: int, src_h: int, out: str) -> str:
    """The blurred, darkened background built on a small copy (like vertical_render.blurred_fill), the webcam hidden there."""
    from vertical_render import BLUR_DOWN
    w, h = OUT_W // BLUR_DOWN, OUT_H // BLUR_DOWN
    parts = [f"{inp}scale={w}:{h}:force_original_aspect_ratio=increase"]
    k = max(w / src_w, h / src_h)
    small = min(blur_px[2], blur_px[3]) * k if blur_px else 0
    if blur_px and small >= 8:
        rad = max(1, min(4, int(small) // 4 - 1))
        fx, fy, fw, fh = (blur_px[0] / src_w, blur_px[1] / src_h, blur_px[2] / src_w, blur_px[3] / src_h)
        parts[0] += ",split=2[bga][bgb]"
        parts.append(f"[bgb]crop=iw*{fw:.5f}:ih*{fh:.5f}:iw*{fx:.5f}:ih*{fy:.5f},boxblur={rad}:2[bgl]")
        parts.append(f"[bga][bgl]overlay=main_w*{fx:.5f}:main_h*{fy:.5f}")
    tail = f"crop={w}:{h},boxblur={25 // BLUR_DOWN}:2,eq=brightness=-0.12,scale={OUT_W}:{OUT_H}:flags=bicubic,setsar=1{out}"
    parts[-1] += ("," if not parts[-1].endswith("]") else "") + tail
    return ";".join(parts)


def _round_mask(r: int) -> str:
    """geq alpha: transparent outside a rounded rectangle with corner radius r."""
    return (f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(gt(abs(X-W/2),W/2-{r})*gt(abs(Y-H/2),H/2-{r}),"
            f"if(lte(hypot(abs(X-W/2)-(W/2-{r}),abs(Y-H/2)-(H/2-{r})),{r}),255,0),255)'")


def video_filter(sp: Dict[str, Any], src_w: int, src_h: int, fps: int = 30) -> str:
    """filter_complex producing [base] (1080×1920) from input [0:v]. sp["pic_chat"]: the chat cut out of the picture
    («З відео», picture_chat.py): {"src": box, "x", "y", "w", "h", "radius", "times": [[from, to], ...]}."""
    chat = sp.get("pic_chat")
    if not chat or not chat["times"]:
        return _scenes_filter(sp, src_w, src_h, fps)
    x, y, w, h = _px(chat["src"], src_w, src_h)
    when = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in chat["times"])
    # the rounded corners are drawn once and laid on every picture: geq on each of them would be slow
    return ";".join([
        f"[0:v]fps={fps},split=2[pcv][pcc]",
        _tagged(_scenes_filter(sp, src_w, src_h, fps), "pc", "[pcv]"),
        f"[pcc]crop={w}:{h}:{x}:{y},scale={chat['w']}:{chat['h']}:flags=lanczos+accurate_rnd,setsar=1,format=yuva420p[pci]",
        f"color=c=white:s={chat['w']}x{chat['h']}:r={fps},format=rgba,trim=end_frame=1,{_round_mask(chat['radius'])},format=rgba,alphaextract,format=gray,loop=loop=-1:size=1[pcm]",
        "[pci][pcm]alphamerge[pcr]",
        f"[pcbase][pcr]overlay={chat['x']}:{chat['y']}:shortest=1:enable='{when}',format=yuv420p[base]"])


def _scenes_filter(sp: Dict[str, Any], src_w: int, src_h: int, fps: int) -> str:
    """filter_complex producing [base] (1080×1920) from input [0:v]; scenes (with_scenes) are laid over in their time."""
    found = sp.get("scenes") or []
    if not found:
        return _one_filter(sp, src_w, src_h, fps)
    n = len(found) + 1
    chains = [f"[0:v]fps={fps},split={n}" + "".join(f"[sv{i}]" for i in range(n))]
    chains.append(_tagged(_one_filter(sp, src_w, src_h, fps), "m", "[sv0]"))
    cur = "[mbase]"
    for i, sc in enumerate(found, 1):
        if sc["kind"] == "chat":
            x, y, w, h = _px(sc["src"], src_w, src_h)
            chains.append(f"[sv{i}]crop={w}:{h}:{x}:{y},scale={OUT_W}:{OUT_H}:flags=lanczos+accurate_rnd,setsar=1,fps={fps},format=yuv420p[s{i}base]")
        else:
            chains.append(_tagged(_one_filter(sc["plan"], src_w, src_h, fps), f"s{i}", f"[sv{i}]"))
        chains.append(f"{cur}[s{i}base]overlay=0:0:enable='between(t,{sc['start']:.3f},{sc['end']:.3f})'[sc{i}]")
        cur = f"[sc{i}]"
    chains.append(f"{cur}null[base]")
    return ";".join(chains)


def _tagged(fc: str, tag: str, inp: str) -> str:
    """Renames a filter graph's own labels (so several can live in one graph) and feeds it from `inp`."""
    fc = re.sub(r"\[(?!0:v\])([A-Za-z][A-Za-z0-9]*)\]", lambda mt: f"[{tag}{mt.group(1)}]", fc)
    return fc.replace("[0:v]", inp)


def _one_filter(sp: Dict[str, Any], src_w: int, src_h: int, fps: int = 30) -> str:
    parts = sp["parts"]
    games = [p for p in parts if p["role"] == "game"]
    cams = [p for p in parts if p["role"] != "game"]
    chains: List[str] = []
    blur_px = _px(sp["blur"], src_w, src_h) if sp.get("blur") else None
    n_src = len(games) + len(cams) + (1 if sp.get("bg") else 0)
    # streams are usually 60 fps: drop to the output rate first, so every later step touches half the frames
    srcs = [f"[gs{i}]" for i in range(len(games))] + [f"[rc{i}]" for i in range(len(cams))] + (["[bgs]"] if sp.get("bg") else [])
    chains.append(f"[0:v]fps={fps},split={n_src}" + "".join(srcs))
    # the webcam is blurred out only inside the game crops that actually contain it (not in a full-size copy of the frame)
    if sp.get("bg"):
        chains.append(_bg_chain("[bgs]", blur_px, src_w, src_h, "[bg]"))
    labels: Dict[int, str] = {}
    gi = ci = 0
    for k, p in enumerate(parts):
        x, y, w, h = _px(p["src"], src_w, src_h)
        b = int(p.get("border") or 0)
        r = int(p.get("radius") or 0)
        dw, dh = _even(p["dst"][2] - 2 * b), _even(p["dst"][3] - 2 * b)
        if p["role"] == "game":
            ov = _overlap((x, y, w, h), blur_px) if blur_px else None
            if ov:
                ox, oy, ow, oh = ov
                rad = max(1, min(20, min(ow, oh) // 4 - 1))  # boxblur: chroma radius must stay below a quarter of the box
                chains.append(f"[gs{gi}]crop={w}:{h}:{x}:{y},split=2[ga{gi}][gb{gi}]")
                chains.append(f"[gb{gi}]crop={ow}:{oh}:{ox}:{oy},boxblur={rad}:3[gl{gi}]")
                chains.append(f"[ga{gi}][gl{gi}]overlay={ox}:{oy}[gc{gi}]")
                base = f"[gc{gi}]scale={dw}:{dh}:flags=lanczos+accurate_rnd,setsar=1"
            else:
                base = f"[gs{gi}]crop={w}:{h}:{x}:{y},scale={dw}:{dh}:flags=lanczos+accurate_rnd,setsar=1"
            gi += 1
        else:
            base = f"[rc{ci}]crop={w}:{h}:{x}:{y},scale={dw}:{dh}:flags=lanczos+accurate_rnd,setsar=1"
            ci += 1
        col = p.get("color") or "FFFFFF"
        if r:
            ow, oh = dw + 2 * b, dh + 2 * b
            chains.append(f"{base},format=rgba,{_round_mask(max(2, r - b))}[pi{k}]")
            if b:
                chains.append(f"color=c=0x{col}:s={ow}x{oh},format=rgba,{_round_mask(r)}[pf{k}]")
                chains.append(f"[pf{k}][pi{k}]overlay={b}:{b}:shortest=1[p{k}]")
            else:
                chains.append(f"[pi{k}]null[p{k}]")
        else:
            pad = f",pad={dw + 2 * b}:{dh + 2 * b}:{b}:{b}:color=0x{col}" if b else ""
            chains.append(f"{base}{pad}[p{k}]")
        labels[k] = f"[p{k}]"
    tail = ""
    if sp.get("divider"):
        dx, dy, dw, dh = sp["divider"]
        tail = f",drawbox=x={dx}:y={dy}:w={dw}:h={dh}:color=0x{sp.get('divider_color') or 'FFFFFF'}:t=fill"
    if sp.get("bg"):
        cur, start = "[bg]", 0
    else:
        first = parts[0]
        if sp["layout"] == "free":
            if first["dst"] != [0, 0, OUT_W, OUT_H]:
                chains.append(f"{labels[0]}pad={OUT_W}:{OUT_H}:{first['dst'][0]}:{first['dst'][1]}[p0f]")
                labels[0] = "[p0f]"
        elif first["dst"] != [0, 0, OUT_W, OUT_H]:
            # «top»: the parts fill the phone from top to bottom
            chains.append("".join(labels[k] for k in range(len(parts))) + f"vstack={len(parts)}[stk]")
            chains.append(f"[stk]fps={fps}{tail},format=yuv420p[base]")
            return ";".join(chains)
        cur, start = labels[0], 1
    for k in range(start, len(parts)):
        x, y = parts[k]["dst"][0], parts[k]["dst"][1]
        chains.append(f"{cur}{labels[k]}overlay={x}:{y}[o{k}]")
        cur = f"[o{k}]"
    chains.append(f"{cur}fps={fps}{tail},format=yuv420p[base]")
    return ";".join(chains)
