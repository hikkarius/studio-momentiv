"""Smart «Авто» framing: who is in each shot, who talks, split screen when both do, «Кого показувати»."""
import shutil
import subprocess

import pytest

import vertical_render as vr

LEFT, RIGHT = 0.25, 0.75


def face(x, mouth=-1, h=0.18):
    return [x, 0.4, 0.07, h, 0.9, mouth]


def two_shot(t0, t1, mouth_l, mouth_r, step=0.25):
    """Samples of a wide shot with two people; mouth_l/r: f(t) → mouth movement."""
    out, t = [], t0
    while t < t1 - 1e-6:
        out.append([round(t, 3), [face(LEFT, mouth_l(t)), face(RIGHT, mouth_r(t))]])
        t += step
    return out


TALK, QUIET = (lambda t: 0.8), (lambda t: 0.1)


def plan(samples, duration, **extra):
    return vr.plan_layout({"w": 1920, "h": 1080, "samples": samples, "cuts": extra.pop("cuts", []), **extra}, "auto", duration)


def part_at(lay, t):
    return next(p for p in lay.parts if p["t0"] <= t < p["t1"])


def x_at(keys, t):
    for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
        if t0 <= t < t1:
            u = (t - t0) / (t1 - t0)
            return x0 + (x1 - x0) * u * u * (3 - 2 * u)
    return keys[-1][1] if t >= keys[-1][0] else keys[0][1]


def test_two_people_the_one_who_talks_is_on_screen():
    # left person talks for 4 s, then the right one answers
    s = two_shot(0, 4, TALK, QUIET) + two_shot(4, 8, QUIET, TALK)
    lay = plan(s, 8)
    assert lay.kind == "track" and lay.two
    assert abs(x_at(lay.keyframes, 2) - LEFT) < 0.02
    assert abs(x_at(lay.keyframes, 6) - RIGHT) < 0.02
    switch = [k for k in lay.keyframes if abs(k[1] - RIGHT) < 0.01][0][0]
    assert 3.5 <= switch <= 4.3  # a hard switch at the turn, not a pan across the table


def test_both_talking_is_split_screen_only_while_they_do():
    s = two_shot(0, 4, TALK, QUIET) + two_shot(4, 8, TALK, TALK)
    lay = plan(s, 8)
    assert lay.kind == "mix"
    assert part_at(lay, 1)["kind"] == "one"
    sp = part_at(lay, 6)
    assert sp["kind"] == "split" and sp["split"][0][0] < sp["split"][1][0]  # left person on top
    assert 3.5 <= sp["t0"] <= 4.3


def test_no_telling_who_talks_falls_back_to_split():
    # old cached faces without mouth data: both people stay visible, like before
    s = two_shot(0, 5, lambda t: -1, lambda t: -1)
    lay = plan(s, 5)
    assert lay.kind == "split" and lay.two


def test_a_short_yes_of_the_listener_does_not_move_the_camera():
    s = two_shot(0, 3, TALK, QUIET) + two_shot(3, 3.75, QUIET, TALK) + two_shot(3.75, 7, TALK, QUIET)
    lay = plan(s, 7)
    assert lay.kind == "track"
    assert all(abs(x - LEFT) < 0.02 for _, x in lay.keyframes)


def test_silence_keeps_who_is_on_screen():
    # right person talks, then silence where the left one fidgets with the mouth: no speech → no switch
    s = two_shot(0, 4, QUIET, TALK) + two_shot(4, 7, TALK, QUIET)
    lay = plan(s, 7, speech=[(0.0, 3.9)])
    assert all(abs(x - RIGHT) < 0.02 for _, x in lay.keyframes)


def test_multicam_close_ups_stay_whole_and_only_the_wide_shot_is_split():
    """The bad clip: a static split on every shot showed a mic arm in the close-ups."""
    close_her = [[t / 4, [face(0.6, 0.5, h=0.42)]] for t in range(0, 6)]             # 0-1.5 s
    wide = two_shot(1.5, 6, lambda t: -1, lambda t: -1)                             # 1.5-6 s
    close_him = [[6 + t / 4, [face(0.45, 0.5, h=0.4)]] for t in range(0, 12)]        # 6-9 s
    lay = plan(close_her + wide + close_him, 9, cuts=[1.5, 6.0])
    assert lay.kind == "mix"
    assert part_at(lay, 0.5)["kind"] == "one" and abs(x_at(lay.keyframes, 0.5) - 0.6) < 0.02
    assert part_at(lay, 3)["kind"] == "split"
    assert part_at(lay, 7)["kind"] == "one" and abs(x_at(lay.keyframes, 7) - 0.45) < 0.02
    assert part_at(lay, 3)["t0"] == pytest.approx(1.5) and part_at(lay, 7)["t0"] == pytest.approx(6.0)


