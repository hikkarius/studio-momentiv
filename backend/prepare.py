"""
backend/prepare.py — 9:16 files made in advance, only for the clips the author marked with «Підготувати».

The marked clips wait in a line and are rendered one at a time with a low priority, so «Скачати» gives them at once later.
A download never waits for this: a render the author asked for stops the one made in advance (author), and it is made
again when the download is over. Nothing starts by itself, and the line is not kept when the studio is closed.

A render the author asked for can be stopped too (asked, stop_asked): the page gives it a name of its own and says it
again with «Скасувати».
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterator, List, Optional, Sequence

from backend.preview_proxy import low_priority

log = logging.getLogger("shorts_core")
RETRY_SEC = 0.5


class Cancelled(Exception):
    """The render was stopped."""


class Job:
    """One render that can be stopped. ahead: it is made in advance, its ffmpeg runs with a low priority."""

    def __init__(self, project_id: str, clip_index: Optional[int], paths: Sequence[Path], ahead: bool = True):
        self.ahead = ahead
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
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          **(low_priority() if self.ahead else {}), **kw)
        try:
            out, err = self._proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.communicate()
            raise
        self.check()
        return subprocess.CompletedProcess(cmd, self._proc.returncode, out, err)

    @contextmanager
    def holding(self, lock: Any) -> Iterator[None]:
        """`with lock`, but a job stopped while it waits for its turn does not wait any more."""
        while not lock.acquire(timeout=0.2):
            self.check()
        try:
            self.check()
            yield
        finally:
            lock.release()


class Line:
    """The marked clips of one video."""

    def __init__(self, make: Callable[[int, Job], Any], free: Callable[[], bool]):
        self.make, self.free = make, free
        self.wait: List[int] = []  # the first one is in work
        self.total = 0
        self.failed: List[Dict[str, Any]] = []


_lock = threading.Lock()
_lines: Dict[str, Line] = {}
_job: Optional[Job] = None
_author = 0  # renders the author waits for right now
_working = False


_asked: Dict[str, List[Job]] = {}  # the page's name of a download -> its renders going on right now
_stopped: Deque[str] = deque(maxlen=200)  # one download is several requests: the ones after «Скасувати» do not start


@contextmanager
def asked(name: str, project_id: str, clip_index: int) -> Iterator[Job]:
    """A render the author waits for; stop_asked(name) stops it. No name: nothing can stop it."""
    job = Job(project_id, clip_index, [], ahead=False)
    with _lock:
        job.cancelled = bool(name) and name in _stopped
        if name:
            _asked.setdefault(name, []).append(job)
    try:
        job.check()
        yield job
        job.check()
    finally:
        with _lock:
            if name:
                _asked[name].remove(job)
                if not _asked[name]:
                    del _asked[name]


def stop_asked(name: str) -> None:
    with _lock:
        _stopped.append(name)
        jobs = list(_asked.get(name, []))
    for job in jobs:
        job.cancel()


def current() -> Optional[Job]:
    return _job


@contextmanager
def author(path: Path) -> Iterator[None]:
    """The author waits for this file: what is being made in advance stops, unless it is this very file."""
    global _author
    with _lock:
        _author += 1
        job = _job
    try:
        if job and str(path) not in job.paths:
            job.cancel()
        yield
    finally:
        with _lock:
            _author -= 1


def add(project_id: str, clips: Sequence[int], make: Callable[[int, Job], Any], free: Callable[[], bool]) -> None:
    """make(clip_index, job) renders a clip and names its files in job.paths; free(): may the next one start now."""
    global _working
    with _lock:
        line = _lines.get(project_id)
        if not line or not line.wait:
            _lines.pop(project_id, None)
            line = _lines[project_id] = Line(make, free)
        new = [i for i in dict.fromkeys(clips) if i not in line.wait]
        line.wait += new
        line.total += len(new)
        if new and not _working:
            _working = True
            threading.Thread(target=_work, daemon=True).start()


def stop(project_id: str) -> None:
    with _lock:
        _lines.pop(project_id, None)
        job = _job
    if job and job.project_id == project_id:
        job.cancel()


def state(project_id: str) -> Dict[str, Any]:
    with _lock:
        line = _lines.get(project_id)
        job = _job
        return {"now": job.clip_index if line and job and job.project_id == project_id else None,
                "wait": list(line.wait) if line else [], "total": line.total if line else 0,
                "failed": list(line.failed) if line else []}


def _work() -> None:
    global _job, _working
    while True:
        with _lock:
            line = next((x for x in _lines.values() if x.wait), None)
            if line is None:
                _working = False
                return
            project_id = next(k for k, x in _lines.items() if x is line)
        if not line.free():
            time.sleep(RETRY_SEC)
            continue
        with _lock:
            job = None
            if not _author and line.wait and _lines.get(project_id) is line:
                _job = job = Job(project_id, line.wait[0], [])
        if job is None:
            time.sleep(RETRY_SEC)
            continue
        error = None
        try:
            line.make(job.clip_index, job)
        except Exception as e:  # noqa: BLE001 - the page shows the reason, the other clips still go
            if not job.cancelled:
                error = str(getattr(e, "detail", e))
                log.warning("Clip %s was not made in advance: %s", job.clip_index, error)
        with _lock:
            _job = None
            if not job.cancelled and job.clip_index in line.wait:  # a cancelled one stays first in the line
                line.wait.remove(job.clip_index)
                if error:
                    line.failed.append({"clip_index": job.clip_index, "error": error})
