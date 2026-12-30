"""
tests/test_reactions.py — «Моменти за реакцією»: loud moments and chat spikes as hints for Gemini.
"""
import json
import os
import shutil
import subprocess
import threading
import time

import pytest

import reactions


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch):
    monkeypatch.setattr(reactions, "_TWITCH_PAUSES", (0, 0, 0))

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def test_peaks_finds_jumps_above_the_minute_around():
    levels = [-30.0] * 300
    levels[100] = -12.0          # a shout
    levels[101] = -14.0          # same moment
    levels[200] = -20.0          # a smaller one
    levels[250] = -27.0          # too small
    out = reactions.peaks(levels)
    assert [t for t, _ in out] == [100.0, 200.0]
    assert out[0][1] == 18.0
    assert reactions.peaks([-30.0] * 5) == []
    assert reactions.peaks([-90.0] * 100) == []  # silence is not a reaction


@needs_ffmpeg
def test_loudness_per_second_real(tmp_path):
    src = tmp_path / "a.mp4"
    # quiet tone, a loud second at 6 s, quiet again
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=12",
                    "-af", "volume='if(between(t,6,7),1,0.05)':eval=frame", str(src)], check=True, timeout=60)
    levels = reactions.loudness_per_second(str(src))
    assert 11 <= len(levels) <= 13
    assert max(range(len(levels)), key=lambda i: levels[i]) == 6
    assert reactions.loudness_peaks(str(src))[0][0] == 6.0


def test_chat_times_from_youtube_and_twitch_files(tmp_path):
    yt = tmp_path / "chat.live_chat.json"
    yt.write_text("\n".join(json.dumps({"replayChatItemAction": {"actions": [{}], "videoOffsetTimeMsec": str(ms)}})
                            for ms in (1500, 2500, 64000)) + "\nnot json\n", encoding="utf-8")
    assert reactions.chat_times_from_file(str(yt)) == [1.5, 2.5, 64.0]
    tw = tmp_path / "chat.rechat.json"
    tw.write_text(json.dumps({"comments": [{"content_offset_seconds": 12.0}, {"contentOffsetSeconds": 3}]}), encoding="utf-8")
    assert reactions.chat_times_from_file(str(tw)) == [3.0, 12.0]


def test_chat_spikes():
    times = [i * 2.0 for i in range(300)]          # 5 messages per 10 s
    times += [300 + i * 0.3 for i in range(30)]     # 30+ in one window
    out = reactions.chat_spikes(times)
    assert len(out) == 1 and out[0][0] == 300.0 and out[0][1] >= 30
    assert reactions.chat_spikes([1.0, 2.0]) == []


def test_fetch_chat_only_for_stream_sites(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("no yt-dlp for other sites"))
    assert reactions.fetch_chat("https://vimeo.com/123", str(tmp_path / "c.json")) == 0