def test_shot_without_faces_shows_the_whole_frame():
    s = [[t / 4, [face(0.6, 0.5)]] for t in range(0, 12)] + [[3 + t / 4, []] for t in range(0, 8)]
    lay = plan(s, 5, cuts=[3.0])
    assert lay.kind == "mix" and part_at(lay, 4)["kind"] == "blur"


def test_users_choice_wins_from_its_moment():
    s = two_shot(0, 8, TALK, QUIET)
    lay = plan(s, 8, focus=[[4.0, "right"]])
    assert abs(x_at(lay.keyframes, 2) - LEFT) < 0.02
    assert abs(x_at(lay.keyframes, 6) - RIGHT) < 0.02
    lay = plan(s, 8, focus=[[0.0, "both"], [5.0, "auto"]])
    assert part_at(lay, 2)["kind"] == "split" and part_at(lay, 6)["kind"] == "one"


def test_two_people_close_together_share_one_crop():
    s = [[t / 4, [face(0.45, 0.8), face(0.55, 0.1)]] for t in range(0, 20)]
    lay = plan(s, 5)
    assert lay.kind == "track" and abs(lay.keyframes[0][1] - 0.5) < 0.02


def test_focus_and_speech_move_to_the_cut_timeline():
    f = vr.faces_on_cut_timeline({"w": 1920, "h": 1080, "samples": [], "speech": [(0.0, 1.0), (3.0, 4.0)],
                                  "focus": [[3.5, "left"]]}, [(1.5, 2.5)])
    assert f["speech"] == [(0.0, 1.0), (2.0, 3.0)]
    assert f["focus"] == [(2.5, "left")]


def test_speech_spans_merge_words():
    words = [{"start": 0.0, "end": 0.4}, {"start": 0.5, "end": 0.9}, {"start": 2.0, "end": 2.3}]
    assert vr.speech_spans(words) == [(0.0, 0.9), (2.0, 2.3)]


def test_normalize_focus():
    o = vr.normalize_opts({"focus": [[3.04, "right"], [1, "left"], [2, "nobody"], ["x", "both"], [3.0, "both"]]})
    assert o["focus"] == [[1.0, "left"], [3.0, "both"]]
    assert vr.normalize_opts({"focus": "right"})["focus"] == []
    assert "focus" not in vr.template_of({"focus": [[1, "left"]]})
    a = vr.cache_key(0, 5, vr.normalize_opts({}), True)
    assert a != vr.cache_key(0, 5, vr.normalize_opts({"focus": [[1, "left"]]}), True)


def test_mouth_motion_tells_talking_from_listening():
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(1)
    a = rng.integers(60, 200, (360, 640)).astype(np.uint8)
    b = a.copy()
    lm = lambda x: [x - 15, 150, x + 15, 150, x, 170, x - 15, 190, x + 15, 190]  # eyes, nose, mouth corners
    talker, listener = (285, 140, 70, 90, 0.9, lm(320)), (485, 140, 70, 90, 0.9, lm(520))
    b[180:215, 300:340] = 255 - b[180:215, 300:340]  # the talker's mouth opens
    m = vr.mouth_motion(a, [talker, listener], b, [talker, listener])
    assert m[0] > 0.5 and m[1] < 0.05
    assert vr.mouth_motion(a, [talker], b, []) == [None]  # the face is gone on the next frame


# ─── Real render of a «mix» plan ─────────────────────────────────────────────

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


