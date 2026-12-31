"""
stream_chat.py — real chat messages of a stream on its 9:16 clips («Кадр» → «Стрім» → «Чат»).

  parse_link(url)             — a Twitch / YouTube recording and the second its link points to;
  read_window(link, a, b)     — messages of the recording between two seconds (Twitch: only these pages, YouTube: whole chat);
  clean(messages, lang)       — without commands, links, bots and swearing: what may be shown at all;
  pick_replies(messages, …)   — the messages «Репліки» starts with (the author changes them with ticks);
  source_info(url)            — length and sound of the recording (yt-dlp, nothing is downloaded);
  find_shift(…)               — where in the recording the author's file starts, by the sound of a few short pieces.

A message is {"id", "t" (second of the stream), "nick", "color" ("RRGGBB"), "text"}. The chat of a video is kept in
web_output/<id>/stream_chat.json together with the link and the «shift»: which second of the stream is second 0 of the file.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import profanity
import reactions

log = logging.getLogger("shorts_core")

# Twitch gives a colour only to those who picked one; the others get one of these by their nick, always the same
COLORS = ("FF7F50", "5CB8FF", "7EE081", "FFD24A", "D79BFF", "FF8FB1", "4FD6C4", "F2A65A")
BOTS = {"nightbot", "streamelements", "streamlabs", "moobot", "fossabot", "wizebot", "sery_bot", "mikuia", "restreambot"}
MAX_TEXT = 140
READ_TIMEOUT = 60


def parse_link(url: str) -> Optional[Dict[str, Any]]:
    """{"kind", "id", "at": second from «t=»} of a recording; None for a channel, a clip or another site."""
    url = (url or "").strip()
    vod = reactions.twitch_vod_id(url)
    if vod:
        kind, vid = "twitch", vod
    else:
        m = re.match(r"^https?://(?:(?:www|m)\.)?(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|live/)|youtu\.be/)([\w-]{11})", url, re.I)
        if not m:
            return None
        kind, vid = "youtube", m.group(1)
    t = re.search(r"[?&#](?:t|start)=(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?(?=&|#|$)", url)
    at = sum(int(v or 0) * k for v, k in zip(t.groups(), (3600, 60, 1))) if t else 0
    return {"kind": kind, "id": vid, "at": at}


def _nick_color(nick: str, color: Any = None) -> str:
    c = str(color or "").lstrip("#").upper()
    if not re.fullmatch(r"[0-9A-F]{6}", c):
        return COLORS[sum(nick.encode("utf-8")) % len(COLORS)]
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if lum < 110:  # a dark nick cannot be read over the game: lighter, the same tint
        k = (110 - lum) / (255 - lum)
        r, g, b = (round(v + (255 - v) * k) for v in (r, g, b))
    return f"{r:02X}{g:02X}{b:02X}"


def _message(mid: Any, t: float, nick: str, color: Any, text: str) -> Dict[str, Any]:
    text = re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]
    nick = re.sub(r"\s+", " ", nick).strip()[:25] or "глядач"
    return {"id": str(mid), "t": round(float(t), 1), "nick": nick, "color": _nick_color(nick, color), "text": text}


def twitch_message(node: Dict[str, Any]) -> Dict[str, Any]:
    msg, who = node.get("message") or {}, node.get("commenter") or {}
    # Twitch's own smileys are pictures: without them the words stay
    text = "".join(f.get("text") or "" for f in msg.get("fragments") or [] if not f.get("emote"))
    return _message(node.get("id"), node["contentOffsetSeconds"], who.get("displayName") or who.get("login") or "",
                    msg.get("userColor"), text)


def youtube_messages(lines: Sequence[str]) -> List[Dict[str, Any]]:
    """Messages of a yt-dlp live_chat file (one JSON a line)."""
    out = []
    for line in lines:
        try:
            replay = json.loads(line).get("replayChatItemAction") or {}
            t = float(replay["videoOffsetTimeMsec"]) / 1000
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        for action in replay.get("actions") or []:
            r = (((action.get("addChatItemAction") or {}).get("item") or {}).get("liveChatTextMessageRenderer"))
            if not r or t < 0:
                continue
            text = ""
            for run in (r.get("message") or {}).get("runs") or []:
                emo = run.get("emoji") or {}
                text += run.get("text") or ("" if emo.get("isCustomEmoji") else emo.get("emojiId") or "")
            out.append(_message(r.get("id"), t, (r.get("authorName") or {}).get("simpleText") or "", None, text))
    return out


def read_window(link: Dict[str, Any], a: float, b: float) -> Tuple[List[Dict[str, Any]], List[float]]:
    """(messages, [from, to]) of the recording. YouTube gives only the whole chat, so its range is everything."""
    if link["kind"] == "twitch":
        deadline = time.monotonic() + READ_TIMEOUT
        a = max(0, int(a))
        nodes, _ = reactions.twitch_nodes(link["id"], a, int(b) + 1, lambda: time.monotonic() < deadline)
        return [twitch_message(n) for n in nodes.values()], [a, int(b) + 1]
    with tempfile.TemporaryDirectory(prefix="chat_") as tmp:
        lines: List[str] = []
        for f in reactions.ytdlp_chat_files(f"https://www.youtube.com/watch?v={link['id']}", tmp, 300):
            lines += f.read_text(encoding="utf-8", errors="replace").splitlines()
        return youtube_messages(lines), [0, 1e9]


def _norm(text: str) -> str:
    return re.sub(r"(.)\1{2,}", r"\1", re.sub(r"[\W_]+", "", text.lower())) or text.strip()


def clean(messages: Sequence[Dict[str, Any]], lang: Any = "") -> List[Dict[str, Any]]:
    """What may be shown: no commands, links, bots, swearing or empty lines; in order of time."""
    out = []
    for m in sorted(messages, key=lambda m: m["t"]):
        text = m["text"]
        if not text or re.match(r"!|(?:@\S+\s+)+!\w", text) or m["nick"].lower() in BOTS or re.search(r"https?://|www\.|\b[\w-]+\.(?:com|tv|gg|net|ua|me)\b", text, re.I):
            continue
        if any(profanity.classify(w, code) == "swear" for w in [*text.split(), m["nick"]] if w for code in {profanity.short_lang(lang), "uk", "ru", "en"}):
            continue
        out.append(m)
    return out


REPLY_SEC = 3.5     # how long one reply stays on the phone
REPLY_GAP = 1.0     # between two replies appearing
REPLIES_MAX = 8


def pick_replies(messages: Sequence[Dict[str, Any]], length: float) -> List[str]:
    """Ids of the messages «Репліки» starts with: readable in 3 s, not the same thing twice, spread over the clip
    (about one in 5 seconds). `messages` are clean() ones with t in seconds of the clip."""
    said: Dict[str, int] = {}
    for m in messages:
        said[_norm(m["text"])] = said.get(_norm(m["text"]), 0) + 1

    def score(m: Dict[str, Any]) -> float:
        words, n = len(m["text"].split()), len(m["text"])
        if not re.search(r"[^\W\d_]", m["text"]) or n > 60 or words > 11:
            return 0.0
        s = min(words, 5) + (1.0 if re.search(r"[?!]", m["text"]) else 0) + min(2.0, 0.5 * (said[_norm(m["text"])] - 1))
        letters = re.findall(r"[^\W\d_]", m["text"])
        if len(letters) > 8 and sum(c.isupper() for c in letters) > 0.7 * len(letters):
            s -= 1.5
        return s

    want = max(1, min(REPLIES_MAX, round(length / 5)))
    picked: List[Dict[str, Any]] = []
    for m in sorted(messages, key=lambda m: (-score(m), m["t"])):
        if len(picked) >= want:
            break
        if score(m) <= 1 or m["t"] > length - 1.5:
            continue
        if any(_norm(p["text"]) == _norm(m["text"]) or (m["nick"] and p["nick"] == m["nick"]) or abs(p["t"] - m["t"]) < 2 for p in picked):
            continue
        picked.append(m)
    return [m["id"] for m in sorted(picked, key=lambda m: m["t"])]


# ─── The file next to the video ───────────────────────────────────────────────

def load(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def messages_between(data: Dict[str, Any], a: float, b: float) -> Optional[List[Dict[str, Any]]]:
    """Kept messages of these seconds of the stream; None when this part has not been read yet."""
    if not any(r[0] <= max(0, a) and b <= r[1] for r in data.get("ranges") or []):
        return None
    return [m for m in data.get("messages") or [] if a <= m["t"] < b]


def add(data: Dict[str, Any], messages: Sequence[Dict[str, Any]], span: Sequence[float]) -> None:
    known = {m["id"]: m for m in data.get("messages") or []}
    known.update({m["id"]: m for m in messages})
    data["messages"] = sorted(known.values(), key=lambda m: m["t"])
    data["ranges"] = [*(data.get("ranges") or []), list(span)]


@lru_cache(maxsize=4)
def _load_at(path: str, stamp: Tuple[int, int]) -> Dict[str, Any]:
    return load(Path(path))


def load_cached(path: Path) -> Dict[str, Any]:
    """load() for reading only: a long stream's chat is megabytes and is asked for with every clip of the list."""
    try:
        s = os.stat(path)
    except OSError:
        return {}
    return _load_at(str(path), (s.st_mtime_ns, s.st_size))