def test_fetch_chat_keeps_only_times(tmp_path, monkeypatch):
    def fake_run(cmd, **k):
        out = cmd[cmd.index("-o") + 1].replace("%(ext)s", "live_chat.json")
        with open(out, "w", encoding="utf-8") as f:
            for ms in (1000, 2000):
                f.write(json.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": str(ms)}}) + "\n")
    monkeypatch.setattr(subprocess, "run", fake_run)
    dest = tmp_path / "p" / "chat.json"
    assert reactions.fetch_chat("https://www.youtube.com/watch?v=1", str(dest)) == 2
    assert reactions.load_chat(str(dest)) == [1.0, 2.0]
    assert reactions.load_chat(str(tmp_path / "none.json")) == []


def test_twitch_vod_id():
    for url in ("https://www.twitch.tv/videos/2971413318?t=1h2m", "https://m.twitch.tv/videos/2971413318",
                "https://www.twitch.tv/someone/v/2971413318", "https://player.twitch.tv/?video=v2971413318&parent=x"):
        assert reactions.twitch_vod_id(url) == "2971413318", url
    for url in ("https://www.twitch.tv/someone", "https://clips.twitch.tv/Abc123", "https://nottwitch.tv/videos/1",
                "https://www.youtube.com/watch?v=1"):
        assert reactions.twitch_vod_id(url) == "", url


class FakeTwitch:
    """A 25-minute recording: a message every 2 s and 130 at once at 700 s; 50 a page, like the real API."""
    def __init__(self, cursor_ok=True, broken=False, empty=()):
        self.asked, self.empty = 0, set(empty)  # which pages come empty without an error, as from a busy Twitch
        times = sorted([t for t in range(0, 1500, 2)] + [700] * 130)
        self.all = [(f"id{i}", t) for i, t in enumerate(times)]
        self.cursor_ok, self.broken = cursor_ok, broken

    def __call__(self, body):
        if isinstance(body, dict):
            return {"data": {"video": {"lengthSeconds": 1500}}}
        v = body[0]["variables"]
        self.asked += 1
        if self.asked in self.empty:
            return [{"data": {"video": {"comments": {"edges": [], "pageInfo": {"hasNextPage": False}}}}}]
        if self.broken or ("cursor" in v and not self.cursor_ok):
            return [{"errors": [{"message": "failed integrity check"}], "data": {"video": None}}]
        at = int(v["cursor"]) + 1 if "cursor" in v else next((i for i, m in enumerate(self.all) if m[1] >= v["contentOffsetSeconds"]), len(self.all))
        page = self.all[at:at + 50]
        return [{"data": {"video": {"comments": {
            "edges": [{"cursor": str(at + k), "node": {"id": i, "contentOffsetSeconds": t}} for k, (i, t) in enumerate(page)],
            "pageInfo": {"hasNextPage": at + 50 < len(self.all)}}}}}]


def test_twitch_chat_every_message_once(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("yt-dlp has no Twitch chat"))
    fake = FakeTwitch()
    monkeypatch.setattr(reactions, "_twitch_post", fake)
    dest = tmp_path / "chat.json"
    assert reactions.fetch_chat("https://www.twitch.tv/videos/1", str(dest)) == len(fake.all)
    assert reactions.load_chat(str(dest)) == [float(t) for _, t in fake.all]
    assert [t for t, _ in reactions.chat_spikes(reactions.load_chat(str(dest)))] == [700.0]


def test_twitch_chat_goes_on_by_time_when_the_cursor_is_refused(monkeypatch):
    monkeypatch.setattr(reactions, "_twitch_post", FakeTwitch(cursor_ok=False))
    times = reactions.twitch_chat_times("1")
    assert set(times) == set(float(t) for t in range(0, 1500, 2))  # no second is lost (one crowded second may lose messages)


def test_twitch_chat_empty_pages_do_not_cut_it_short(monkeypatch, caplog):
    monkeypatch.setattr(reactions, "_TWITCH_WORKERS", 1)
    # one empty page (asked again) and four in a row (the slice gives up, its rest is read at the end)
    fake = FakeTwitch(empty=(3, 6, 7, 8, 9))
    monkeypatch.setattr(reactions, "_twitch_post", fake)
    assert len(reactions.twitch_chat_times("1")) == len(fake.all)
    assert "not complete" not in caplog.text
    monkeypatch.setattr(reactions, "_twitch_post", FakeTwitch(empty=[3, 4, 5, 6] + list(range(20, 200))))
    reactions.twitch_chat_times("1")
    assert "not complete" in caplog.text  # never silently


def test_stopped_chat_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(reactions, "_twitch_post", FakeTwitch())
    stop = threading.Event()
    stop.set()
    assert reactions.fetch_chat("https://www.twitch.tv/videos/1", str(tmp_path / "gone" / "chat.json"), stop=stop) == 0
    assert not (tmp_path / "gone").exists()


def test_twitch_chat_failure_never_stops_the_download(tmp_path, monkeypatch):
    dest = tmp_path / "chat.json"
    monkeypatch.setattr(reactions, "_twitch_post", FakeTwitch(broken=True))
    assert reactions.fetch_chat("https://www.twitch.tv/videos/1", str(dest)) == 0

    def no_network(body):
        raise OSError("offline")
    monkeypatch.setattr(reactions, "_twitch_post", no_network)
    assert reactions.fetch_chat("https://www.twitch.tv/videos/1", str(dest)) == 0 and not dest.exists()


def test_mark_segments_marks_copies_only():
    segs = [{"start": 0.0, "end": 5.0, "text": "привіт"}, {"start": 5.0, "end": 9.0, "text": "А-А-А!"},
            {"start": 100.0, "end": 104.0, "text": "далі"}]
    marked, n = reactions.mark_segments(segs, loud=[(6.0, 14.0)], chat=[(0.0, 40), (500.0, 50)])
    assert n == 2
    assert marked[1]["text"].startswith("[реакція: різкий сплеск гучності (+14 дБ")
    assert marked[1]["text"].endswith("А-А-А!")
    assert "чат вибухнув (40" in marked[0]["text"]  # the window 0-10 s, centred at 5 s
    assert marked[2]["text"] == "далі"              # 500 s is too far from any line
    assert segs[1]["text"] == "А-А-А!"              # the real transcript is untouched


def test_prompt_explains_marks_only_when_present(monkeypatch):
    import ai_selector

    class Resp:
        text = '[{"start": 0, "end": 20, "title": "T", "hook_text": "h"}]'

    prompts = []

    class Models:
        def generate_content(self, model, contents, config):
            prompts.append(contents)
            return Resp()

    class Client:
        models = Models()

    segs = [{"start": 0.0, "end": 30.0, "text": "звичайний текст"}]
    ai_selector._call_gemini_single_window(Client(), segs, 1, 15, 60, "viral_hooks", "uk")
    marked, _ = reactions.mark_segments(segs, loud=[(3.0, 12.0)])
    ai_selector._call_gemini_single_window(Client(), marked, 1, 15, 60, "viral_hooks", "uk")
    assert "Це запис стріму" not in prompts[0] and "Це запис стріму" in prompts[-1]


def _fake_download(monkeypatch, server, started):
    def fake_dl(url, output_dir, progress_cb=None):
        assert started.wait(5), "the chat starts together with the download, not after it"
        dest = os.path.join(output_dir, "stream.mp4")
        with open(dest, "wb") as f:
            f.write(os.urandom(2048))
        return dest, "Стрім із чатом"
    monkeypatch.setattr(server, "download_from_url_with_title", fake_dl)
    monkeypatch.setattr(server, "get_video_duration", lambda p: 90.0)


def test_chat_is_read_while_the_video_downloads(monkeypatch):
    from backend import server
    started = threading.Event()

    def chat(url, dest, stop):
        started.set()
        with open(dest, "w", encoding="utf-8") as f:
            f.write("[1.0, 2.0]")
        return 2
    monkeypatch.setattr(server, "_fetch_chat", chat)
    _fake_download(monkeypatch, server, started)
    project, reused = server.ingest_url("https://www.twitch.tv/videos/1", space_checked=True)
    assert not reused
    assert reactions.load_chat(str(server._safe_project_output_dir(project["id"]) / "chat.json")) == [1.0, 2.0]


def test_cancel_while_the_chat_is_read_leaves_nothing(monkeypatch):
    from backend import db, server
    from backend.job_runner import Cancelled
    started, stopped = threading.Event(), []

    def slow_chat(url, dest, stop):
        started.set()
        stopped.append(stop.wait(10))
        return 0
    monkeypatch.setattr(server, "_fetch_chat", slow_chat)
    _fake_download(monkeypatch, server, started)
    before, files = len(db.list_all_projects()), set(server.UPLOADS_DIR.glob("*"))

    def cancel(frac, msg):
        raise Cancelled()
    with pytest.raises(Cancelled):
        server.ingest_url("https://www.twitch.tv/videos/1", progress_cb=cancel, space_checked=True)
    for _ in range(100):
        if stopped:
            break
        time.sleep(0.02)
    assert stopped == [True]  # the reader is told to stop too
    assert len(db.list_all_projects()) == before and set(server.UPLOADS_DIR.glob("*")) == files