@needs_ffmpeg
@pytest.mark.parametrize("cuts", [None, [(1.7, 2.3)]])
def test_render_mix_real(tmp_path, cuts):
    np = pytest.importorskip("numpy")
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=black:size=640x360:rate=25:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=300:d=6",
                    "-vf", "drawbox=x=60:y=40:w=30:h=100:color=white:t=fill,drawbox=x=540:y=40:w=30:h=100:color=white:t=fill",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                   check=True, timeout=60)
    dur = 6.0 - (0.6 if cuts else 0.0)
    lay = vr.Layout("mix", keyframes=[(0.0, 75 / 640)], parts=[
        {"t0": 0.0, "t1": 1.5, "kind": "one", "split": []},
        {"t0": 1.5, "t1": 3.5, "kind": "split", "split": [(75 / 640, 0.25, 0.62), (555 / 640, 0.25, 0.62)]},
        {"t0": 3.5, "t1": dur, "kind": "blur", "split": []}])
    out = tmp_path / "v916.mp4"
    vr.render_vertical(str(src), 0.0, 6.0, str(out), lay, None, cuts_rel=cuts)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=54:96,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, timeout=60).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 96, 54)
    assert abs(len(frames) - dur * 30) <= 3
    lit = lambda f: (f > 128).mean()
    one, split, whole = frames[int(0.7 * 30)], frames[int(2.8 * 30)], frames[int(4.5 * 30)]
    assert lit(one[:, 15:40]) > 0.06                             # one person, big, in the middle
    assert lit(split[:48]) > 0.05 and lit(split[48:]) > 0.05     # one person in each half
    assert lit(whole) < 0.05                                     # the whole frame: two small boxes


# ─── API ─────────────────────────────────────────────────────────────────────

def test_plan_endpoint_takes_the_focus_choice_right_away(tmp_path, monkeypatch):
    import json
    from tests.test_vertical_render import _project_with_clip, client, server
    pid, idx, _ = _project_with_clip(tmp_path)
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 1920, "h": 1080, "cuts": [],
                                                              "samples": two_shot(0, 5, TALK, QUIET)})
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: None)
    url = f"/api/projects/{pid}/clips/{idx}/vertical-plan"
    lay = client.get(url).json()["layout"]
    assert lay["kind"] == "track" and lay["two"] and abs(lay["keyframes"][0][1] - LEFT) < 0.02
    lay = client.get(url, params={"focus": json.dumps([[0, "right"]])}).json()["layout"]
    assert abs(lay["keyframes"][0][1] - RIGHT) < 0.02
    lay = client.get(url, params={"focus": "not json"}).json()["layout"]
    assert abs(lay["keyframes"][0][1] - LEFT) < 0.02


def test_a_segment_is_two_marks_and_the_rest_stays_as_it_was():
    """«Кадр по секундах»: «from 2 to 5 the right one» is the marks [2, right] and [5, auto]; before and after, «Авто»."""
    s = two_shot(0, 8, TALK, QUIET)  # the left person talks all the time
    lay = plan(s, 8, focus=[[2.0, "right"], [5.0, "auto"]])
    assert abs(x_at(lay.keyframes, 1) - LEFT) < 0.02
    assert abs(x_at(lay.keyframes, 3.5) - RIGHT) < 0.02
    assert abs(x_at(lay.keyframes, 7) - LEFT) < 0.02
    # a segment in the middle of another choice: «both» 0..8 with «left» 3..4 inside, then «both» again
    lay = plan(s, 8, focus=[[0.0, "both"], [3.0, "left"], [4.0, "both"]])
    assert part_at(lay, 1)["kind"] == "split" and part_at(lay, 3.5)["kind"] == "one" and part_at(lay, 6)["kind"] == "split"


def _wide_two_shot(n=40):
    """A wide shot like a real podcast (made-up numbers): a man on the left whose face drifts next to a face-like
    thing on the wall, a man on the right, two more face-like things, """
    out = []
    for i in range(n):
        t = i * 0.25
        left_x = 0.34 if 18 <= i < 28 else 0.27  # leans towards the face on the wall: the tracker follows that one, his own track ends
        fs = [[left_x, 0.29, 0.046, 0.10, 0.85, 0.2],
              [0.37, 0.40, 0.033, 0.074, 0.91, 0.1], [0.47, 0.44, 0.027, 0.063, 0.88, 0.1], [0.57, 0.44, 0.025, 0.058, 0.88, 0.1],
              [0.76, 0.26, 0.036, 0.09, 0.89, 0.2]]
        out.append([t, fs])
    return out


def test_wide_shot_two_men_are_two_people_even_with_a_track_that_broke():
    """«Обидва» must split the screen: the left man's track used to break in two and the two pieces counted as two people."""
    s = _wide_two_shot()
    lay = plan(s, 10, focus=[[0.0, "both"]])
    assert lay.kind == "split"
    people = vr.people_by_time({"samples": s, "cuts": []})
    assert all(len(fs) <= 2 for _, fs in people)  # the face-like things on the wall are not people
    assert sum(1 for _, fs in people if len(fs) == 2) >= 0.6 * len(people)
    assert all(f[0] < 0.4 or f[0] > 0.7 for _, fs in people for f in fs)
    assert people[0][1][0][0] < 0.4 < 0.7 < people[0][1][1][0]  # left, then right


