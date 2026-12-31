"""
pauses.py — «Прибрати паузи»: find long silences inside a clip and cut them out (jump cut).

How a pause is found:
  1. the clip audio is read as loudness levels (50 per second) with ffmpeg;
  2. quiet runs longer than min_gap are pauses (the threshold adapts to each clip's own noise floor),
     because Whisper often stretches a word's end over the silence after it, so word gaps alone miss them;
  3. a run that contains the start of a word is skipped: someone is (quietly) speaking there;
  4. without audio levels, gaps between words are used instead.
Each pause keeps `keep` seconds of silence so the speech does not glue together.

Cuts are stored on the clip as absolute seconds [[a, b], ...]. All functions here are pure except
audio_levels() and render_with_cuts(), which call ffmpeg.
"""
from __future__ import annotations

import logging
import math
import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from hwdec import run_decoding, frames_to_cpu
from utils import clean_metadata_args

log = logging.getLogger("shorts_core")

LEVEL_RATE = 50          # loudness values per second
DEFAULT_MIN_GAP = 0.6    # pauses longer than this are cut
KEEP = 0.2               # silence left in place of a cut pause
# «Темп» in the editor: (min_gap, keep) — calm keeps more air, dense cuts tighter
TEMPOS = {"calm": (1.0, 0.3), "normal": (0.6, 0.2), "dense": (0.4, 0.1)}
EDGE = 0.25              # never cut this close to the clip bounds
MIN_CUT = 0.15           # a cut shorter than this is not worth a jump
SMOOTH = 0.16            # crossfade at each cut (s); it overlaps into the removed pause, timing stays

Cut = Tuple[float, float]


# ─── Audio levels ─────────────────────────────────────────────────────────────

def audio_levels(source: str, start: float, end: float, rate: int = LEVEL_RATE, timeout: int = 60) -> List[float]:
    """Loudness (dBFS) of the audio between start and end, `rate` values per second. [] when there is no audio."""
    import numpy as np

    sr = 8000
    dur = max(0.1, end - start)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", os.path.abspath(source), "-t", f"{dur:.3f}",
           "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning(f"Audio levels failed: {e}")
        return []
    if proc.returncode != 0 or not proc.stdout:
        return []
    pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    hop = sr // rate
    # ffmpeg's resampler can return a few samples less than asked; pad that tail so the wave
    # keeps exactly `rate` values per second and stays aligned with the time ruler.
    want = int(round(dur * rate)) * hop
    if 0 < want - len(pcm) < 2 * hop:
        pcm = np.pad(pcm, (0, want - len(pcm)), mode="edge")
    n = len(pcm) // hop
    if n == 0:
        return []
    frames = pcm[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1)) + 1e-6
    return [round(float(v), 1) for v in 20 * np.log10(rms)]


def silence_threshold(levels: Sequence[float]) -> float:
    """dB below which a frame counts as silence: a bit above this clip's own noise floor."""
    import numpy as np

    arr = np.asarray(levels, dtype=float)
    floor = float(np.percentile(arr, 10))
    loud = float(np.percentile(arr, 90))
    return floor + max(6.0, 0.35 * (loud - floor))


def has_dynamics(levels: Sequence[float], min_db: float = 10.0) -> bool:
    """True when loud and quiet parts differ enough for the audio to show pauses."""
    import numpy as np

    arr = np.asarray(levels, dtype=float)
    return float(np.percentile(arr, 90) - np.percentile(arr, 10)) >= min_db


# ─── Finding pauses ───────────────────────────────────────────────────────────

def _word_starts(words: Optional[Sequence[Dict[str, Any]]], lo: float, hi: float) -> List[float]:
    out = []
    for w in words or []:
        try:
            s = float(w["start"])
        except (KeyError, TypeError, ValueError):
            continue
        if lo <= s <= hi and str(w.get("word", "")).strip():
            out.append(s)
    return sorted(out)


def _trim_run(a: float, b: float, keep: float) -> Optional[Cut]:
    a2, b2 = round(a + keep / 2, 2), round(b - keep / 2, 2)
    return (a2, b2) if b2 - a2 >= MIN_CUT else None


