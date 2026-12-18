"""
timings.py — how long each step takes, written to the studio log (shorts_automator.log).

    with timings.clock() as c:          # one video in the queue, or one analysis
        with timings.step("whisper"):    # → "Timing: whisper 92.1 s"
            ...
        c.label = "45.5 min video"
    # → "Timing summary (45.5 min video): whisper 92.1 s · … · total 610.4 s"

Steps run inside a clock are added to it (per thread); a clock opened inside another one joins the outer one,
so the queue (download + analysis) prints one summary. Only logs: nothing here changes what the studio does.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Iterator, List, Optional, Tuple

log = logging.getLogger("shorts_core")
_local = threading.local()


class StepClock:
    """Steps of one job, in the order they ran (the same name twice is summed in the summary)."""

    def __init__(self, label: str = "") -> None:
        self.label = label
        self.steps: List[Tuple[str, float]] = []
        self._t0 = time.perf_counter()

    def add(self, name: str, seconds: float) -> None:
        self.steps.append((name, float(seconds)))

    def total(self) -> float:
        return time.perf_counter() - self._t0

    def summary(self) -> str:
        merged: dict = {}
        for name, sec in self.steps:
            merged[name] = merged.get(name, 0.0) + sec
        parts = " · ".join(f"{name} {sec:.1f} s" for name, sec in merged.items())
        head = f"Timing summary ({self.label})" if self.label else "Timing summary"
        return f"{head}: {parts} · total {self.total():.1f} s"


def current() -> Optional[StepClock]:
    """The clock of this thread's job, or None outside a job."""
    return getattr(_local, "clock", None)


@contextmanager
def clock(label: str = "") -> Iterator[StepClock]:
    """Collects the steps of one job and logs their summary at the end (also when the job fails)."""
    outer = current()
    if outer is not None:  # the queue already measures this video: one summary for all of it
        if label and not outer.label:
            outer.label = label
        yield outer
        return
    c = StepClock(label)
    _local.clock = c
    try:
        yield c
    finally:
        _local.clock = None
        if c.steps:
            log.info(c.summary())


def record(name: str, seconds: float, detail: str = "", failed: bool = False) -> None:
    """Logs a step measured elsewhere (e.g. in another thread) and adds it to this thread's clock."""
    extra = f" ({detail})" if detail else ""
    log.info(f"Timing: {name}{extra} {seconds:.1f} s{' (failed)' if failed else ''}")
    c = current()
    if c is not None:
        c.add(name, seconds)


@contextmanager
def step(name: str, detail: str = "") -> Iterator[None]:
    """Measures one step: logs «Timing: <name> (<detail>) N.N s» and adds it to the current clock."""
    t0 = time.perf_counter()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        record(name, time.perf_counter() - t0, detail, failed)
