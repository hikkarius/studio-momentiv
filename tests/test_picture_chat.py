"""The chat that is a part of the picture (picture_chat.py): the box, where it can be read, what Gemini answers, what the clip keeps."""
import json
import subprocess

import numpy as np
import pytest

import chat_plate
import picture_chat as pc
import stream_chat
import streamer
import subtitle_cleaner
import vertical_render as vr

cv2 = pytest.importorskip("cv2")


def chat_picture(blur=0, back=30, words=True):
    img = np.full((280, 224, 3), back, np.uint8)
    if words:
        for i in range(9):
            cv2.putText(img, "viewer: some words", (6, 26 + 28 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (245, 245, 245), 1, cv2.LINE_AA)
    return cv2.GaussianBlur(img, (0, 0), blur) if blur else img


def test_letters_are_told_from_blur_pale_background_and_no_chat():
    assert pc.strokes(chat_picture()) > 2 * pc.STROKES
    for bad in (chat_picture(blur=4), chat_picture(back=215), chat_picture(words=False)):
        assert pc.strokes(bad) < pc.STROKES_LOW


def test_shown_hides_long_bad_parts_and_does_not_blink():
    marks = [[t / 2, 0.1 if t < 10 or t == 20 else 6.0] for t in range(60)]
    assert pc.shown(marks, 0, 30) == [[5.0, 30]]              # half a second at 10 s is not worth a blink
    assert pc.shown([[t / 2, 0.1] for t in range(20)], 0, 10) == []
    assert pc.shown([], 3, 10) == [[3, 10]]                   # not measured: shown
    few = [[t / 2, 1.4 if t < 30 else 0.1] for t in range(60)]  # a chat of three short lines
    assert pc.shown(few, 0, 30) == [[0, 15.0]]


def test_box_is_cleaned_and_a_tall_one_shows_its_end():
    assert pc.clean_box([0.9, -1, 0.5, 0.2]) == [0.9, 0.0, 0.1, 0.2]
    assert pc.clean_box([0, 0, float("nan"), 1]) is None and pc.clean_box("x") is None
    x, w, h = pc.rect([0.8833, 0.33, 0.1167, 0.15], 1920, 1080)
    assert (x, w) == (40, 800) and abs(h - 800 * 162 / 224) <= 2
    tall = pc.tail([0.8, 0.1, 0.1, 0.8], 1920, 1080)
    assert abs(tall[1] + tall[3] - 0.9) < 1e-3 and pc.rect(tall, 1920, 1080, 100)[1:] == (1080, 778)
    assert pc.tail([0.8, 0.1, 0.1, 0.05], 1920, 1080) == [0.8, 0.1, 0.1, 0.05]


def test_answers_of_gemini_are_checked():
    assert pc._box_answer({"found": False}) == {"box": None}
    assert pc._box_answer({"found": True, "box_2d": [330, 880, 580, 1000]})["box"] == [0.88, 0.33, 0.12, 0.25]
    for bad in ({}, {"found": True}, {"found": True, "box_2d": [500, 500, 510, 510]}, {"found": True, "box_2d": [0, 0, 5000, 10]}):
        with pytest.raises(subtitle_cleaner.BadAnswer):
            pc._box_answer(bad)
    got = pc._read_answer({"messages": [{"nick": "a", "text": "кайф [emote]", "first": 0}, {"nick": "a", "text": "кайф", "first": 1},
                                        {"nick": "b", "text": "[emote]", "first": 1}, {"nick": "b", "text": "ого", "first": "2"}]})
    assert got == [{"text": "кайф", "first": 0}, {"text": "ого", "first": 2}]


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=20", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return str(path)


def test_messages_get_their_time_and_no_nick(video):
    asked = []

    def ask(contents, schema, check, **k):
        asked.append(contents)
        return check({"messages": [{"nick": "x", "text": "стояло", "first": 0}, {"nick": "y", "text": "нове", "first": 3}]}), "m"
    got = pc.read(video, [0.7, 0.2, 0.2, 0.4], [(2.0, 12.0), (15.0, 19.0)], ask)
    assert len(asked) == 1 and len([c for c in asked[0] if not isinstance(c, str)]) == 7  # one picture in 2 s, all in one request
    assert [m["text"] for m in got] == ["стояло", "нове"] and all(m["nick"] == "" for m in got)
    assert got[0]["t"] < 2.0 and 7.0 <= got[1]["t"] <= 9.0
    assert len(pc.watch(video, [0.7, 0.2, 0.2, 0.4], 2, 8)) in (12, 13)


def test_refusal_is_told_in_words_about_the_chat():
    def ask(*a, **k):
        raise subtitle_cleaner.NoAnswer(["quota"], ["quota per day"])
    with pytest.raises(pc.PictureChatError) as e:
        pc._ask([], {}, None, ask)
    assert "Ліміт" in str(e.value) and "убтитри" not in str(e.value)
    for kinds in ([], ["slow"], ["busy"], ["minute"], ["bad_answer"], ["offline"], ["bad_key"], ["other"]):
        with pytest.raises(pc.PictureChatError) as e:
            pc._ask([], {}, None, lambda *a, kinds=kinds, **k: (_ for _ in ()).throw(subtitle_cleaner.NoAnswer(kinds)))
        assert "убтитри" not in str(e.value), kinds


def test_reading_is_kept_for_a_slightly_moved_clip():
    data = {"box": [0, 0, 0.2, 0.2]}
    pc.keep(data, "reads", {"a": 10.0, "b": 40.0, "messages": []})
    assert pc.reading(data, 9, 41.5) and not pc.reading(data, 5, 40)
    pc.keep(data, "seen", {"box": data["box"], "a": 7.0, "b": 43.0, "marks": [[7, 5]]})
    assert pc.measured(data, 8, 42) == [[7, 5]]
    data["box"] = [0, 0, 0.3, 0.2]
    assert pc.measured(data, 8, 42) is None  # another frame: measured again


def test_a_message_without_a_nick_is_words_only():
    m = {"id": "1", "t": 1.0, "nick": "", "color": "5CB8FF", "text": "тільки вчора бачив шо так на ютубі роблять"}
    look = chat_plate.layout(m)
    assert look["strip"]["nick"] == "" and look["reply"]["letter"] == "" and look["reply"]["h"] == 108 + chat_plate.CARD["row"]
    assert chat_plate._card(look["reply"], 0).height > 108
    assert stream_chat.clean([m], "uk") == [m]
    other = {**m, "id": "2", "t": 6.0, "text": "двоє ніби, третій внизу"}
    assert len(stream_chat.pick_replies([m, other], 12)) == 2  # no nick is not the same nick


def test_clip_keeps_the_picture_settings():
    assert vr.normalize_chat({"mode": "pic", "size": 300, "all": True, "y": 50}) == {"mode": "pic", "size": 100, "all": True, "y": 50.0}
    assert vr.normalize_chat({"mode": "strip", "src": "pic", "size": 50}) == {"mode": "strip", "src": "pic", "size": 50}
    assert vr.normalize_chat({"mode": "strip", "x": 99, "off": True}) == {"mode": "strip", "x": 60.0, "off": True}
    assert vr.normalize_chat({"mode": "replies", "src": "x"}) == {"mode": "replies"}


@pytest.mark.parametrize("layout", ["top", "full", "pip"])
def test_render_lays_the_piece_over_the_game_in_its_time(video, tmp_path, layout):
    sp = streamer.plan([0.0, 0.0, 0.3, 0.3], None, 640, 360, streamer.clean_look({"layout": layout}))
    sp["pic_chat"] = {"src": [0.5, 0.1, 0.25, 0.25], "x": 40, "y": 1000, "w": 800, "h": 450, "radius": 34, "times": [[0.0, 1.0], [2.0, 3.0]]}
    fc = streamer.video_filter(sp, 640, 360).replace("[base]", "[v]")

    def frame(graph, t):
        p = subprocess.run(["ffmpeg", "-v", "error", "-t", "3", "-i", video, "-filter_complex", graph, "-map", "[v]", "-ss", str(t), "-frames:v", "1",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60)
        return np.frombuffer(p.stdout, np.uint8).reshape(1920, 1080, 3).astype(int)
    plain = streamer.video_filter({**sp, "pic_chat": None}, 640, 360).replace("[base]", "[v]")
    diff = lambda t: np.abs(frame(fc, t) - frame(plain, t)).max(axis=2) > 40
    on, off = diff(0.5), diff(1.5)
    assert on[1000:1450, 40:840].mean() > 0.3 and not on[:996].any() and not on[1456:].any() and not off.any()
    assert not on[1000:1004, 40:44].any()  # round corner


def test_file_of_an_old_or_broken_kind_is_no_harm(tmp_path):
    path = tmp_path / "picture_chat.json"
    path.write_text("{oops")
    assert pc.reading(stream_chat.load(path), 0, 1) is None
    stream_chat.save(path, {"box": [0, 0, 1, 1]})
    assert json.loads(path.read_text())["box"] == [0, 0, 1, 1]
