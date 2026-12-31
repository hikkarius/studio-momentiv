"""Stream chat on a clip: links, what may be shown, the studio's own choice, its place in the video by sound (stream_chat.py),
how it is laid out (chat_plate.py) and the settings kept with the clip."""
import json
import subprocess
import wave

import pytest

import chat_plate
import stream_chat as sc
import vertical_render as vr


def msg(i, t, nick, text, color="5CB8FF"):
    return {"id": str(i), "t": float(t), "nick": nick, "color": color, "text": text}


@pytest.mark.parametrize("url, want", [
    ("https://www.twitch.tv/videos/123456789", ("twitch", "123456789", 0)),
    ("https://www.twitch.tv/videos/123456789?t=1h2m3s", ("twitch", "123456789", 3723)),
    ("https://youtu.be/abcdefghijk?t=95", ("youtube", "abcdefghijk", 95)),
    ("https://www.youtube.com/watch?app=x&v=abcdefghijk&t=2m", ("youtube", "abcdefghijk", 120)),
    ("https://www.youtube.com/live/abcdefghijk", ("youtube", "abcdefghijk", 0)),
])
def test_link_of_a_recording(url, want):
    link = sc.parse_link(url)
    assert (link["kind"], link["id"], link["at"]) == want


@pytest.mark.parametrize("url", ["", "https://www.twitch.tv/someone", "https://clips.twitch.tv/Abc", "https://example.com/watch?v=abcdefghijk", "file:///etc/passwd"])
def test_other_links_are_refused(url):
    assert sc.parse_link(url) is None


def test_messages_of_twitch_and_youtube():
    m = sc.twitch_message({"id": "a", "contentOffsetSeconds": 7, "commenter": {"displayName": "Olenka"},
                           "message": {"userColor": "#0000FF", "fragments": [{"text": "ну "}, {"text": "Kappa", "emote": {"id": 1}}, {"text": " так"}]}})
    assert m["text"] == "ну так" and m["nick"] == "Olenka" and m["color"] != "0000FF"  # dark blue is lifted to be readable
    assert sc.twitch_message({"id": "b", "contentOffsetSeconds": 7, "commenter": None, "message": {"fragments": []}})["nick"] == "глядач"
    line = json.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": "1500", "actions": [{"addChatItemAction": {"item": {"liveChatTextMessageRenderer": {
        "id": "y", "authorName": {"simpleText": "@kit"}, "message": {"runs": [{"text": "ого "}, {"emoji": {"emojiId": "😂"}}]}}}}}]}})
    assert [(m["t"], m["text"]) for m in sc.youtube_messages([line, "oops", "{}"])] == [(1.5, "ого 😂")]


def test_clean_leaves_only_what_may_be_shown():
    kept = sc.clean([msg(1, 5, "a", "привіт"), msg(2, 1, "Nightbot", "Підпишись"), msg(3, 2, "b", "!song"), msg(4, 3, "c", "глянь https://x.y/z"),
                     msg(5, 4, "d", ""), msg(6, 2, "e", "перший"), msg(7, 6, "f", "@kit !youtube"), msg(8, 7, "g", "@kit оце так!")], "uk")
    assert [m["text"] for m in kept] == ["перший", "привіт", "@kit оце так!"]


def test_picked_replies_are_words_spread_over_the_clip():
    chat = [msg(i, i * 0.5, f"n{i}", "ПЛЮС") for i in range(40)] + [msg(100, 3, "x", "та він її не слухає"), msg(101, 12, "y", "а хто це такий?"), msg(102, 19.5, "z", "пізно вже щось казати")]
    picks = sc.pick_replies(chat, 20)
    assert {"100", "101"} <= set(picks) and "102" not in picks and len(picks) <= 4
    assert sum(p not in ("100", "101") for p in picks) <= 1  # the same word many times is one reply


def test_kept_ranges_know_what_was_read():
    data = {}
    sc.add(data, [msg(1, 10, "a", "x"), msg(2, 30, "b", "y")], [0, 40])
    sc.add(data, [msg(2, 30, "b", "y"), msg(3, 45, "c", "z")], [25, 60])
    assert [m["id"] for m in data["messages"]] == ["1", "2", "3"]
    assert [m["id"] for m in sc.messages_between(data, 20, 40)] == ["2"]
    assert sc.messages_between(data, 50, 70) is None