def find_pauses(
    start: float,
    end: float,
    levels: Optional[Sequence[float]] = None,
    words: Optional[Sequence[Dict[str, Any]]] = None,
    min_gap: float = DEFAULT_MIN_GAP,
    keep: float = KEEP,
    rate: int = LEVEL_RATE,
) -> List[Cut]:
    """
    Pauses inside [start, end] longer than min_gap, as absolute cuts (each leaves `keep` s of silence).
    `levels` are the clip's loudness values from `start`; without them, gaps between words are used.
    """
    lo, hi = start + EDGE, end - EDGE
    starts = _word_starts(words, start, end)
    cuts: List[Cut] = []
    if levels and not has_dynamics(levels):
        levels = None  # flat sound (music bed, constant noise): the audio can't tell speech from pause
    if levels:
        thr = silence_threshold(levels)
        quiet = [v < thr for v in levels]
        i = 0
        while i < len(quiet):
            if not quiet[i]:
                i += 1
                continue
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            a, b = start + i / rate, start + j / rate
            a, b = max(a, lo), min(b, hi)
            if b - a >= min_gap:
                cut = _trim_run(a, b, keep)
                # a word starting inside means quiet speech, not a pause
                if cut and not any(cut[0] + 0.05 < s < cut[1] - 0.05 for s in starts):
                    cuts.append(cut)
            i = j
    else:
        ws = sorted(
            ((float(w["start"]), float(w["end"])) for w in (words or []) if "start" in w and "end" in w),
            key=lambda x: x[0],
        )
        ws = [w for w in ws if w[1] > start and w[0] < end]
        for (s0, e0), (s1, _e1) in zip(ws, ws[1:]):
            a, b = max(e0, lo), min(s1, hi)
            if b - a >= min_gap:
                cut = _trim_run(a, b, keep)
                if cut:
                    cuts.append(cut)
    return cuts


def normalize_cuts(raw: Any, start: float, end: float) -> List[Cut]:
    """Cleans cuts from the UI/DB: inside the clip, sorted, merged, not too short."""
    out: List[Cut] = []
    for c in raw or []:
        try:
            a, b = float(c[0]), float(c[1])
        except (TypeError, ValueError, IndexError):
            continue
        a, b = max(a, start + 0.05), min(b, end - 0.05)
        if b - a >= MIN_CUT:
            out.append((round(a, 2), round(b, 2)))
    out.sort()
    merged: List[Cut] = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def with_removed(cuts: Any, pieces: Any, start: float, end: float) -> List[Cut]:
    """The cuts of a clip together with the pieces its author deleted. Unlike a pause, a deleted piece may reach the very
    edge of the clip (a border between two parts moved into it): then not even a frame of it stays."""
    out = normalize_cuts([*(cuts or []), *(pieces or [])], start, end)
    if out and any(float(a) <= start for a, _ in pieces or []) and out[0][0] <= start + 0.06:
        out[0] = (round(start, 2), out[0][1])
    if out and any(float(b) >= end for _, b in pieces or []) and out[-1][1] >= end - 0.06:
        out[-1] = (out[-1][0], round(end, 2))
    return out


def outside(cuts: Sequence[Cut], pieces: Sequence[Sequence[float]]) -> List[Cut]:
    """The cuts without what lies inside deleted pieces: a pause there is gone already and must not be counted."""
    out = [tuple(c) for c in cuts]
    for x, y in pieces:
        out = [q for a, b in out for q in ((a, min(b, x)), (max(a, y), b)) if q[1] - q[0] >= MIN_CUT]
    return [(round(a, 2), round(b, 2)) for a, b in out]


# ─── Timeline after cutting ───────────────────────────────────────────────────

def removed(cuts: Sequence[Cut]) -> float:
    return round(sum(b - a for a, b in cuts), 2)


def kept_segments(start: float, end: float, cuts: Sequence[Cut]) -> List[Cut]:
    """Parts of [start, end] that stay, as absolute seconds."""
    segs, t = [], start
    for a, b in cuts:
        if a > t:
            segs.append((t, a))
        t = max(t, b)
    if end > t:
        segs.append((t, end))
    return segs


