"""
reactions.py — «Моменти за реакцією» for stream recordings: where the streamer shouts or laughs
(loud audio) and where the chat explodes. These are only HINTS for Gemini: the transcript lines at
such moments get a short mark, the AI still chooses the clips (and never invents them).

  loudness_peaks(source)  — ffmpeg loudness per second → moments much louder than the minute around them;
  fetch_chat(url, dest)   — best effort: the chat replay of a Twitch VOD / YouTube stream (Twitch: its
                            public web API, YouTube: yt-dlp) → message times;
  chat_spikes(times)      — 10-second windows with many more messages than usual;
  mark_segments(...)      — copies of the transcript segments with «[реакція: ...]» marks for the prompt;
  clip_signals(...)       — which of these hints fall inside a finished clip (the tags on its card).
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
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

log = logging.getLogger("shorts_core")

MARK = "[реакція:"
PEAK_DB = 9.0          # louder than the surrounding minute by this much
PEAK_GAP = 20.0        # peaks closer than this are one moment
MAX_PEAKS = 40
CHAT_WIN = 10.0
CHAT_RATIO = 3.0       # a window with 3× the usual messages
MAX_SPIKES = 40

_RMS_RE = re.compile(r"lavfi\.astats\.Overall\.RMS_level=(-?[0-9.]+|-inf)")


def loudness_per_second(source: str, timeout: int = 900) -> List[float]:
    """RMS level (dB) of every second of the audio. Mono 8 kHz is plenty and keeps a 3-hour stream fast."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", source, "-vn", "-ac", "1", "-ar", "8000",
           "-af", "aresample=8000,asetnsamples=n=8000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level",
           "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    out = []
    for m in _RMS_RE.finditer(proc.stderr or ""):
        v = m.group(1)
        out.append(-120.0 if v == "-inf" else max(-120.0, float(v)))
    return out


