"""Long videos: windows capped by time, and the gap-fill safety net for stretches with no clips."""
import math
from unittest.mock import MagicMock

import ai_selector
from ai_selector import MAX_WINDOW_SEC, analyze_and_find_clips
from backend import job_runner
from backend.job_runner import find_gaps


def _segs(minutes, step=30):
    return [{"start": float(t), "end": float(t + step), "text": "слово " * 5}
            for t in range(0, int(minutes * 60), step)]


def _count_windows(monkeypatch, minutes, count):
    seen = []

    def fake(**kw):
        seen.append(kw)
        return []

    monkeypatch.setattr(ai_selector, "_call_gemini_single_window", fake)
    analyze_and_find_clips(client=MagicMock(), segments=_segs(minutes), count=count)
    return seen


def test_short_video_is_one_window(monkeypatch):
    seen = _count_windows(monkeypatch, 20, 10)
    assert len(seen) == 1 and seen[0]["count"] == 10


def test_193_minute_video_gets_windows_of_at_most_20_minutes(monkeypatch):
    seen = _count_windows(monkeypatch, 193, 30)
    assert len(seen) == math.ceil(193 * 60 / MAX_WINDOW_SEC) == 10
    seen.sort(key=lambda kw: kw["segments"][0]["start"])  # the windows run in parallel, so they end in any order
    for kw in seen:
        span = kw["segments"][-1]["end"] - kw["segments"][0]["start"]
        assert span <= MAX_WINDOW_SEC + 60
    assert seen[-1]["segments"][-1]["end"] == 193 * 60 // 30 * 30 or seen[-1]["segments"][-1]["end"] > 193 * 60 - 30
    assert sum(kw["count"] for kw in seen) >= 30


def test_find_gaps_tail_first_and_capped():
    clips = [{"start": 0, "end": 30}, {"start": 1000, "end": 1030}, {"start": 3000, "end": 3030}]
    gaps = find_gaps(clips, duration=4000)
    assert gaps[0] == (3030.0, 4000.0)           # tail first
    assert (1030.0, 3000.0) in gaps
    assert len(find_gaps(clips, 4000, max_gaps=1)) == 1
    assert find_gaps([{"start": 0, "end": 30}, {"start": 200, "end": 230}], duration=500) == []


def _proj_env(monkeypatch, raw):
    monkeypatch.setattr(job_runner, "find_clips_in_range", raw)


def test_fill_gaps_adds_clips_and_survives_failure(monkeypatch):
    segs = _segs(100)
    existing = [{"start": 100.0, "end": 140.0, "score": 5}]
    proj = {"duration": 6000.0}
    calls = []

    def ok(part, want, *a, **k):
        calls.append((part[0]["start"], want))
        t = part[0]["start"] + 60
        return [{"start": t, "end": t + 30, "title": "T", "category": "content",
                 "hook": 7, "emotion": 7, "standalone": 7, "value": 7}]

    _proj_env(monkeypatch, ok)
    out = job_runner._fill_gaps(existing, proj, segs, [], "uk", "viral", 15, 60, 30, lambda p, m: None)
    assert len(out) > 1 and calls and out == sorted(out, key=lambda c: c["start"])

    def boom(*a, **k):
        raise RuntimeError("503")

    _proj_env(monkeypatch, boom)
    out = job_runner._fill_gaps(existing, proj, segs, [], "uk", "viral", 15, 60, 30, lambda p, m: None)
    assert out == existing

    _proj_env(monkeypatch, lambda *a, **k: [])
    assert job_runner._fill_gaps(existing, proj, segs, [], "uk", "viral", 15, 60, 30, lambda p, m: None) == existing
