"""«Черга закінчилась»: one Windows notification per finished queue, none while something is left."""
import threading

import pytest

from backend import db, notifier, queue_runner
from config_loader import app_config


@pytest.fixture
def shown():
    seen = []
    notifier.set_notifier(lambda title, text: seen.append((title, text)))
    yield seen
    notifier.set_notifier(None)


def _item(status, title="Відео"):
    return {"status": status, "title": title}


def test_texts():
    assert notifier.finished_text([_item("done", "Подкаст")]) == ("Кліпи готові", "«Подкаст»")
    assert notifier.finished_text([_item("failed", "")]) == ("Не вдалося обробити відео", "Відео")
    assert notifier.finished_text([_item("done"), _item("done"), _item("failed"), _item("cancelled")]) == (
        "Черга закінчилась", "Готово відео: 2. Не вдалося: 1.")
    assert notifier.finished_text([_item("failed"), _item("failed")]) == (
        "Черга закінчилась", "Не вдалося обробити відео: 2.")
    assert notifier.finished_text([_item("cancelled")]) is None
    long = notifier.finished_text([_item("done", "а" * 300)])[1]
    assert len(long) < 100 and long.endswith("…»")


def test_no_window_switched_off_or_broken(shown, monkeypatch):
    items = [_item("done")]
    monkeypatch.setattr(app_config.studio, "notify_done", False)
    assert not notifier.queue_finished(items) and shown == []
    monkeypatch.setattr(app_config.studio, "notify_done", True)
    assert notifier.queue_finished(items) and len(shown) == 1

    def broken(*_):
        raise RuntimeError("no window")
    notifier.set_notifier(broken)
    assert not notifier.queue_finished(items)
    notifier.set_notifier(None)
    assert not notifier.queue_finished(items)


def test_queue_reports_once_when_everything_is_finished(shown, monkeypatch):
    """The real worker loop: silent after the first video and while one is paused, then one message."""
    for i in ("a", "b"):
        db.add_queue_item(f"q_{i}", source_url=f"https://youtube.com/watch?v={i}", title=i)
    idle = threading.Event()
    seen_at_pause = []
    calls = {"n": 0}

    def fake_process():
        calls["n"] += 1
        if calls["n"] == 1:
            db.update_queue_item("q_a", status="done")
            return db.get_queue_item("q_a")
        if calls["n"] == 2:  # Gemini limit: the queue is not over
            db.pause_queue_item("q_b", 9e9, True, "ліміт")
            return db.get_queue_item("q_b")
        if calls["n"] == 3:
            seen_at_pause.append(list(shown))
            db.update_queue_item("q_b", status="failed")
            return db.get_queue_item("q_b")
        if calls["n"] == 5:
            idle.set()
            queue_runner._stop.set()
        queue_runner._wake.set()
        return None

    monkeypatch.setattr(queue_runner, "process_next", fake_process)
    monkeypatch.setattr(queue_runner, "_update_keep_awake", lambda: None)
    queue_runner._stop.clear()
    t = threading.Thread(target=queue_runner._loop, daemon=True)
    t.start()
    t.join(timeout=10)
    assert idle.is_set() and not t.is_alive()
    assert seen_at_pause == [[]]
    assert shown == [("Черга закінчилась", "Готово відео: 1. Не вдалося: 1.")]