def peaks(levels: Sequence[float], db: float = PEAK_DB, gap: float = PEAK_GAP, limit: int = MAX_PEAKS) -> List[Tuple[float, float]]:
    """Pure. Seconds where the level jumps `db` above the median of the minute around it → [(t, dB above)]."""
    n = len(levels)
    if n < 10:
        return []
    found: List[Tuple[float, float]] = []
    for i, v in enumerate(levels):
        if v <= -60:
            continue
        around = sorted(levels[max(0, i - 30): i + 31])
        base = around[len(around) // 2]
        if v - base >= db:
            found.append((float(i), round(v - base, 1)))
    found.sort(key=lambda p: -p[1])
    out: List[Tuple[float, float]] = []
    for t, d in found:
        if all(abs(t - o[0]) >= gap for o in out):
            out.append((t, d))
        if len(out) >= limit:
            break
    return sorted(out)


def loudness_peaks(source: str) -> List[Tuple[float, float]]:
    try:
        return peaks(loudness_per_second(source))
    except Exception as e:  # a hint only: never stop the analysis
        log.warning(f"Loudness hints skipped: {e}")
        return []


# ─── Chat ─────────────────────────────────────────────────────────────────────

def chat_times_from_file(path: str) -> List[float]:
    """Message times (s) from a yt-dlp chat file: YouTube live_chat (JSON lines) or Twitch rechat (JSON)."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    times: List[float] = []

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            if "videoOffsetTimeMsec" in o:  # YouTube: one line = one or more messages at this offset
                try:
                    times.append(float(o["videoOffsetTimeMsec"]) / 1000.0)
                    return
                except (TypeError, ValueError):
                    pass
            for k in ("content_offset_seconds", "contentOffsetSeconds"):
                if k in o:
                    try:
                        times.append(float(o[k]))
                        return
                    except (TypeError, ValueError):
                        pass
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    try:
        walk(json.loads(text))
    except json.JSONDecodeError:
        for line in text.splitlines():
            line = line.strip()
            if line:
                try:
                    walk(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return sorted(t for t in times if t >= 0)


def chat_spikes(times: Sequence[float], win: float = CHAT_WIN, ratio: float = CHAT_RATIO,
                limit: int = MAX_SPIKES) -> List[Tuple[float, int]]:
    """Pure. 10-second windows with `ratio`× the usual (median of non-empty windows) messages → [(start, count)]."""
    if len(times) < 30:
        return []
    counts: Dict[int, int] = {}
    for t in times:
        counts[int(t // win)] = counts.get(int(t // win), 0) + 1
    usual = sorted(counts.values())[len(counts) // 2]
    found = [(k * win, c) for k, c in counts.items() if c >= max(8, ratio * usual)]
    found.sort(key=lambda p: -p[1])
    out: List[Tuple[float, int]] = []
    for t, c in found:
        if all(abs(t - o[0]) >= PEAK_GAP for o in out):
            out.append((t, c))
        if len(out) >= limit:
            break
    return sorted(out)


# yt-dlp no longer offers Twitch chat, so it is read the way the site's own player does: no key, no login.
# The client id is the public one yt-dlp uses. Unofficial: Twitch may change it, then there are no chat hints.
_TWITCH_GQL = "https://gql.twitch.tv/gql"
_TWITCH_CLIENT = "ue6666qo983tsx6so1t0vnawi233wa"
_TWITCH_COMMENTS = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
_TWITCH_SLICE = 600  # the recording is read in 10-minute slices, a few at a time
_TWITCH_WORKERS = 4
_TWITCH_PAUSES = (1.0, 3.0, 6.0)  # before asking for an empty or refused page again


def twitch_vod_id(url: str) -> str:
    """Id of a Twitch recording from its link ("" for a channel, a clip or another site)."""
    m = re.match(r"^https?://(?:[\w-]+\.)*twitch\.tv/(?:(?:[^/?#]+/)?(?:videos?|v)/|[^#]*[?&]video=v?)(\d+)", url, re.I)
    return m.group(1) if m else ""


def _twitch_post(body: Any) -> Any:
    req = urllib.request.Request(_TWITCH_GQL, data=json.dumps(body).encode("utf-8"),
                                 headers={"Client-ID": _TWITCH_CLIENT, "Content-Type": "text/plain;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def twitch_nodes(vod: str, start: int, end: int, alive: Callable[[], bool]) -> Tuple[Dict[str, Dict[str, Any]], Optional[int]]:
    """({message id: message as Twitch gives it} with start ≤ time < end, the second where Twitch gave no more, or None when `end` was reached).
    A busy Twitch answers with an empty page and no error, so an empty page is asked for again after a pause."""
    found: Dict[str, Dict[str, Any]] = {}
    offset, cursor, by_cursor, failed = start, "", True, 0
    while alive():
        where = {"cursor": cursor} if cursor else {"contentOffsetSeconds": offset}
        page = None
        try:
            answer = _twitch_post([{"operationName": "VideoCommentsByOffsetOrCursor", "variables": {"videoID": vod, **where},
                                    "extensions": {"persistedQuery": {"version": 1, "sha256Hash": _TWITCH_COMMENTS}}}])
            page = ((answer[0].get("data") or {}).get("video") or {}).get("comments")
            if not page:
                log.warning(f"Twitch chat page refused: {str(answer[0].get('errors') or 'no comments')[:200]}")
        except Exception as e:
            log.warning(f"Twitch chat page skipped: {e}")
        nodes = [e.get("node") or {} for e in (page or {}).get("edges") or []]
        times = [float(n["contentOffsetSeconds"]) for n in nodes if n.get("contentOffsetSeconds") is not None]
        if not times:
            failed += 1
            if failed > len(_TWITCH_PAUSES):
                return found, offset
            if cursor:  # refused («failed integrity check»): go on by time, from the last second seen
                cursor, by_cursor = "", False
            time.sleep(_TWITCH_PAUSES[failed - 1])
            continue
        failed = 0
        for i, n in enumerate(nodes):
            if n.get("contentOffsetSeconds") is not None and start <= float(n["contentOffsetSeconds"]) < end:
                found[str(n.get("id") or f"{offset}-{i}")] = n
        if max(times) >= end:
            return found, None
        if not (page.get("pageInfo") or {}).get("hasNextPage"):
            return found, int(max(times))
        offset = max(offset + 1, int(max(times)))  # always forward, even when one second fills a whole page
        cursor = (page["edges"][-1].get("cursor") or "") if by_cursor else ""
    return found, offset


def _twitch_slice(vod: str, start: int, end: int, alive: Callable[[], bool]) -> Tuple[Dict[str, float], Optional[int]]:
    """twitch_nodes(), only the times: hours of whole messages would not fit in memory for nothing."""
    nodes, stopped = twitch_nodes(vod, start, end, alive)
    return {k: float(n["contentOffsetSeconds"]) for k, n in nodes.items()}, stopped


def twitch_chat_times(vod: str, timeout: int = 300, stop: Optional[threading.Event] = None) -> List[float]:
    """Message times (s) of a Twitch recording. When time runs out, what was read so far."""
    answer = _twitch_post({"query": f'query {{ video(id: "{int(vod)}") {{ lengthSeconds }} }}'})
    length = int((((answer or {}).get("data") or {}).get("video") or {}).get("lengthSeconds") or 0)
    deadline = time.monotonic() + timeout

    def alive() -> bool:
        return time.monotonic() < deadline and not (stop is not None and stop.is_set())

    starts = list(range(0, length + 1, _TWITCH_SLICE))
    with ThreadPoolExecutor(_TWITCH_WORKERS) as pool:
        parts = list(pool.map(lambda a: _twitch_slice(vod, a, a + _TWITCH_SLICE, alive), starts))
    # The chat really ends once. A slice that stopped although there are messages after it was cut short: read its rest alone.
    last = max((t for found, _ in parts for t in found.values()), default=0.0)
    lost = 0
    for start, (found, stopped) in zip(starts, parts):
        end = start + _TWITCH_SLICE
        if stopped is None or last < end:
            continue
        rest, stopped = _twitch_slice(vod, stopped, end, alive)
        found.update(rest)
        lost += stopped is not None
    times = sorted(t for found, _ in parts for t in found.values())
    if lost and not (stop is not None and stop.is_set()):
        log.warning(f"Twitch chat of {vod}: {lost} of {len(starts)} parts are not complete ({len(times)} messages read)")
    if time.monotonic() >= deadline:
        log.warning(f"Twitch chat of {vod}: out of time, the end of the recording may have no chat hints ({len(times)} messages read)")
    return times


def ytdlp_chat_files(url: str, folder: str, timeout: int) -> List[Path]:
    """The chat replay of a YouTube stream as yt-dlp saves it, in `folder`."""
    cmd = [sys.executable, "-m", "yt_dlp", "--skip-download", "--write-subs", "--sub-langs", "live_chat",
           "--no-playlist", "-o", os.path.join(folder, "chat.%(ext)s"), "--", url]
    try:
        subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    except Exception as e:
        log.warning(f"Chat replay download skipped: {e}")
    return sorted(Path(folder).glob("chat*.json"))


def _ytdlp_chat_times(url: str, timeout: int) -> List[float]:
    times: List[float] = []
    with tempfile.TemporaryDirectory(prefix="chat_") as tmp:
        for f in ytdlp_chat_files(url, tmp, timeout):
            try:
                times += chat_times_from_file(str(f))
            except Exception as e:
                log.warning(f"Chat replay unreadable ({f.name}): {e}")
    return times


def fetch_chat(url: str, dest: str, timeout: int = 300, stop: Optional[threading.Event] = None) -> int:
    """Best effort: downloads the chat replay of a Twitch VOD / YouTube stream and keeps only the message
    times in `dest` (JSON list). Returns how many messages; 0 when the video has no chat replay.
    stop: set by the caller that no longer needs the chat (nothing is written then)."""
    vod = twitch_vod_id(url)
    host = (re.sub(r"^https?://", "", url).split("/")[0]).lower()
    if not any(h in host for h in ("youtube.com", "youtu.be")) and not vod:
        return 0
    times: List[float] = []
    try:
        times = twitch_chat_times(vod, timeout, stop) if vod else _ytdlp_chat_times(url, timeout)
    except Exception as e:
        log.warning(f"Chat replay skipped: {e}")
    if stop is not None and stop.is_set():
        return 0
    if times:
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(json.dumps([round(t, 1) for t in sorted(times)]), encoding="utf-8")
    return len(times)


def load_chat(path: str) -> List[float]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [float(t) for t in data] if isinstance(data, list) else []
    except Exception:
        return []


# ─── Marks for the prompt ─────────────────────────────────────────────────────

def mark_segments(segments: Sequence[Dict[str, Any]], loud: Iterable[Tuple[float, float]] = (),
                  chat: Iterable[Tuple[float, int]] = ()) -> Tuple[List[Dict[str, Any]], int]:
    """Copies of the segments; the one at each reaction gets «[реакція: ...]» before its text. Returns (segments, marks)."""
    segs = [dict(s) for s in segments]
    if not segs:
        return segs, 0
    notes: Dict[int, List[str]] = {}

    def at(t: float) -> int:
        best, dist = 0, float("inf")
        for i, s in enumerate(segs):
            a, b = float(s["start"]), float(s["end"])
            d = 0.0 if a <= t <= b else min(abs(t - a), abs(t - b))
            if d < dist:
                best, dist = i, d
        return best if dist <= 15 else -1

    for t, d in loud:
        i = at(t)
        if i >= 0:
            notes.setdefault(i, []).append(f"різкий сплеск гучності (+{d:.0f} дБ: крик, сміх?)")
    for t, c in chat:
        i = at(t + CHAT_WIN / 2)
        if i >= 0:
            notes.setdefault(i, []).append(f"чат вибухнув ({c} повідомлень за {int(CHAT_WIN)} с)")
    for i, ns in notes.items():
        segs[i]["text"] = f"{MARK} {'; '.join(dict.fromkeys(ns))}] {segs[i].get('text', '')}"
    return segs, len(notes)


def clip_signals(start: float, end: float, loud: Iterable[Tuple[float, float]] = (),
                 chat: Iterable[Tuple[float, int]] = ()) -> List[str]:
    """Pure. Which hints fall inside the clip: 'loud' (laughter, applause, shouts), 'chat'."""
    out = []
    if any(start <= t <= end for t, _ in loud):
        out.append("loud")
    if any(start - CHAT_WIN <= t <= end for t, _ in chat):
        out.append("chat")
    return out