def test_wide_shot_broken_track_still_splits_on_the_two_men(monkeypatch):
    """Since «Авто» tells up to four people apart, a broken track no longer breaks «Обидва» (before, it needed the merge)."""
    monkeypatch.setattr(vr, "_merge_fragments", lambda tracks: tracks)
    lay = plan(_wide_two_shot(), 10, focus=[[0.0, "both"]])
    assert lay.kind == "split" and sorted(round(c[0], 2) for c in lay.split) == [0.27, 0.76]


def test_only_tiny_faces_do_not_crash_the_plan():
    """A far-away shot with only specks for faces gave ZeroDivisionError → «Internal Server Error» in the preview."""
    tiny = [[0.25 * i, [face(0.5, 0.3, h=0.03)]] for i in range(10)]
    assert plan(tiny, 10) is not None


def test_people_samples_are_a_small_summary_of_the_faces():
    from backend.server import _people_samples
    big = [0.3, 0.4, 0.07, 0.18, 0.9, 0.2]
    out = _people_samples({"samples": [[0.25 * i, [big, [0.7, 0.4, 0.07, 0.18, 0.3, 0.1]]] for i in range(10)]})
    assert all(fs == [[0.3, 0.4, 0.07, 0.18]] for _, fs in out)  # a weak face is left out
    # a speck next to a big face is not a person (the plan drops it too)
    out = _people_samples({"samples": [[0.25 * i, [big, [0.97, 0.4, 0.02, 0.04, 0.9, 0.1]]] for i in range(10)]})
    assert all(len(fs) == 1 for _, fs in out)


# ─── a hand-moved frame for one stretch only ────────────────────────────────────

def test_seg_frames_are_cleaned():
    got = vr.normalize_seg_frames([
        {"t0": 5, "t1": 8, "halves": {"one": [0.1, 0, 1.5]}},
        {"t0": 0, "t1": 4, "halves": {"one": [0.2, 0.0, 1.0], "top": [0, 0, 1]}},
        {"t0": 3, "t1": 6, "halves": {"one": [0.3, 0, 1]}},        # overlaps the first one: dropped
        {"t0": 9, "t1": 9.1, "halves": {"one": [0.3, 0, 1]}},      # too short
        {"t0": 10, "t1": 12, "halves": {}}, "junk", {"t0": "x"}])
    assert [(f["t0"], f["t1"]) for f in got] == [(0.0, 4.0), (5.0, 8.0)]
    assert got[0]["halves"]["top"] == [0.0, 0.0, 1.0]  # a neutral key still overrides the whole-clip frame
    assert vr.normalize_opts({"seg_frames": [{"t0": 1, "t1": 3, "halves": {"one": [0.1, 0, 1]}}]})["seg_frames"][0]["t1"] == 3.0
    assert "seg_frames" not in vr.normalize_opts({})


def _one_person(n=40):
    return [[0.25 * i, [face(0.4, 0.2)]] for i in range(n)]


def test_one_crop_per_stretch_and_the_rest_keeps_the_whole_clip_frame():
    faces = {"w": 1920, "h": 1080, "samples": _one_person(), "cuts": [], "seg_frames": [
        {"t0": 2.0, "t1": 5.0, "halves": {"one": [0.1, 0.0, 1.0]}},
        {"t0": 5.0, "t1": 8.0, "halves": {"one": [-0.1, 0.0, 1.5]}}]}
    lay = vr.plan_layout(faces, "auto", 10)
    opts = vr.normalize_opts({"halves": {"one": [0.02, 0.0, 1.2]}})
    vr.finish_layout(lay, opts)
    assert lay.kind == "mix"
    assert [(p["t0"], p["t1"], p["kind"]) for p in lay.parts] == [(0.0, 2.0, "one"), (2.0, 5.0, "one"), (5.0, 8.0, "one"), (8.0, 10.0, "one")]
    ones = [p["one"] for p in lay.parts]
    assert ones[0] == [0.02, 0.0, 1.2] and ones[3] == [0.02, 0.0, 1.2]          # no own frame: the whole-clip one
    assert ones[1] == [0.1, 0.0, 1.0] and ones[2] == [-0.1, 0.0, 1.5]          # a stretch's own frame replaces it
    d = lay.to_dict()
    assert d["parts"][1]["one"] == [0.1, 0.0, 1.0]
    # the renderer: each part is cropped on its own, with a hard cut at the edges
    g = vr.mix_graph(lay, 1920, 1080)
    import re
    assert "concat=n=4" in g and g.count("trim=") == 4
    crops = re.findall(r"crop=\d+:\d+:x='?([\d.]+)", g)
    assert len(crops) == 4 and crops[0] == crops[3] and len({crops[0], crops[1], crops[2]}) == 3  # three different frames


