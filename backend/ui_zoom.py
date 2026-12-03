"""
backend/ui_zoom.py — zoom of the studio window (like Ctrl + / Ctrl - in a browser).

run_studio.py puts the function that sets the WebView2 zoom here; in a plain browser there is none
and the browser's own zoom is used.
"""
from __future__ import annotations

from typing import Callable, Optional

MIN, MAX = 50, 200
_apply: Optional[Callable[[int], None]] = None


def set_applier(fn: Optional[Callable[[int], None]]) -> None:
    global _apply
    _apply = fn


def available() -> bool:
    return _apply is not None


def clamp(percent) -> int:
    try:
        value = int(round(float(percent)))
    except (TypeError, ValueError):
        value = 100
    return max(MIN, min(MAX, value))


def apply(percent) -> int:
    value = clamp(percent)
    if _apply is not None:
        _apply(value)
    return value