def map_time(t_rel: float, cuts_rel: Sequence[Cut]) -> Optional[float]:
    """Clip-relative time → time in the cut clip; None when t falls inside a cut."""
    shift = 0.0
    for a, b in cuts_rel:
        if t_rel >= b:
            shift += b - a
        elif t_rel > a:
            return None
        else:
            break
    return t_rel - shift


def map_time_clamped(t_rel: float, cuts_rel: Sequence[Cut]) -> float:
    """Like map_time, but a time inside a cut lands on the cut point."""
    shift = 0.0
    for a, b in cuts_rel:
        if t_rel >= b:
            shift += b - a
        elif t_rel > a:
            return a - shift
        else:
            break
    return t_rel - shift


def relative(cuts: Sequence[Cut], start: float) -> List[Cut]:
    return [(round(a - start, 3), round(b - start, 3)) for a, b in cuts]


def remap_words(words: Sequence[Dict[str, Any]], cuts_rel: Sequence[Cut]) -> List[Dict[str, Any]]:
    """
    Clip-relative words → the cut timeline. A word that lies inside a cut is dropped.
    A word that starts inside a cut but ends after it is kept and starts at the join: speech recognition
    sometimes stretches a word over the silence before it, and that silence is what the cut removed.
    """
    out = []
    for w in words:
        s = map_time(float(w["start"]), cuts_rel)
        if s is None:
            if map_time(float(w["end"]), cuts_rel) is None:
                continue
            s = map_time_clamped(float(w["start"]), cuts_rel)
        e = map_time_clamped(float(w["end"]), cuts_rel)
        out.append({**w, "start": round(s, 3), "end": round(max(s + 0.05, e), 3)})
    return out


def cuts_key(cuts: Sequence[Cut]) -> str:
    """Short stable tag of a cut list for cache file names ('' when there are none)."""
    if not cuts:
        return ""
    import hashlib

    # SMOOTH and the word-remap version are part of the key, so older cut renders are made again
    # (v2: words stretched over a cut pause are no longer missing from the subtitles;
    #  crop-v3: the 9:16 camera is planned on the cut timeline and cropped per piece)
    return hashlib.sha1(repr(([(round(a, 2), round(b, 2)) for a, b in cuts], SMOOTH, "words-v2", "crop-v3")).encode()).hexdigest()[:8]


# ─── Rendering ────────────────────────────────────────────────────────────────

def has_audio(source: str, timeout: int = 20) -> bool:
    try:
        proc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                               "-of", "csv=p=0", os.path.abspath(source)], capture_output=True, text=True, timeout=timeout)
        return bool(proc.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return True


READ_MARGIN = 1.0  # s of the source read after the clip's end, so that its last frames are surely there


def source_fps(source: str) -> str:
    """The source's frame rate as ffmpeg writes it («30000/1001»); 30 when unreadable."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                              "-of", "csv=p=0", source], capture_output=True, text=True, timeout=20).stdout.strip()
        num, _, den = out.partition("/")
        if float(num) > 0 and float(den or 1) > 0:
            return out
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "30"


def steady_filter(source: str, start: float, dur: float) -> str:
    """Filter that puts the source's frames back on an even grid; "" when their times are not a steady rate.

    YouTube files keep frame times in whole milliseconds (33, 67, 100). When a clip starts half a frame off (1.15 s at
    30 fps), that rounding throws the fps filter now to one side, now to the other: every third frame is shown twice and
    the next one is lost, so the picture judders. On the even grid all frames fall on the same side."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", f"{max(0.0, start):.3f}%+{min(dur, 90.0):.3f}",
                              "-show_entries", "stream=r_frame_rate,avg_frame_rate:packet=pts_time", "-of", "json", source],
                             capture_output=True, text=True, timeout=60).stdout
        data = json.loads(out)
        times = sorted(float(p["pts_time"]) for p in data.get("packets") or [] if "pts_time" in p)
        stream = data["streams"][0]
        for rate in dict.fromkeys((stream["r_frame_rate"], stream["avg_frame_rate"])):
            num, _, den = rate.partition("/")
            fps = float(num) / float(den or 1)
            if len(times) < 3 or not 5 <= fps <= 130:
                continue
            steps = [(t - times[0]) * fps for t in times]
            if all(abs(s - round(s)) < 0.15 for s in steps) and all(round(b) > round(a) for a, b in zip(steps, steps[1:])):
                # 1/90000 s holds the frame times of 24, 25, 30, 60 and 29.97 fps exactly
                return f"settb=1/90000,setpts='STARTPTS+round(round((PTS-STARTPTS)*TB*{rate})/({rate})/TB)'"
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ZeroDivisionError, subprocess.SubprocessError):
        pass
    return ""