def test_split_halves_per_stretch_and_no_frames_means_the_old_plan():
    s = two_shot(0, 10, lambda t: 0.8, lambda t: 0.8)  # both talk: split screen all the time
    lay = plan(s, 10, focus=[[0.0, "both"]])
    assert lay.kind == "split"
    base_top = lay.split[0]
    lay = vr.plan_layout({"w": 1920, "h": 1080, "samples": s, "cuts": [], "focus": [[0.0, "both"]],
                          "seg_frames": [{"t0": 3.0, "t1": 6.0, "halves": {"top": [0.05, 0.0, 1.0]}}]}, "auto", 10)
    vr.finish_layout(lay, vr.normalize_opts({}))
    assert [p["kind"] for p in lay.parts] == ["split"] * 3
    tops = [p["split"][0][0] for p in lay.parts]
    assert abs(tops[0] - base_top[0]) < 1e-6 and abs(tops[1] - (base_top[0] + 0.05)) < 1e-6 and abs(tops[2] - base_top[0]) < 1e-6
    # untouched clips keep their old plan (and cached renders): no frames, no mix
    lay = plan(s, 10, focus=[[0.0, "both"]])
    vr.finish_layout(lay, vr.normalize_opts({}))
    assert lay.kind == "split" and not lay.parts


def test_seg_frames_follow_the_pauses_that_are_cut_out():
    faces = {"w": 1920, "h": 1080, "samples": _one_person(), "cuts": [], "seg_frames": [{"t0": 6.0, "t1": 8.0, "halves": {"one": [0.1, 0, 1]}}]}
    moved = vr.faces_on_cut_timeline(faces, [(1.0, 3.0)])  # 2 s taken out before the stretch
    assert (moved["seg_frames"][0]["t0"], moved["seg_frames"][0]["t1"]) == (4.0, 6.0)


def test_whole_frame_clip_does_not_search_for_faces(tmp_path, monkeypatch):
    """«Весь кадр»: opening the clip only needs the picture size; faces are searched for «Авто» alone."""
    from tests.test_vertical_render import _project_with_clip, client, server
    pid, idx, _ = _project_with_clip(tmp_path)
    monkeypatch.setattr(vr, "probe_size", lambda p: (1920, 1080))
    calls = []
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: calls.append(1) or {"w": 1920, "h": 1080, "cuts": [],
                                                                                "samples": two_shot(0, 5, TALK, QUIET)})
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: None)
    url = f"/api/projects/{pid}/clips/{idx}/vertical-plan"
    lay = client.get(url, params={"frame": "blur"}).json()["layout"]
    assert lay["kind"] == "blur" and calls == []
    client.get(url, params={"frame": "auto"})
    assert calls == [1]


def test_title_only_render_has_its_own_cache_key_and_keeps_the_plate():
    import vertical_render as vr
    opts = vr.normalize_opts({"fx": {"plate": {"on": True}}})
    clean = vr.cache_key(0, 5, opts, False, "T")
    titled = vr.cache_key(0, 5, opts, False, "T", True)
    assert clean != titled
    assert titled != vr.cache_key(0, 5, opts, True, "T")
    assert vr.cache_key(0, 5, opts, False, "T", False) == clean


def test_swap_turns_split_over_only_when_asked_and_leaves_untouched_clips_alone():
    s = two_shot(0, 10, lambda t: 0.8, lambda t: 0.8)
    base = plan(s, 10, focus=[[0.0, "both"]])
    vr.finish_layout(base, vr.normalize_opts({}))
    top, bot = base.split
    assert not base.swapped and "swap" not in vr.normalize_opts({"swap": False})
    lay = plan(s, 10, focus=[[0.0, "both"]])
    vr.finish_layout(lay, vr.normalize_opts({"swap": True}))
    assert lay.swapped and lay.split == [bot, top]
    # one stretch already «swap» + whole-clip swap = the two cancel out
    lay = plan(s, 10, focus=[[0.0, "swap"]])
    vr.finish_layout(lay, vr.normalize_opts({"swap": True}))
    assert lay.split == [top, bot] and not lay.swapped


