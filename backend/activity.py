"""
backend/activity.py — what the studio is doing right now, for the one line «Зараз: …» at the top of the screen.

Long work announces itself with `running(...)`; the line comes with the queue answer the page already polls
(GET /api/queue, field «activity»), so there is no extra thread and no extra poll. Only shows, never changes the work.
"""
from __future__ import annotations

import itertools
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

_lock = threading.Lock()
_items: Dict[int, "Task"] = {}
_ids = itertools.count(1)
_OUT_TIME = re.compile(rb"out_time_us=(\d+)")


class Task:
    def __init__(self, kind: str, text: str, **extra: Any):
        self.kind, self.text, self.extra = kind, text, extra
        self.started = time.time()
        self._file: Optional[Path] = None
        self._seconds = 0.0

    def watch_ffmpeg(self, progress_file: Path, seconds: float) -> List[str]:
        """Options for an ffmpeg run that gives `seconds` of video: it writes its progress to this file (nothing to
        read while it runs, the output stays the same) and percent() looks there."""
        self._file, self._seconds = Path(progress_file), float(seconds)
        return ["-nostats", "-progress", str(progress_file)]

    def percent(self) -> Optional[int]:
        """0-99, or None while it is unknown (100 is said by the work being over)."""
        if not self._file or self._seconds <= 0:
            return None
        try:
            with open(self._file, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 2000))
                found = _OUT_TIME.findall(f.read())
        except OSError:  # not written yet, or already cleaned up
            return None
        return min(99, int(int(found[-1]) / 1e6 / self._seconds * 100)) if found else None


@contextmanager
def running(kind: str, text: str, **extra: Any) -> Iterator[Task]:
    """kind: render | ahead (a 9:16 made in advance) | faces | copy | backup | cleanup. extra goes to the page as it is (project_id, clip_index)."""
    task = Task(kind, text, **extra)
    key = next(_ids)
    with _lock:
        _items[key] = task
    try:
        yield task
    finally:
        with _lock:
            _items.pop(key, None)


def snapshot() -> List[Dict[str, Any]]:
    """Everything running now, the oldest first."""
    with _lock:
        tasks = list(_items.values())
    now = time.time()
    return [{**t.extra, "kind": t.kind, "text": t.text, "percent": t.percent(), "seconds": int(now - t.started)} for t in tasks]