def on_grid(graph: str, steady: str) -> str:
    """The graph (which reads the source as [0:v]) with steady_filter's text put where the frames come in."""
    return f"[0:v]{steady}[grid];" + graph.replace("[0:v]", "[grid]") if steady else graph


def _timeline(segments_rel: Sequence[Cut], starts: Sequence[float], edge: Sequence[float], fps: str) -> str:
    """Filter that turns the source into the finished timeline. edge[k]: how much later than join k it changes the piece
    (starts: where each piece starts on the finished timeline, and its end)."""
    n = len(segments_rel)
    keep, shift, before = [], "", 0.0
    for k, (a, b) in enumerate(segments_rel):
        lo = a + edge[k - 1] if k else a
        hi = b + edge[k] if k < n - 1 else b
        # half a millisecond early: a frame exactly on the edge must fall on one side in select and in setpts alike
        lo, hi = lo - 0.0005, hi - 0.0005 if k < n - 1 else hi
        keep.append(f"gte(t,{lo:.4f})*lt(t,{hi:.4f})")
        step = a - starts[k] - before
        before += step
        shift += f"+{step:.3f}*gte(T,{lo:.4f})"
    return f"select='{'+'.join(keep)}',settb=1/90000,setpts='PTS-({shift[1:]})/TB',fps={fps},trim=end={starts[-1] + 0.1:.3f}"