def test_x_expr_makes_a_hard_jump_for_close_keyframes():
    jump = vr._x_expr([(0.0, 0.2), (1.0, 0.2), (1.0 + vr.JUMP_SPAN - 0.001, 0.6)], 1920, 608)
    move = vr._x_expr([(0.0, 0.2), (1.0, 0.2), (1.5, 0.6)], 1920, 608)
    assert "gte(t," in jump and "clip(" not in jump
    assert "clip(" in move


# ─── three and four people in a shot ─────────────────────────────────────────

L3, M3, R3 = 0.18, 0.5, 0.8


def three_shot(t0, t1, ml, mm, mr, step=0.25):
    out, t = [], t0
    while t < t1 - 1e-6:
        out.append([round(t, 3), [face(L3, ml(t)), face(M3, mm(t)), face(R3, mr(t))]])
        t += step
    return out


def test_people_by_time_keeps_three_people():
    s = three_shot(0, 4, TALK, QUIET, QUIET)
    p = vr.people_by_time({"w": 1920, "h": 1080, "samples": s, "cuts": []})
    assert all(len(fs) == 3 for _, fs in p)
    assert [round(f[0], 2) for f in p[0][1]] == [L3, M3, R3]


def test_a_small_third_person_in_the_background_is_not_a_person():
    s = [[t / 4, [face(L3, 0.8), face(R3, 0.1), face(M3, 0.1, h=0.09)]] for t in range(0, 20)]
    p = vr.people_by_time({"w": 1920, "h": 1080, "samples": s, "cuts": []})
    assert all(len(fs) == 2 for _, fs in p)


def test_middle_person_talks_and_is_on_screen():
    lay = plan(three_shot(0, 8, QUIET, TALK, QUIET), 8)
    assert lay.kind == "track" and lay.two
    assert abs(x_at(lay.keyframes, 4) - M3) < 0.03


def test_left_then_middle_then_right_move_the_camera():
    s = three_shot(0, 4, TALK, QUIET, QUIET) + three_shot(4, 8, QUIET, TALK, QUIET) + three_shot(8, 12, QUIET, QUIET, TALK)
    lay = plan(s, 12)
    assert abs(x_at(lay.keyframes, 2) - L3) < 0.03
    assert abs(x_at(lay.keyframes, 6) - M3) < 0.03
    assert abs(x_at(lay.keyframes, 10) - R3) < 0.03


def test_left_and_right_talking_together_split_on_those_two():
    lay = plan(three_shot(0, 8, TALK, QUIET, TALK), 8)
    assert lay.kind == "split"
    assert sorted(round(c[0], 2) for c in lay.split) == [L3, R3]


def test_middle_choice_wins_over_who_talks():
    lay = plan(three_shot(0, 8, QUIET, QUIET, TALK), 8, focus=[[0.0, "p1"]])
    assert abs(x_at(lay.keyframes, 4) - M3) < 0.03


def test_both_by_hand_splits_on_who_talks_now():
    lay = plan(three_shot(0, 8, QUIET, TALK, TALK), 8, focus=[[0.0, "both"]])
    assert lay.kind == "split"
    assert sorted(round(c[0], 2) for c in lay.split) == [M3, R3]


def test_both_by_hand_with_one_talking_takes_the_one_who_talked_before():
    s = three_shot(0, 4, TALK, QUIET, QUIET) + three_shot(4, 8, QUIET, TALK, QUIET)
    lay = plan(s, 8, focus=[[0.0, "both"]])
    assert lay.kind == "split"
    assert sorted(round(c[0], 2) for c in lay.split) == [L3, M3]


def test_third_choice_needs_a_fourth_person():
    # p2 without a 4th person falls back to who talks
    lay = plan(three_shot(0, 8, QUIET, TALK, QUIET), 8, focus=[[0.0, "p2"]])
    assert abs(x_at(lay.keyframes, 4) - M3) < 0.03
    assert "p1" in vr.FOCUS_CHOICES and "p2" in vr.FOCUS_CHOICES


def test_two_people_still_pick_left_and_right_and_swap_stays_off():
    s = two_shot(0, 8, TALK, TALK)
    lay = plan(s, 8, focus=[[0.0, "both"]])
    assert lay.kind == "split"
    vr.finish_layout(lay, vr.normalize_opts({}))
    assert not lay.swapped
    assert sorted(round(c[0], 2) for c in lay.split) == [LEFT, RIGHT]


# ─── three or more people in one shot (real footage: talk shows, street interviews, a stage) ───

def face_at(x, cy, mouth=-1, h=0.18):
    return [x, cy, 0.07, h, 0.9, mouth]


