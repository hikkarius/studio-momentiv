"""
stream_chat.py — real chat messages of a stream on its 9:16 clips («Кадр» → «Стрім» → «Чат»).

  parse_link(url)             — a Twitch / YouTube recording and the second its link points to;
  read_window(link, a, b)     — messages of the recording between two seconds (Twitch: only these pages, YouTube: whole chat);
  clean(messages, lang)       — without commands, links, bots and swearing: what may be shown at all;
  pick_replies(messages, …)   — the messages «Репліки» starts with (the author changes them with ticks).

A message is {"id", "t" (second of the stream), "nick", "color" ("RRGGBB"), "text"}. The chat of a video is kept in
web_output/<id>/stream_chat.json together with the link and the «shift»: which second of the stream is second 0 of the file.
"""
from __future__ import annotations

import json
import logging
import re
import tempfile
import time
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
        if not text or text.startswith("!") or m["nick"].lower() in BOTS or re.search(r"https?://|www\.|\b[\w-]+\.(?:com|tv|gg|net|ua|me)\b", text, re.I):
            continue
        if any(profanity.classify(w, code) == "swear" for w in [*text.split(), m["nick"]] for code in {profanity.short_lang(lang), "uk", "en"}):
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
        if any(_norm(p["text"]) == _norm(m["text"]) or p["nick"] == m["nick"] or abs(p["t"] - m["t"]) < 2 for p in picked):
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
