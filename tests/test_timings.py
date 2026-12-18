"""timings.py: step times go to the log, one summary per job; the analysis logs its steps."""
from __future__ import annotations

import logging
import threading

import pytest

import timings
from backend import db


@pytest.fixture
def lines():
    """Messages written to the studio logger while the test runs."""
    got: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record):
            got.append(record.getMessage())

    h = Grab(level=logging.INFO)
    log = logging.getLogger("shorts_core")
    old_level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(h)
    yield got
    log.removeHandler(h)
    log.setLevel(old_level)


def test_step_logs_its_time_and_detail(lines):
    with timings.step("whisper", "uk, 10 words"):
        pass
    assert len(lines) == 1
    assert lines[0].startswith("Timing: whisper (uk, 10 words) ") and lines[0].endswith(" s")


def test_failed_step_is_marked_and_the_error_goes_on(lines):
    with pytest.raises(ValueError):
        with timings.step("render_9x16"):
            raise ValueError("boom")
    assert lines[0].startswith("Timing: render_9x16 ") and lines[0].endswith("(failed)")


def test_clock_sums_its_steps_in_one_summary(lines):
    with timings.clock("demo video") as c:
        with timings.step("audio"):
            pass
        with timings.step("gemini_windows"):
            pass
        timings.record("audio", 2.0)  # the same name twice is summed
    assert [n for n, _ in c.steps] == ["audio", "gemini_windows", "audio"]
    summary = lines[-1]
    assert summary.startswith("Timing summary (demo video): audio ")
    assert "· gemini_windows " in summary and "· total " in summary
    assert summary.index("audio") < summary.index("gemini_windows")
    assert timings.current() is None


def test_inner_clock_joins_the_outer_one(lines):
    with timings.clock() as outer:
        with timings.step("video_download"):
            pass
        with timings.clock("p1, 45.0 min video") as inner:
            assert inner is outer
            with timings.step("whisper"):
                pass
    summaries = [m for m in lines if m.startswith("Timing summary")]
    assert summaries == [summaries[0]] and "(p1, 45.0 min video)" in summaries[0]
    assert "video_download" in summaries[0] and "whisper" in summaries[0]


def test_clocks_of_two_threads_do_not_mix(lines):
    seen = {}

    def other():
        with timings.clock("other") as c:
            with timings.step("render_9x16"):
                pass
        seen["steps"] = [n for n, _ in c.steps]

    with timings.clock("main") as mine:
        t = threading.Thread(target=other)
        t.start()
        t.join()
        with timings.step("whisper"):
            pass
    assert seen["steps"] == ["render_9x16"]
    assert [n for n, _ in mine.steps] == ["whisper"]


def test_no_summary_without_steps(lines):
    with timings.clock("empty"):
        pass
    assert lines == []


def test_analysis_logs_a_summary_of_its_steps(tmp_path, monkeypatch, lines):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    db.init_db()
    from backend import job_runner

    monkeypatch.setattr(job_runner, "OUTPUT_DIR", str(tmp_path / "out"))
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    db.create_project("p_timing", str(video), "v.mp4", 600.0)
    db.create_job("job_timing", "p_timing", "analyze")
    segs = [{"start": 10.0, "end": 40.0, "text": "Вірусний хук і порада"}]
    clip = {"start": 10.0, "end": 40.0, "title": "Секрет", "hook": 8, "emotion": 7, "standalone": 8, "value": 7}
    monkeypatch.setattr(job_runner, "transcribe_video", lambda p, status_cb=None, language=None: (segs, [], "uk", True))
    monkeypatch.setattr(job_runner, "analyze_and_find_clips", lambda **kw: [clip])
    monkeypatch.setattr(job_runner, "_find_webcam_once", lambda *a: False)

    job_runner._run_analyze_worker("job_timing", "p_timing", clips_count=1, filter_mode="Viral Hooks")

    assert db.get_job("job_timing")["status"] == "completed"
    summary = [m for m in lines if m.startswith("Timing summary")]
    assert len(summary) == 1 and "(p_timing, 10.0 min video)" in summary[0]
    for name in ("search_mode", "stream_check", "gemini_windows", "refine", "gap_fill", "save", "auto_pauses"):
        assert f" {name} " in summary[0], name