def crowd(t1, faces, step=0.25):
    out, t = [], 0.0
    while t < t1 - 1e-6:
        out.append([round(t, 3), [list(f) for f in faces]])
        t += step
    return out


def test_standing_people_next_to_a_seated_one_are_all_people():
    # a standing host (high), a seated guest (low, the biggest face) and a standing woman: the row that the
    # poster guard uses must not be the middle between the two biggest faces, or the woman is thrown out
    shot = [(t, fs) for t, fs in crowd(8, [face_at(0.12, 0.15, h=0.16), face_at(0.5, 0.65, h=0.19), face_at(0.84, 0.2, h=0.15)])]
    people = vr._people(shot)
    assert [round(p["cx"], 2) for p in people] == [0.12, 0.5, 0.84]


def test_a_face_far_off_the_row_is_still_a_poster_not_a_guest():
    shot = [(t, fs) for t, fs in crowd(8, [face_at(0.15, 0.3), face_at(0.5, 0.32), face_at(0.82, 0.31), face_at(0.95, 0.95, h=0.17)])]
    assert [round(p["cx"], 2) for p in vr._people(shot)] == [0.15, 0.5, 0.82]


def test_three_people_a_clear_lead_in_odds_is_one_speaker_not_a_split():
    # 0.98 against 0.83 is no 1.4x on the chances, but it is 7x on the odds: the left one talks, the middle one only moves
    s = crowd(8, [face_at(0.18, 0.4, 0.98), face_at(0.5, 0.4, 0.83), face_at(0.8, 0.4, 0.1)])
    lay = plan(s, 8)
    assert lay.kind == "track"
    assert abs(x_at(lay.keyframes, 4) - 0.18) < 0.03


def test_three_people_two_close_scores_are_still_a_split():
    s = crowd(8, [face_at(0.18, 0.4, 0.93), face_at(0.5, 0.4, 0.88), face_at(0.8, 0.4, 0.1)])
    lay = plan(s, 8)
    assert lay.kind == "split"
    assert sorted(round(c[0], 2) for c in lay.split) == [0.18, 0.5]


def test_two_people_keep_the_old_ratio_rule():
    # with two people nothing changed: 0.98 against 0.83 is still «both»
    lay = plan(two_shot(0, 8, lambda t: 0.98, lambda t: 0.83), 8)
    assert lay.kind == "split"


def test_solo_never_splits_by_itself():
    """«Не ділити екран на двох»: whoever is on the screen stays while both talk; «Обидва» by hand still splits."""
    s = two_shot(0, 4, QUIET, TALK) + two_shot(4, 8, TALK, TALK)
    assert plan(s, 8).kind == "mix"
    lay = plan(s, 8, solo=True)
    assert lay.kind == "track" and lay.two
    assert abs(x_at(lay.keyframes, 6) - x_at(lay.keyframes, 2)) < 0.03 and x_at(lay.keyframes, 6) > 0.5  # the right one, all along
    unknown = plan(two_shot(0, 5, lambda t: -1, lambda t: -1), 5, solo=True)
    assert unknown.kind == "track" and len({round(k[1], 2) for k in unknown.keyframes}) == 1  # one person, no jumping
    assert plan(s, 8, solo=True, focus=[[0.0, "both"]]).kind == "split"
    turns = plan(two_shot(0, 4, TALK, QUIET) + two_shot(4, 8, QUIET, TALK), 8, solo=True)
    assert x_at(turns.keyframes, 2) < 0.5 < x_at(turns.keyframes, 7)  # it still follows who talks


def test_solo_is_stored_only_when_on():
    assert vr.normalize_opts({"solo": True})["solo"] is True
    assert "solo" not in vr.normalize_opts({"solo": False}) and "solo" not in vr.normalize_opts({})


# ─── «Прибрати паузи»: the phone shows the frame the render makes ────────────

def _crop_at(keys, t):
    """cropX() of vertical.js."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
        if t < t1:
            u = (t - t0) / max(0.001, t1 - t0)
            return x0 if t1 - t0 <= vr.JUMP_SPAN else x0 + (x1 - x0) * u * u * (3 - 2 * u)
    return keys[-1][1]


def _shown(lay, t):
    """What is on screen at t: the part's kind with its boxes, and the crop centre when one crop is shown."""
    p = next((p for p in lay["parts"] if t < p["t1"]), lay["parts"][-1]) if lay["kind"] == "mix" else lay
    one = p["kind"] in ("one", "track")
    return ("one" if one else p["kind"], [] if one else p["split"], round(_crop_at(lay["keyframes"], t), 3) if one else None)