def _noise(path, seconds, seed=1):
    import numpy as np
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, seconds * sc.SR)
    gain = np.repeat(rng.uniform(0.05, 1, seconds * 8), sc.SR // 8)
    kernel = np.ones(6) / 6
    data = (np.convolve(x, kernel, "same") * gain * 6000 + x * np.roll(gain, 9999) * 1500).clip(-32767, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sc.SR); w.writeframes(data.tobytes())
    return data


def test_place_of_a_piece_is_found_by_sound(tmp_path):
    stream = tmp_path / "stream.wav"
    _noise(stream, 400)
    piece = tmp_path / "piece.mp3"  # cut out and compressed again, quieter
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "137.4", "-t", "100", "-i", str(stream), "-af", "volume=0.4", "-b:a", "48k", str(piece)], check=True, timeout=60)
    info = {"duration": 400.0, "url": str(stream), "headers": {}}
    assert sc.find_shift(str(piece), 100, info) == pytest.approx(137.4, abs=0.15)

    other = tmp_path / "other.wav"
    _noise(other, 100, seed=5)
    with pytest.raises(sc.ChatError, match="не знайшов"):
        sc.find_shift(str(other), 100, info)

    glued = tmp_path / "glued.wav"  # two pieces of the stream put together
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "20", "-t", "50", "-i", str(stream), "-ss", "250", "-t", "50", "-i", str(stream),
                    "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", str(glued)], check=True, timeout=60)
    with pytest.raises(sc.ChatError):
        sc.find_shift(str(glued), 100, info)


def test_place_is_found_around_the_parts_twitch_muted(tmp_path):
    whole, stream, piece = (tmp_path / f"{n}.wav" for n in ("whole", "stream", "piece"))
    _noise(whole, 400)
    # both places heard first (145 and 187 s) are silent
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(whole), "-af", "volume=0:enable='between(t,140,175)+between(t,180,205)'", str(stream)], check=True, timeout=60)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "137.4", "-t", "100", "-i", str(stream), str(piece)], check=True, timeout=60)
    assert sc.find_shift(str(piece), 100, {"duration": 400, "url": str(stream), "headers": {}}) == pytest.approx(137.4, abs=0.15)


def test_layout_breaks_long_text_and_drops_unknown_letters():
    lay = chat_plate.layout(msg(1, 0, "日本", "дуже довге повідомлення яке точно не влізе в один рядок і навіть у два рядки мабуть теж ні ні ні 😂"))
    assert lay["strip"]["nick"] == "глядач:" and len(lay["strip"]["lines"]) == 2 and len(lay["reply"]["lines"]) == 2
    assert lay["reply"]["lines"][-1][-1]["s"].endswith("…")
    assert lay["reply"]["w"] <= 1080 - 2 * 44
    assert chat_plate.layout(msg(2, 0, "a", "日本")) is None


def test_two_replies_at_most_and_turned_sides():
    items = [{"id": str(i), "at": 1 + 0.1 * i, "reply": {"h": 160 + 58 * (i % 3 == 0), "w": 300}} for i in range(6)]
    plan = chat_plate.schedule(items, 60)
    assert [r["side"] for r in plan] == [0, 1] * 3
    for t in (x / 10 for x in range(0, 120)):
        assert sum(r["at"] <= t < r["end"] for r in plan) <= 2
    assert chat_plate.pop(plan[0], plan[0]["at"] - 0.1)[1] == 0 and chat_plate.pop(plan[0], plan[0]["at"] + 0.3) == (1.0, 1.0)


def test_place_keeps_off_the_subtitles_and_the_webcam():
    sp = {"parts": [{"role": "cam", "dst": [0, 0, 1080, 652]}, {"role": "game", "dst": [0, 652, 1080, 1268]}]}
    for mode in chat_plate.MODES:
        h = chat_plate.area_h(mode)
        for cap in (34.0, 50.0, 60.0, 70.0, 80.0):
            y = chat_plate.place(mode, sp, cap, 9.9)
            top = y + (60 if mode == "strip" else 0)
            mid = 19.2 * cap
            assert y + h <= mid - 95 or top >= mid + 95, (mode, cap, y)
            assert top >= 652
    assert chat_plate.place("strip", sp, 34.0, None, 10) == 192


def test_clip_settings_keep_only_a_known_chat():
    assert "chat" not in vr.normalize_opts({"chat": {"mode": "other"}})
    assert vr.normalize_opts({"chat": {"mode": "replies", "y": 500, "picks": ["a", 5, ""], "x": 1}})["chat"] == {"mode": "replies", "x": 1.0, "y": 90.0, "picks": ["a"]}