def _framed_joins(segments_rel: Sequence[Cut], ext: Sequence[float], fps: str, vin: str,
                  frame: Callable[[int, float, str], str], marks: Sequence[float]) -> str:
    """
    [vin] → [cv] like _smooth_joins, for a picture framed differently along the clip («Авто»): frame(k, at, tag) is the
    filter (unlabelled input and output, yuv420p of one size) for frames of piece k around the finished-timeline moment
    at; the frames carry their finished-timeline time. marks: the moments inside the pieces where that filter changes.
    The finished timeline is cut into stretches with one framing each, and joined again. The late and the early copy are
    both framed only in the few frames of a crossfade, everything else is framed once and never mixed.
    """
    n = len(segments_rel)
    starts = [0.0]
    for a, b in segments_rel:
        starts.append(starts[-1] + b - a)
    num, _, den = fps.partition("/")
    rate = float(num) / float(den or 1)

    def between(t: float) -> float:
        """t moved to the middle between two frames (a frame right at t comes after it): the fps filter then can't
        carry a frame over the edge."""
        return (math.ceil(t * rate - 1e-6) - 0.5) / rate

    spans: List[Tuple[float, float, int, int]] = []  # from, to, piece, frames of the crossfade into the next piece (0: none)
    late, early, pos = [], [], 0.0
    for k in range(n):
        last = k == n - 1
        end = starts[k + 1]
        # a crossfade takes at most half of a piece: two of them must not meet inside a very short one (its frames would be
        # shown twice and the picture would fall behind the sound)
        half = 0.0 if last or ext[k] < 0.02 else min(ext[k], *((b - a) / 2 for a, b in segments_rel[k:k + 2]))
        t0, t1 = (end + 1.0,) * 2 if last else (between(end - half), between(end + half))
        steps = round((t1 - t0) * rate)
        for m in [*sorted({between(m) for m in marks if pos + 0.5 / rate < between(m) < t0 - 0.5 / rate}), t0]:
            if m > pos:
                spans.append((pos, m, k, 0))
                pos = m
        if steps:
            spans.append((t0, t1, k, steps))
            pos = t1
        if not last:
            late.append(t1 - end)
            early.append(t0 - end)
    fades = [j for j, s in enumerate(spans) if s[3]]
    src = f"[{vin}]" if not fades else "[pl]"
    parts = [f"[{vin}]split=2[pl][pe]"] if fades else []
    parts.append(f"{src}{_timeline(segments_rel, starts, late, fps)},split={len(spans)}" + "".join(f"[l{j}]" for j in range(len(spans))))
    if fades:
        parts.append(f"[pe]{_timeline(segments_rel, starts, early, fps)},split={len(fades)}" + "".join(f"[e{j}]" for j in fades))
    for j, (t0, t1, k, steps) in enumerate(spans):
        # trim rounds its times to whole frames: give it the first frame after each edge, not the edge between two frames
        first = 0.0 if j == 0 else t0 + 0.5 / rate
        cut = f"trim=start={first:.6f}:end={t1 + 0.5 / rate:.6f},"
        if not steps:
            # the first stretch keeps its times: a clip that starts between two frames has its first one a little later
            # than 0, and moved to 0 it would carry the whole picture a frame ahead of the sound
            zero = "null" if j == 0 else "setpts=PTS-STARTPTS"
            parts.append(f"[l{j}]{cut}{frame(k, (t0 + min(t1, starts[-1])) / 2, f's{j}')},{zero}[o{j}]")
            continue
        parts.append(f"[l{j}]{cut}{frame(k, t0, f's{j}')},setpts=PTS-STARTPTS[b{j}x0]")
        parts.append(f"[e{j}]{cut}{frame(k + 1, t1, f'n{j}')},setpts=PTS-STARTPTS,split={steps}" + "".join(f"[n{j}x{i}]" for i in range(steps)))
        for i in range(steps):  # frame i of the crossfade: a fixed mix, see _smooth_joins
            out = f"o{j}" if i == steps - 1 else f"b{j}x{i + 1}"
            parts.append(f"[b{j}x{i}][n{j}x{i}]blend=all_mode=normal:all_opacity={1 - (i + 0.5) / steps:.4f}:"
                         f"enable='gte(t,{(i - 0.5) / rate:.5f})*lt(t,{(i + 0.5) / rate:.5f})'[{out}]")
    # every stretch holds exactly its frames, so they are simply numbered: concat doesn't know how long a single frame lasts
    parts.append("".join(f"[o{j}]" for j in range(len(spans)))
                 + f"concat=n={len(spans)}:v=1:a=0,setpts='STARTPTS+round(N/({fps})/TB)'[cv]")
    return ";".join(parts)


def _smooth_joins(segments_rel: Sequence[Cut], ext: Sequence[float], fps: str, vin: str) -> str:
    """
    [vin] → [cv]: the kept pieces with a crossfade of 2 * ext[k] seconds at join k; the same picture as an xfade chain.
    xfade only works in 4:4:4, so ffmpeg converted every frame of the clip for the sake of a few at the joins, and one
    removed pause made the whole render ~1.6 times slower. Here two copies of the finished timeline are made, one that
    leaves a piece late (after the crossfade) and one that enters the next piece early (before it). They are the same
    frames everywhere but at the joins, and only there are they mixed; all the other frames pass untouched.
    The caller limits both the input (READ_MARGIN: no frame after the last piece gets through select, so ffmpeg would
    read the video to its very end waiting for one) and the output (the last frame is held a moment longer here).
    """
    n = len(segments_rel)
    starts = [0.0]  # where each piece starts on the finished timeline
    for a, b in segments_rel:
        starts.append(starts[-1] + b - a)

    num, _, den = fps.partition("/")
    rate = float(num) / float(den or 1)
    # the frame rate filter moves a frame by up to half a frame: the late one leaves that much sooner, or a frame of the
    # old piece could land just after its crossfade
    late = [max(0.0, e - 0.5 / rate) for e in ext]
    early = [-e for e in ext]

    def timeline(edge: Sequence[float]) -> str:
        return _timeline(segments_rel, starts, edge, fps)

    joins = [(starts[k + 1] - ext[k], 2 * ext[k]) for k in range(n - 1) if ext[k] >= 0.02]
    steps = max(2, math.ceil(max(d for _t0, d in joins) * rate))  # one per frame of a crossfade
    parts = [f"[{vin}]format=yuv420p,split=2[pl][pe]", f"[pl]{timeline(late)}[j0]",
             f"[pe]{timeline(early)},split={steps}" + "".join(f"[e{i}]" for i in range(steps))]
    for i in range(steps):  # step i of every crossfade: a fixed mix (a per-pixel formula of time is ~10 times slower)
        when = "+".join(f"gte(t,{t0 + d * i / steps:.4f})*lt(t,{t0 + d * (i + 1) / steps:.4f})" for t0, d in joins)
        out = "cv" if i == steps - 1 else f"j{i + 1}"
        parts.append(f"[j{i}][e{i}]blend=all_mode=normal:all_opacity={1 - (i + 0.5) / steps:.4f}:enable='{when}'[{out}]")
    return ";".join(parts)