def _clip_with_pauses(seed):
    import random
    rnd = random.Random(seed)
    samples, cuts, t = [], [], 0.0
    while t < 24:
        end = t + rnd.uniform(2, 6)
        kind, xs = rnd.choice(["one", "two", "none"]), (rnd.uniform(0.2, 0.4), rnd.uniform(0.6, 0.8))
        turn = rnd.uniform(1, 3)
        while len(samples) / 4 < min(end, 24):
            at = len(samples) / 4
            talk = int(at / turn) % 2
            samples.append([at, [] if kind == "none" else [face(xs[talk], 0.8)] if kind == "one"
                            else [face(x, 0.8 if i == talk else 0.1) for i, x in enumerate(xs)]])
        t = end
        cuts.append(round(end, 3))
    pauses_cut, t = [], rnd.choice([0.0, 0.7])
    while t < 21:
        pauses_cut.append((round(t, 3), round(t + rnd.uniform(0.3, 1.4), 3)))
        t += rnd.uniform(1.8, 4)
    faces = {"w": 1920, "h": 1080, "samples": samples, "cuts": [c for c in cuts if c < 24],
             "focus": [[round(rnd.uniform(2, 20), 1), rnd.choice(["left", "right", "both"])]],
             "seg_frames": [{"t0": 9.0, "t1": 13.0, "halves": {"one": [0.05, 0, 1.2], "top": [0.05, 0, 1.0]}}] if seed % 2 else []}
    return faces, pauses_cut


@pytest.mark.parametrize("seed", range(40))
def test_preview_plan_shows_the_frame_of_the_render_when_pauses_are_cut(seed):
    import pauses
    faces, cuts_rel = _clip_with_pauses(seed)
    lay = vr.plan_layout(vr.faces_on_cut_timeline(faces, cuts_rel), "auto", 24 - sum(b - a for a, b in cuts_rel))
    vr.finish_layout(lay, vr.normalize_opts({}))
    render = lay.to_dict()
    phone = vr.on_source_timeline(lay, faces, cuts_rel).to_dict()
    wrong = []
    for k in range(24 * 25):
        t = k / 25
        m = pauses.map_time(t, cuts_rel)
        near = min((abs(t - e) for c in cuts_rel for e in c), default=1)
        if m is not None and near > 0.03 and _shown(render, m) != _shown(phone, t):  # one frame around a join is a matter of rounding
            wrong.append(t)
    assert wrong == []


def test_marks_of_the_plan_stay_between_the_same_two_samples():
    """The lane under the phone writes edges' marks into «Кого показувати»: they are times of the clip with its pauses."""
    faces = {"w": 1920, "h": 1080, "samples": two_shot(0, 10, lambda t: 0.8 if t < 6 else 0.1, lambda t: 0.1 if t < 6 else 0.8), "cuts": []}
    cuts_rel = [(2.0, 3.5)]
    lay = vr.plan_layout(vr.faces_on_cut_timeline(faces, cuts_rel), "auto", 8.5)
    vr.on_source_timeline(lay, faces, cuts_rel)
    assert lay.edges[0][0] == pytest.approx(3.5) and 1.75 < lay.edges[0][1] <= 3.5
    talk = lay.edges[-1]
    assert 5.4 < talk[0] < 6.4 and abs(talk[1] - talk[0]) <= 0.25


def test_plan_endpoint_plans_the_camera_without_the_cut_pauses(tmp_path, monkeypatch):
    from tests.test_vertical_render import _project_with_clip, client, server
    pid, idx, _ = _project_with_clip(tmp_path)
    # a person in the pause who is not in the clip any more: the phone followed them, the file did not
    s = [[k / 4, [face(LEFT if k < 6 else RIGHT if k < 12 else LEFT, 0.8)]] for k in range(20)]
    monkeypatch.setattr(vr, "detect_faces", lambda *a, **k: {"w": 1920, "h": 1080, "cuts": [], "samples": s})
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: None)
    url = f"/api/projects/{pid}/clips/{idx}/vertical-plan"
    xs = lambda: {round(x, 2) for _, x in client.get(url).json()["layout"]["keyframes"]}
    assert xs() == {LEFT, RIGHT}
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"cuts": [[11.5, 13.0]]})
    assert xs() == {LEFT}
    client.patch(f"/api/projects/{pid}/clips/{idx}", json={"cuts_off": True})
    assert xs() == {LEFT, RIGHT}
