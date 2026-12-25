"""
backend/prepare.py — 9:16 files made in advance, while the author works on.

The page tells every few seconds which video is open (POST /api/projects/{id}/prepare). A clip «В роботі» whose settings
have not changed for QUIET_SEC is rendered then, one at a time and with a low priority, so «Скачати» gives it at once.
A download never waits for this: a render the author asked for stops the one made in advance (give_way).
"""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.preview_proxy import low_priority

log = logging.getLogger("shorts_core")
QUIET_SEC = 20.0


class Cancelled(Exception):
    """The render made in advance was stopped."""


class Job:
    """One render made in advance: its ffmpeg runs with a low priority and can be stopped."""

    def __init__(self, project_id: str, clip_index: int, paths: Sequence[Path]):
        self.project_id, self.clip_index, self.paths = project_id, clip_index, [str(p) for p in paths]
        self.cancelled = False
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled()

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            if self._proc and self._proc.poll() is None:
                self._proc.kill()

    def run(self, cmd: List[str], timeout: int, **kw: Any) -> subprocess.CompletedProcess:
        """Like subprocess.run(capture_output=True)."""
        with self._lock:
            self.check()
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **low_priority(), **kw)
        try:
            out, err = self._proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.communicate()
            raise
        self.check()
        return subprocess.CompletedProcess(cmd, self._proc.returncode, out, err)


_lock = threading.Lock()
_job: Optional[Job] = None
_seen: Dict[Tuple[str, int], Tuple[Tuple[str, ...], float]] = {}  # the files a clip needs now, and since when they are these
_failed: set = set()  # files that could not be made: not tried again and again


def current() -> Optional[Job]:
    return _job


def give_way(path: Path) -> None:
    """The author asked for this file: what is being made in advance stops, unless it is this very file."""
    job = _job
    if job and str(path) not in job.paths:
        job.cancel()


def on_battery() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte), ("saver", ctypes.c_byte),
                    ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    s = Status()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))) and s.ac == 0


def tick(project_id: str, clips: Sequence[Tuple[int, List[Path]]], open_clip: Optional[int], free: Callable[[], bool],
         make: Callable[[int, Job], Any], now: Optional[float] = None) -> Dict[str, Any]:
    """clips: (clip_index, the files it needs with its settings now), the best first. free(): is the computer free for this.
    make(clip_index, job) renders it. Returns which clips are ready and which one is being made."""
    global _job
    now = time.monotonic() if now is None else now
    ready, wait = [], []
    for idx, paths in clips:
        names = tuple(str(p) for p in paths)
        if all(p.exists() for p in paths):
            ready.append(idx)
            continue
        key = (project_id, idx)
        if _seen.get(key, ((), 0.0))[0] != names:
            _seen[key] = (names, now)
        if now - _seen[key][1] >= QUIET_SEC and not _failed.intersection(names):
            wait.append((idx != open_clip, idx, paths))
    job = _job
    if job and job.project_id == project_id:
        mine = next((paths for idx, paths in clips if idx == job.clip_index), None)
        if mine is None or [str(p) for p in mine] != job.paths:  # changed or left «В роботі» meanwhile: nobody needs this file
            job.cancel()
    wait.sort(key=lambda w: w[0])  # the open clip first, it is the likeliest to be downloaded
    if wait and free():
        with _lock:
            if _job is None:
                _, idx, paths = wait[0]
                _job = job = Job(project_id, idx, paths)
                threading.Thread(target=_work, args=(job, make), daemon=True).start()
    job = _job
    return {"ready": ready, "now": job.clip_index if job and job.project_id == project_id else None}


def _work(job: Job, make: Callable[[int, Job], Any]) -> None:
    global _job
    try:
        make(job.clip_index, job)
    except Cancelled:
        pass
    except Exception as e:  # noqa: BLE001 - «Скачати» will show the reason; here it is only not made in advance
        if not job.cancelled:
            _failed.update(job.paths)
            log.warning("Clip %s was not made in advance: %s", job.clip_index, getattr(e, "detail", e))
    finally:
        with _lock:
            _job = None
