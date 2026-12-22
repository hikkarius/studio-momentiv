"""
«Легка копія» for watching: a 720p H.264 copy of a big (above 1080p, e.g. 4K AV1) source for the browser.

Playing and scrubbing a 4K AV1 file in the editor and drawing it on the 9:16 preview made the browser lag. The copy
is only for the eyes: the same timeline (same start, same length), a keyframe every 2 s for quick seeks. Clips,
faces and the finished videos are still made from the original, so the quality of what is downloaded stays the same.

Made once per video in the background, one at a time, at low priority; on an NVIDIA GPU it is decoded and encoded
there (minutes for an hour of 4K). Lives next to the project's other files: web_output/<id>/preview.mp4.
"""
from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Set

import hwdec
import timings
from backend import activity

log = logging.getLogger("shorts_core")

NAME = "preview.mp4"
HEIGHT = 720

_q: "queue.Queue[tuple[str, str]]" = queue.Queue()
_pending: Set[str] = set()
_failed: Set[str] = set()
_lock = threading.Lock()
_worker: Optional[threading.Thread] = None
_sizes: Dict[str, tuple] = {}


def path_for(project_dir: Path) -> Path:
    return Path(project_dir) / NAME


def ready(project_dir: Path) -> Optional[Path]:
    p = path_for(project_dir)
    return p if p.is_file() and p.stat().st_size > 1000 else None


def _size(source: str) -> tuple:
    key = os.path.abspath(source)
    if key not in _sizes:
        import vertical_render
        try:
            _sizes[key] = vertical_render.probe_size(source)
        except Exception:
            _sizes[key] = (0, 0)
    return _sizes[key]


def needed(source: str) -> bool:
    """Only sources above 1080p: a 1080p file plays fine as it is."""
    w, h = _size(source)
    return min(w, h) > 1080


def _low_priority() -> Dict:
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)}
    return {"preexec_fn": lambda: os.nice(10)}


def commands(source: str, out: str, gpu: bool) -> List[List[str]]:
    """ffmpeg commands to try, best first."""
    w, h = _size(source)
    th = HEIGHT
    tw = max(2, int(round(w * th / h / 2)) * 2) if w and h else -2
    if h and w and w < h:  # a vertical source: 720 is the width
        tw, th = HEIGHT, max(2, int(round(h * HEIGHT / w / 2)) * 2)
    av1 = hwdec.video_codec(source) == "av1"
    tail = ["-map", "0:v:0", "-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart", "-f", "mp4", out]
    nv = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "28", "-b:v", "0", "-maxrate", "5M",
          "-bufsize", "10M", "-g", "50", "-bf", "0", "-pix_fmt", "yuv420p"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-g", "50", "-pix_fmt", "yuv420p"]
    head = ["ffmpeg", "-y", "-v", "error", "-nostdin"]
    cmds = []
    tries = hwdec.decode_tries(source)
    gpu_dec = "-hwaccel" in tries[0]  # off when this GPU can't decode the codec (AV1 before RTX 30xx)
    if gpu:
        if gpu_dec:  # all on the GPU: decode, scale, encode
            cmds.append([*head, "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", *(["-c:v", "av1"] if av1 else []),
                         "-i", source, "-vf", f"scale_cuda={tw}:{th}:format=nv12", *nv, *tail])
        cmds.append([*head, *tries[0], "-i", source, "-vf", f"scale={tw}:{th}", *nv, *tail])
    for dec in tries[(1 if gpu_dec else 0):]:
        cmds.append([*head, *dec, "-i", source, "-vf", f"scale={tw}:{th}", *x264, *tail])
    return cmds


def make(source: str, out_path: Path, gpu: bool = False, task=None) -> Optional[Path]:
    """Makes the copy (a 3 s trial first picks the way that works here). Returns its path or None."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in out_path.parent.glob(f"tmp_*_{out_path.name}"):  # halves left by a run that was cut short
        try:
            stale.unlink()
        except OSError:  # still open: someone is writing it
            pass
    tmp = out_path.with_name(f"tmp_{uuid.uuid4().hex[:6]}_{out_path.name}")
    progress = tmp.with_suffix(".txt")
    try:
        from utils import get_video_duration
        dur = get_video_duration(source) or 3600.0
    except Exception:
        dur = 3600.0
    try:
        for cmd in commands(source, str(tmp), gpu):
            trial = cmd[:cmd.index("-i")] + ["-t", "3"] + cmd[cmd.index("-i"):]
            try:
                ok = subprocess.run(trial, capture_output=True, timeout=120).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            if not ok:
                continue
            if task is not None:
                cmd = [cmd[0], *task.watch_ffmpeg(progress, dur), *cmd[1:]]
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=int(dur * 3) + 600, **_low_priority())
            except (OSError, subprocess.SubprocessError) as e:
                log.warning(f"Preview copy failed: {e}")
                continue
            if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
                os.replace(tmp, out_path)
                return out_path
            log.warning("Preview copy failed: " + proc.stderr.decode("utf-8", "replace")[-300:])
        return None
    finally:
        for f in (tmp, progress):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


def on_battery() -> bool:
    """True when the laptop runs on battery. False on other systems or when the status is unknown."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class _Status(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

        st = _Status()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return False
        return st.ACLineStatus == 0  # 1 = plugged in, 255 = unknown
    except Exception:
        return False


def _process(source: str, out: str) -> None:
    try:
        if on_battery():  # not a failure: a later request() after plugging in tries again
            log.info("Preview copy postponed: the laptop is on battery")
            return
        from state import app_state
        gpu = app_state.get_gpu_capabilities().has_nvenc
        if os.path.exists(source) and not ready(Path(out).parent):
            import time
            t = time.time()
            with activity.running("copy", "Роблю легку копію 4K для плавного перегляду", project_id=Path(out).parent.name) as task:
                made = make(source, Path(out), gpu=gpu, task=task)
            if made:
                timings.record("preview_copy_4k", time.time() - t, f"{'NVENC' if gpu else 'CPU'}, {out}")
            else:
                timings.record("preview_copy_4k", time.time() - t, f"{'NVENC' if gpu else 'CPU'}, {out}", failed=True)
                with _lock:
                    _failed.add(out)
    except Exception as e:  # never let the worker die
        log.warning(f"Preview copy error: {e}")
    finally:
        with _lock:
            _pending.discard(out)


def _loop() -> None:
    while True:
        source, out = _q.get()
        _process(source, out)


def building(project_dir: Path) -> bool:
    """True while the light copy of this video is waiting in the line or being made (the editor tells the user)."""
    with _lock:
        return str(path_for(project_dir)) in _pending


def request(source: str, project_dir: Path) -> None:
    """Queues the copy for this video if it needs one and has none yet (cheap to call often)."""
    global _worker
    if not source or not os.path.exists(source) or ready(project_dir) or not needed(source):
        return
    out = str(path_for(project_dir))
    with _lock:
        if out in _pending or out in _failed:
            return
        _pending.add(out)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, name="PreviewCopy", daemon=True)
            _worker.start()
    _q.put((source, out))