def concat_filter(segments_rel: Sequence[Cut], audio: bool, vin: str = "0:v", ain: str = "0:a",
                  smooth: float = SMOOTH, frame: Optional[Callable[[int, float, str], str]] = None,
                  marks: Sequence[float] = (), fps: Optional[str] = None) -> str:
    """
    filter_complex part that keeps only segments_rel of the input and joins them into [cv] (+ [ca]).
    smooth > 0: each join is a short crossfade (picture and sound) instead of a hard jump. Both sides
    borrow half of it from the removed pause, so the speech lands at exactly the same moments as with
    a hard cut and the subtitles stay in sync. smooth = 0: plain concat.
    frame, marks: the 9:16 framing of «Авто», done on the way (see _framed_joins, vertical_render.segment_frames); needs fps.
    The input is split explicitly (split/asplit): naming [0:v] once per piece makes ffmpeg queue every decoded
    frame for each piece, which on a 4K source fills gigabytes of memory in seconds.
    fps: the source's frame rate ("30000/1001"). With it the picture is joined by _smooth_joins
    instead of xfade, several times cheaper.
    """
    n = len(segments_rel)
    head = []
    if n > 1:
        head.append(f"[{vin}]split={n}" + "".join(f"[pv{k}]" for k in range(n)))
        if audio:
            head.append(f"[{ain}]asplit={n}" + "".join(f"[pa{k}]" for k in range(n)))
    vsrc = (lambda k: f"pv{k}") if n > 1 else (lambda k: vin)
    asrc = (lambda k: f"pa{k}") if n > 1 else (lambda k: ain)
    # half-overlap at each join, never more than half of the removed gap
    ext = [0.0] * max(0, n - 1)
    if smooth > 0:
        for k in range(n - 1):
            gap = segments_rel[k + 1][0] - segments_rel[k][1]
            ext[k] = round(max(0.0, min(smooth / 2, gap / 2 - 0.01)), 3)
    framed = _framed_joins(segments_rel, ext, fps or "30", vin, frame, marks) if frame else ""
    if not framed and (n < 2 or not any(e >= 0.02 for e in ext)):
        parts, ins = list(head), []
        for k, (a, b) in enumerate(segments_rel):
            parts.append(f"[{vsrc(k)}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{k}]")
            ins.append(f"[v{k}]")
            if audio:
                parts.append(f"[{asrc(k)}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{k}]")
                ins.append(f"[a{k}]")
        parts.append("".join(ins) + f"concat=n={n}:v=1:a={1 if audio else 0}[cv]" + ("[ca]" if audio else ""))
        return ";".join(parts)

    fast = bool(framed) or fps is not None
    if fast:
        head = [framed or _smooth_joins(segments_rel, ext, fps, vin), *head[1:]]
    parts, lens = list(head), []
    for k, (a, b) in enumerate(segments_rel):
        a2 = a - (ext[k - 1] if k > 0 else 0.0)
        b2 = b + (ext[k] if k < n - 1 else 0.0)
        lens.append(b2 - a2)
        if not fast:
            parts.append(f"[{vsrc(k)}]trim=start={a2:.3f}:end={b2:.3f},setpts=PTS-STARTPTS,settb=AVTB[v{k}]")
        if audio:
            parts.append(f"[{asrc(k)}]atrim=start={a2:.3f}:end={b2:.3f},asetpts=PTS-STARTPTS[a{k}]")
    if n == 1 and audio:
        parts.append("[a0]anull[ca]")
    vprev, aprev, total = "v0", "a0", lens[0]
    for k in range(1, n):
        d = 2 * ext[k - 1]
        vout = "cv" if k == n - 1 else f"vx{k}"
        aout = "ca" if k == n - 1 else f"ax{k}"
        if d >= 0.04:
            if not fast:
                parts.append(f"[{vprev}][v{k}]xfade=transition=fade:duration={d:.3f}:offset={total - d:.3f}[{vout}]")
            if audio:
                parts.append(f"[{aprev}][a{k}]acrossfade=d={d:.3f}:c1=tri:c2=tri[{aout}]")
        else:
            if not fast:
                parts.append(f"[{vprev}][v{k}]concat=n=2:v=1:a=0[{vout}]")
            if audio:
                parts.append(f"[{aprev}][a{k}]concat=n=2:v=0:a=1[{aout}]")
            d = 0.0
        total += lens[k] - d
        vprev, aprev = vout, aout
    return ";".join(parts)


