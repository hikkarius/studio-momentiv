"""
backend/notifier.py — «Черга закінчилась»: a Windows notification from the studio window.

run_studio.py puts the function that shows it here (it needs the window); in a plain browser there
is none and nothing is shown. The window itself stays silent while the studio is in front of the user.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger("shorts_core")

_TITLE_MAX = 90  # Windows cuts long lines anyway; the whole text of a balloon is limited to 255 characters
_show: Optional[Callable[[str, str], None]] = None


def set_notifier(fn: Optional[Callable[[str, str], None]]) -> None:
    global _show
    _show = fn


def finished_text(items: List[Dict[str, Any]]) -> Optional[Tuple[str, str]]:
    """(heading, text) for the finished queue items, or None when there is nothing to report
    (everything was cancelled by the user)."""
    done = [i for i in items if i["status"] == "done"]
    failed = [i for i in items if i["status"] == "failed"]
    if not done and not failed:
        return None
    if len(done) + len(failed) == 1:
        name = _title(done or failed) or "Відео"
        return ("Кліпи готові", name) if done else ("Не вдалося обробити відео", name)
    if not done:
        return "Черга закінчилась", f"Не вдалося обробити відео: {len(failed)}."
    text = f"Готово відео: {len(done)}."
    if failed:
        text += f" Не вдалося: {len(failed)}."
    return "Черга закінчилась", text


def _title(items: List[Dict[str, Any]]) -> str:
    title = " ".join((items[0].get("title") or "").split())
    if len(title) > _TITLE_MAX:
        title = title[:_TITLE_MAX - 1].rstrip() + "…"
    return f"«{title}»" if title else ""


def queue_finished(items: List[Dict[str, Any]]) -> bool:
    """Tells the user that the queue is empty. True when a notification was handed to the window."""
    from config_loader import app_config
    text = finished_text(items)
    if text is None or _show is None or not app_config.studio.notify_done:
        return False
    try:
        _show(*text)
        return True
    except Exception as e:  # never let this break the queue
        log.warning(f"Не вдалося показати сповіщення Windows: {e}")
        return False