def save(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


# ─── Where the author's file lies in the recording ────────────────────────────

SR, HOP, WIN = 16000, 160, 512
FPS = SR / HOP                 # sound fingerprints a second
PIECE = 15                     # seconds of the recording heard at a time
SAME = 0.3                     # likeness of the same sound; other sound gives about 0.1
SURE = 0.6                     # a jingle or a song heard twice gives 0.3 too: below this the other places are heard as well
NEAR = 45                      # at most so many seconds between the pieces heard around a muted part
FIND_TIMEOUT = 240


class ChatError(Exception):
    """Says in human words why there is no chat."""


def source_info(link: Dict[str, Any], timeout: int = 90) -> Dict[str, Any]:
    """{"duration", "url" of the sound, "headers"} of the recording; {} when the site does not tell."""
    page = f"https://www.twitch.tv/videos/{link['id']}" if link["kind"] == "twitch" else f"https://www.youtube.com/watch?v={link['id']}"
    cmd = [sys.executable, "-m", "yt_dlp", "-f", "ba[abr<=100]/ba/wa/w", "--no-playlist", "--skip-download", "-j", "--", page]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=timeout,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        info = json.loads(next(ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")))
    except Exception as e:
        log.warning(f"Stream recording not readable: {str(getattr(e, 'stderr', '') or e)[-300:]}")
        return {}
    return {"duration": float(info.get("duration") or 0), "url": info.get("url") or "", "headers": info.get("http_headers") or {}}


def _prints(pcm: Any) -> Any:
    """Sound → how each of 16 bands changes, 100 times a second (loudness and compression do not matter)."""
    import numpy as np
    x = np.frombuffer(pcm, "<i2").astype(np.float32)
    n = (len(x) - WIN) // HOP
    if n < 2:
        return np.zeros((0, 16), np.float32)
    idx = np.arange(WIN)[None] + HOP * np.arange(n)[:, None]
    power = np.abs(np.fft.rfft(x[idx] * np.hanning(WIN).astype(np.float32))) ** 2
    edges = np.geomspace(6, 200, 17).astype(int)
    bands = np.log(np.stack([power[:, a:b].sum(1) for a, b in zip(edges, edges[1:])], 1) + 1e3)
    return np.diff(bands, axis=0).astype(np.float32)


def file_prints(source: str) -> Any:
    """Fingerprints of the whole file, read minute by minute."""
    import numpy as np
    cmd = ["ffmpeg", "-v", "error", "-i", source, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(600, proc.kill)
    timer.start()
    out, tail = [], b""
    try:
        while True:
            block = proc.stdout.read(2 * SR * 60)
            if not block:
                break
            data = tail + block
            n = (len(data) // 2 - WIN) // HOP
            if n < 2:
                tail = data
                continue
            out.append(_prints(data[:2 * (n * HOP + WIN)]))
            tail = data[2 * (n - 1) * HOP:]
    finally:
        timer.cancel()
        proc.kill()
        proc.wait(timeout=30)
        proc.stdout.close()
    return np.concatenate(out) if out else np.zeros((0, 16), np.float32)


def match(whole: Any, piece: Any) -> Tuple[float, float]:
    """(second of `whole` where `piece` sounds, likeness 0..1)."""
    import numpy as np
    m = len(piece)
    if m < 200 or len(whole) < m:
        return 0.0, 0.0
    piece = piece - piece.mean(0)
    size = 1 << (len(whole) + m - 1).bit_length()
    num = np.zeros(len(whole) - m + 1, np.float64)
    for b in range(whole.shape[1]):
        num += np.fft.irfft(np.fft.rfft(whole[:, b], size) * np.conj(np.fft.rfft(piece[:, b], size)), size)[:len(num)]
    energy = np.concatenate([[0.0], np.cumsum((whole.astype(np.float64) ** 2).sum(1))])
    own = energy[m:] - energy[:-m]
    like = num / np.sqrt(np.maximum(own, 0.05 * np.median(own) + 1e-6) * float((piece ** 2).sum()) + 1e-6)
    i = int(like.argmax())
    return i / FPS, float(like[i])


def _silent(prints: Any) -> bool:
    """Nothing to compare: Twitch mutes a recording in blocks of three minutes where it hears someone's music. A piece on
    the edge of such a block is no good either: the jump into silence looks the same at every edge."""
    return not len(prints) or float((abs(prints).max(1) < 1e-3).mean()) > 0.02


def _listen(info: Dict[str, Any], at: float) -> bytes:
    head = "".join(f"{k}: {v}\r\n" for k, v in (info.get("headers") or {}).items())
    cmd = ["ffmpeg", "-v", "error", *(["-headers", head] if head else []), "-ss", f"{at:.2f}", "-t", str(PIECE), "-i", info["url"],
           "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=40).stdout
    except (subprocess.TimeoutExpired, OSError) as e:
        log.warning(f"Piece of the stream at {at:.0f} s not heard: {e}")
        return b""


def find_shift(source: str, length: float, info: Dict[str, Any], timeout: float = FIND_TIMEOUT) -> float:
    """The second of the recording where the file starts. The recording is heard in short pieces, set so that at least two
    fall inside the file wherever it was cut out. Raises ChatError when it is not found or the file was edited."""
    total = info.get("duration") or 0
    if not info.get("url") or not total or length < 3 * PIECE:
        raise ChatError("Не вдалося послухати запис стріму.")
    whole = file_prints(source)
    if not len(whole):
        raise ChatError("У файлі немає звуку, тож місце у стрімі не знайти.")
    step = max(PIECE, (length - PIECE) / 2 - 1)
    spots = [step / 2 + k * step for k in range(int(total / step) + 1) if step / 2 + k * step < total - PIECE]
    spots = spots[::2] + spots[1::2]  # every place is passed once with half the pieces first
    deadline = time.monotonic() + timeout
    lock, found = threading.Lock(), []
    heard, muted = [0], []

    def hear(at: float) -> None:
        if any(like >= SURE for like, _ in found) or time.monotonic() > deadline:
            return
        pcm = _listen(info, at)
        prints = _prints(pcm)
        with lock:
            heard[0] += bool(pcm)
            if _silent(prints):
                if pcm:
                    muted.append(at)
                return
        t, like = match(whole, prints)
        if like >= SAME:
            found.append((like, at - t))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(hear, spots))
        if muted and not any(like >= SURE for like, _ in found):  # the file may lie around a muted part: listen closer together there
            gap = min(NEAR, step / 3)
            near = {round(m + k * gap, 2) for m in muted for k in range(-int(step / gap), int(step / gap) + 1) if k}
            list(pool.map(hear, sorted(at for at in near if 0 <= at < total - PIECE)))
    if not found:
        raise ChatError("Не вдалося послухати запис стріму." if not heard[0] else "Цього відео в записі стріму не знайшов.")
    shift = max(found)[1]
    # the same shift must hold in other places of the file, else pieces were cut out of it
    for part in (0.1, 0.5, 0.88):
        for nudge in (0, 0.07, -0.07):  # a muted place says nothing: ask next to it
            at = shift + min((part + nudge) * length, length - PIECE)
            prints = _prints(_listen(info, at)) if 0 <= at <= total - PIECE else None
            if prints is not None and not _silent(prints):
                break
        else:
            continue
        t, like = match(whole, prints)
        if like < SAME or abs(at - t - shift) > 1.5:
            raise ChatError("Файл змонтований: частини стріму в ньому стоять не поспіль, тож чат не ляже на свої місця.")
    return round(shift, 2)