def render_with_cuts(source: str, start: float, end: float, cuts: Sequence[Cut], output_path: str,
                     has_nvenc: bool = False, timeout: int = 600, mute_filter: str = "", task: Any = None, job: Any = None) -> str:
    """The plain 16:9 clip exactly from start to end, with the pauses (if any) taken out (re-encoded, high quality). mute_filter: ffmpeg audio filter that silences words (output timeline).
    task: the backend.activity.Task that shows the percent. job: the backend.prepare.Job that can stop it."""
    segs = relative(kept_segments(start, end, cuts), start)
    audio = has_audio(source)
    filters = [concat_filter(segs, audio, fps=source_fps(source)), concat_filter(segs, audio, smooth=0)]
    steady = steady_filter(source, start, end - start)
    filters = [on_grid(f, steady) for f in filters]
    if audio and mute_filter:
        filters = [f + f";[ca]{mute_filter}[cam]" for f in filters]
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"tmp_{uuid.uuid4().hex[:6]}_{out.name}")
    prog = tmp.with_suffix(".progress")
    progress = task.watch_ffmpeg(prog.resolve(), sum(b - a for a, b in segs)) if task is not None else []
    encoders = [["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]]
    if has_nvenc:
        encoders.insert(0, ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "12M", "-pix_fmt", "yuv420p"])
    last = ""
    try:
        for fc, enc in ((f, e) for f in dict.fromkeys(filters) for e in encoders):
            cmd = lambda hw, fc=fc, enc=enc: [
                "ffmpeg", "-y", "-v", "error", *progress, *hw, "-ss", f"{start:.3f}", "-t", f"{end - start + READ_MARGIN:.3f}", "-i", os.path.abspath(source),
                "-t", f"{sum(b - a for a, b in segs):.3f}",
                "-filter_complex", frames_to_cpu(hw, fc), "-map", "[cv]", *(["-map", "[cam]" if mute_filter else "[ca]", "-c:a", "aac", "-b:a", "192k"] if audio else []),
                *enc, "-movflags", "+faststart", *clean_metadata_args(), str(tmp.resolve())]
            proc = run_decoding(cmd, timeout=timeout, source=source, gpu_scale=True, job=job, text=True, encoding="utf-8", errors="replace")
            if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
                os.replace(tmp, out)
                return str(out)
            last = (proc.stderr or "")[-400:]
            log.warning(f"Cut render with {enc[1]} failed: {last}")
        raise RuntimeError("Не вдалося зібрати кліп: " + last.strip()[-300:])
    finally:
        for f in (tmp, prog):
            if f.exists():
                try:
                    f.unlink()
                except OSError:
                    pass
