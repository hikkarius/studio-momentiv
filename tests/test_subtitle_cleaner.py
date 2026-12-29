"""subtitle_cleaner.py: «Почистити субтитри» — Gemini's corrected lines are laid over the SAME words (timing never moves)."""
import json
import shutil
import subprocess
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import subtitle_cleaner as sc
from backend import db, server
from backend.server import app

client = TestClient(app)


def W(*texts, gap=0.3):
    out, t = [], 0.0
    for k, x in enumerate(texts):
        out.append({"id": f"{10 + t:.2f}", "start": round(t, 2), "end": round(t + 0.25, 2), "word": x})
        t += gap
    return out


# ─── Laying new text over old words ──────────────────────────────────────────

def test_same_words_new_punctuation_and_case():
    assert sc.align_line(["привіт", "як", "справи"], "Привіт, як справи?") == ["Привіт,", "як", "справи?"]


def test_missing_ne_joins_the_next_word():
    assert sc.align_line(["я", "знаю", "це"], "Я не знаю це") == ["Я", "не знаю", "це"]


def test_long_inserted_word_joins_the_previous_word():
    assert sc.align_line(["ну", "давай"], "ну блін давай") == ["ну", "блін", "давай"] or \
        sc.align_line(["ну", "давай"], "ну блін давай") == ["ну блін", "давай"]
    assert sc.align_line(["ну", "давай"], "ну давай поїхали") == ["ну", "давай поїхали"]


def test_misheard_word_replaced_in_place():
    assert sc.align_line(["це", "було", "супер", "кліво"], "Це було супер клёво") == ["Це", "було", "супер", "клёво"]


def test_dropped_word_goes_empty_and_empty_line_removes_all():
    assert sc.align_line(["а", "так", "так", "ось"], "А так ось") == ["А", "так", "", "ось"] or \
        sc.align_line(["а", "так", "так", "ось"], "А так ось") == ["А", "", "так", "ось"]
    assert sc.align_line(["дякую", "за", "перегляд"], "") == ["", "", ""]


def test_runaway_answer_is_not_trusted():
    old = ["так"]
    assert sc.align_line(old, "так " + "бла " * 20) == old


def test_word_count_always_kept():
    old = ["a", "b", "c", "d", "e"]
    for new in ["x", "x y z w v u t", "a b c", "q a w b e c", "a, b. c d e!"]:
        assert len(sc.align_line(old, new)) == len(old)


def test_lines_split_on_pause_and_length():
    words = W(*["w"] * 12)
    assert [len(x) for x in sc.make_lines(words)] == [10, 2]
    words[5]["start"] += 2.0
    assert [len(x) for x in sc.make_lines(words)][0] == 5


def test_plan_changes_returns_only_changed_ids_and_rows():
    words = W("я", "знаю", "це", "кліво")
    lines = [[0, 1], [2, 3]]
    out = sc.plan_changes(words, lines, [{"n": 0, "t": "Я не знаю"}, {"n": 1, "t": "це кліво"}, {"n": 9, "t": "зайве"}, "сміття"])
    assert out["next"] == {words[0]["id"]: "Я", words[1]["id"]: "не знаю"}
    assert out["changed"] == 2 and len(out["rows"]) == 1
    assert out["rows"][0]["was"] == "я знаю" and out["rows"][0]["now"] == "Я не знаю"


def test_prompt_has_timed_numbered_lines():
    words = W("hola", "que", "tal")
    p = sc.build_prompt(words, sc.make_lines(words), "іспанська")
    assert "0|0:00.0-0:00.8|hola que tal" in p and "іспанська" in p
    assert "НЕ перекладай" in p and "російською" in p   # spoken language is kept (Russian stays Russian)


def test_clean_clip_uses_one_request_and_keeps_ids(monkeypatch):
    monkeypatch.setattr(sc, "clip_audio", lambda *a, **k: b"mp3")
    calls = []

    def ask(audio, prompt):
        calls.append(prompt)
        return [{"n": 0, "t": "No sé, wey."}], "fake-lite"
    words = W("se", "wey")
    out = sc.clean_clip("x.mp4", 10.0, 20.0, words, "іспанська", ask=ask)
    assert len(calls) == 1 and out["model"] == "fake-lite"
    assert out["next"] == {words[0]["id"]: "No sé,", words[1]["id"]: "wey."}


def test_clean_clip_refuses_empty_and_too_long():
    with pytest.raises(sc.CleanError):
        sc.clean_clip("x.mp4", 0, 10, [{"id": "1.00", "start": 0, "end": 1, "word": " "}], "uk", ask=lambda a, p: ([], "m"))
    with pytest.raises(sc.CleanError):
        sc.clean_clip("x.mp4", 0, 400, W("a"), "uk", ask=lambda a, p: ([], "m"))


# ─── Gemini: fallback and honest errors ──────────────────────────────────────

class FakeModels:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return SimpleNamespace(text=a)


def test_ask_gemini_sends_audio_and_falls_back(monkeypatch):
    import ai_selector as ai
    monkeypatch.setattr(ai, "mark_exhausted_today", lambda m: None)
    fm = FakeModels([RuntimeError("503 UNAVAILABLE"), json.dumps([{"n": 0, "t": "ok"}])])
    data, model = sc.ask_gemini(b"ID3fake", "prompt", models=["m1", "m2"], client=SimpleNamespace(models=fm))
    assert model == "m2" and data == [{"n": 0, "t": "ok"}]
    part = fm.calls[1][1][0]
    assert part.inline_data.mime_type == "audio/mp3" and part.inline_data.data == b"ID3fake"


@pytest.mark.parametrize("err, msg", [
    ("429 RESOURCE_EXHAUSTED quota", sc.QUOTA_MESSAGE),
    ("400 API key not valid", sc.BAD_KEY_MESSAGE),
    ("503 UNAVAILABLE", sc.BUSY_MESSAGE),
])
def test_ask_gemini_errors_are_plain_ukrainian(monkeypatch, err, msg):
    import ai_selector as ai
    monkeypatch.setattr(ai, "mark_exhausted_today", lambda m: None)
    fm = FakeModels([RuntimeError(err), RuntimeError(err)])
    with pytest.raises(sc.CleanError) as e:
        sc.ask_gemini(b"x", "p", models=["m1", "m2"], client=SimpleNamespace(models=fm))
    assert str(e.value) == msg


OK_ANSWER = json.dumps([{"n": 0, "t": "ok"}])


def _ask(monkeypatch, answers, line_count=1, models=("m1", "m2")):
    import ai_selector as ai
    monkeypatch.setattr(ai, "mark_exhausted_today", lambda m: None)
    monkeypatch.setattr(ai, "_rate_limiter", ai._RateLimiter())
    fm = FakeModels(answers)
    return fm, lambda: sc.ask_gemini(b"x", "p", models=list(models), client=SimpleNamespace(models=fm), line_count=line_count)


def test_ask_gemini_does_not_wait_for_minutes(monkeypatch):
    """Google once held a request for 91 s; the studio's common limit is 120 s for EACH model."""
    seen = []
    fm, ask = _ask(monkeypatch, [OK_ANSWER])
    real = fm.generate_content
    fm.generate_content = lambda model, contents, config: (seen.append(config.http_options.timeout), real(model, contents, config))[1]
    ask()
    assert seen == [sc.REQUEST_TIMEOUT_MS] and sc.REQUEST_TIMEOUT_MS <= 30_000


def test_hung_model_is_replaced_by_the_next_one(monkeypatch):
    fm, ask = _ask(monkeypatch, [TimeoutError("The read operation timed out"), OK_ANSWER])
    assert ask()[1] == "m2"


@pytest.mark.parametrize("errors, msg", [
    ([TimeoutError("The read operation timed out")] * 2, sc.SLOW_MESSAGE),
    ([RuntimeError("504 DEADLINE_EXCEEDED")] * 2, sc.SLOW_MESSAGE),
    ([OSError("[Errno 11001] getaddrinfo failed")] * 2, sc.OFFLINE_MESSAGE),
    ([TimeoutError("timed out"), RuntimeError("503 UNAVAILABLE high demand")], sc.SLOW_MESSAGE),
    ([RuntimeError("429 quota"), RuntimeError("503 UNAVAILABLE")], sc.BUSY_MESSAGE),
    (["[]", "[]"], sc.BAD_ANSWER_MESSAGE),
    (["not json", ""], sc.BAD_ANSWER_MESSAGE),
    ([RuntimeError("something new")] * 2, sc.FAILED_MESSAGE),
])
def test_the_reason_is_named(monkeypatch, errors, msg):
    _, ask = _ask(monkeypatch, errors)
    with pytest.raises(sc.CleanError) as e:
        ask()
    assert str(e.value) == msg


def test_all_models_out_of_today_is_a_limit_not_busy(monkeypatch):
    _, ask = _ask(monkeypatch, [], models=())
    with pytest.raises(sc.CleanError) as e:
        ask()
    assert str(e.value) == sc.QUOTA_DAY_MESSAGE


def test_used_up_minute_is_not_waited_for(monkeypatch):
    import ai_selector as ai
    fm, ask = _ask(monkeypatch, [OK_ANSWER])
    monkeypatch.setattr(ai, "_max_rpm", lambda: 2)
    for _ in range(2):
        ai._rate_limiter.acquire("m1", 2)
    assert ask()[1] == "m2" and [m for m, _ in fm.calls] == ["m2"]
    ai._rate_limiter.acquire("m2", 2)
    with pytest.raises(sc.CleanError) as e:
        ask()
    assert str(e.value) == sc.MINUTE_MESSAGE


@pytest.mark.parametrize("answer, count, ok", [
    ([{"n": 0, "t": "a"}, {"n": 1, "t": ""}], 2, True),     # one phantom line is a real answer
    ([{"n": 0, "t": ""}, {"n": 1, "t": ""}], 2, False),     # would wipe all the subtitles
    ([{"n": 0, "t": "a"}], 4, False),                       # a cut-off answer is not «nothing to fix»
    ([{"n": 90, "t": "a"}], 1, False),
    ("text", 1, False),
])
def test_check_answer(answer, count, ok):
    if ok:
        sc.check_answer(answer, count)
    else:
        with pytest.raises(sc.BadAnswer):
            sc.check_answer(answer, count)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_clip_audio_is_small_mono_mp3_without_files(tmp_path):
    src = tmp_path / "v.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=8", "-ac", "2", str(src)],
                   check=True, timeout=30)
    before = set(tmp_path.iterdir())
    data = sc.clip_audio(str(src), 2.0, 6.0)
    assert set(tmp_path.iterdir()) == before
    assert 8_000 < len(data) < 40_000   # 4 s at 32 kbit/s ≈ 16 KB


# ─── Endpoint ────────────────────────────────────────────────────────────────

def _project(src):
    pid = f"test_clean_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Подкаст", str(src), 600)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 40.0, "title": "Т", "score": 90}])
    return pid


def test_long_span_with_glue_gap_counts_played_length(monkeypatch):
    monkeypatch.setattr(sc, "clip_audio_spans", lambda *a, **k: b"mp3")
    seen = []
    words = [{"id": "a", "start": 1.0, "end": 1.5, "word": "one"}, {"id": "b", "start": 400.0, "end": 400.5, "word": "two"}]
    # span 0..500 s, but 380 s of it is the glue seam: only 120 s play
    out = sc.clean_clip("x.mp4", 0, 500, words, "uk", ask=lambda a, p: (seen.append(p) or [], "m"), cuts=[(20.0, 400.0)])
    assert out["words"] == 2
    assert "0:01.0" in seen[0] and "0:20.0" in seen[0]   # second word in play time, not 6:40
    with pytest.raises(sc.CleanError):
        sc.clean_clip("x.mp4", 0, 500, words, "uk", ask=lambda a, p: ([], "m"), cuts=[(20.0, 100.0)])


def test_kept_spans():
    assert sc.kept_spans(0, 10, []) == [(0, 10)]
    assert sc.kept_spans(0, 10, [(2, 3), (8, 9)]) == [(0, 2), (3, 8), (9, 10)]


def test_endpoint_passes_clip_bounds_and_language(monkeypatch, tmp_path):
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    pid = _project(src)
    seen = {}
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], [], "es"))

    def fake_clean(source, start, end, words, lang, cuts=None):
        seen.update(source=source, start=start, end=end, words=words, lang=lang)
        return {"next": {}, "rows": [], "changed": 0, "model": "m", "words": 1}
    monkeypatch.setattr(server.subtitle_cleaner, "clean_clip", fake_clean)
    r = client.post(f"/api/projects/{pid}/clips/1/clean-subtitles",
                    json={"words": [{"id": "10.50", "start": 0.5, "end": 0.9, "word": "hola"}]})
    assert r.status_code == 200
    assert seen["start"] == 10.0 and seen["end"] == 40.0 and seen["words"][0]["word"] == "hola"
    assert seen["lang"] != "es"   # a human language name goes into the prompt, not the code


def test_endpoint_error_is_plain_text(monkeypatch, tmp_path):
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    pid = _project(src)
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], [], "uk"))

    def boom(*a, **k):
        raise sc.CleanError(sc.QUOTA_MESSAGE)
    monkeypatch.setattr(server.subtitle_cleaner, "clean_clip", boom)
    r = client.post(f"/api/projects/{pid}/clips/1/clean-subtitles", json={"words": []})
    assert r.status_code == 503 and r.json()["detail"] == sc.QUOTA_MESSAGE


def test_endpoint_missing_video(tmp_path):
    pid = _project(tmp_path / "gone.mp4")
    r = client.post(f"/api/projects/{pid}/clips/1/clean-subtitles", json={"words": []})
    assert r.status_code == 404


# ─── Real answers from the laptop check (2026-12-15): Gemini moves words between lines and repeats lines ─

def _case(pairs):
    words, lines, ans, t = [], [], [], 0.0
    for n, (was, now) in enumerate(pairs):
        ln = []
        for x in was.split():
            words.append({"id": f"{t:.2f}", "start": t, "end": t + 0.2, "word": x})
            ln.append(len(words) - 1)
            t += 0.3
        lines.append(ln)
        ans.append({"n": n, "t": now})
    return words, lines, ans


def test_words_moved_to_another_line_stay_on_their_own_time():
    words, lines, ans = _case([
        ("Miguel Ángel, ¿quién es? Ah, bueno,", "Miguel Ángel, ¿quién es?"),
        ("él ya lo sabe, como", "Ah, bueno, él ya lo sabe, como"),
    ])
    out = sc.plan_changes(words, lines, ans)
    assert out["changed"] == 0 and out["rows"] == []


def test_a_repeated_line_does_not_replace_what_was_said():
    words, lines, ans = _case([
        ("Харьков, Київ, Днепр, Одеса,", "Харьков, Київ, Днепр, Одеса, Вінниця, Полтава, Львов."),
        ("дуже часто в тік -токі попадалася.", "Харьков, Київ, Днепр, Одеса, Вінниця, Полтава, Львов."),
    ])
    out = sc.plan_changes(words, lines, ans)
    said = [out["next"].get(w["id"], w["word"]) for w in words[4:]]
    assert said == ["дуже", "часто", "в", "тік", "-токі", "попадалася."]


def test_long_run_of_dropped_words_is_kept_unless_line_is_phantom():
    words, lines, ans = _case([("a b c d e f g h", "a h")])
    assert sc.plan_changes(words, lines, ans)["changed"] == 0
    words, lines, ans = _case([("дякую за перегляд", ""), ("так", "Так.")])
    out = sc.plan_changes(words, lines, ans)
    assert [out["next"][w["id"]] for w in words[:3]] == ["", "", ""]


def test_skipped_line_stays():
    words, lines, ans = _case([("я знаю", "Я не знаю"), ("ну так", "")])
    out = sc.plan_changes(words, lines, ans[:1])
    assert out["next"] == {words[0]["id"]: "Я", words[1]["id"]: "не знаю"}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_pieces_are_read_with_a_seek_and_sound_as_before(tmp_path, monkeypatch):
    """The pieces keep their place and length, near ones share a seek, a far one has its own."""
    src = tmp_path / "v.wav"  # the tone gets higher all the time: every moment sounds different
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='sin(2*PI*(200*t+5*t*t))':d=120:s=16000", str(src)],
                   check=True, timeout=30)
    spans = [(50.0, 52.0), (53.0, 54.5), (100.0, 101.0)]
    cmds, real = [], subprocess.run
    monkeypatch.setattr(sc.subprocess, "run", lambda cmd, **k: (cmds.append(cmd), real(cmd, **k))[1])
    mp3 = sc.clip_audio_spans(str(src), spans)
    assert [cmds[0][i + 1] for i, x in enumerate(cmds[0]) if x == "-ss"] == ["50.000", "100.000"]
    pcm = np.frombuffer(real(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ar", "16000", "-"], input=mp3,
                             capture_output=True, timeout=30).stdout, np.int16)
    assert abs(len(pcm) / 16000 - 4.5) < 0.15
    for at, t in ((1.0, 51.0), (2.75, 53.75), (4.0, 100.5)):  # play time -> source time
        cut = pcm[int(at * 16000) - 1600:int(at * 16000) + 1600]
        hz = np.abs(np.fft.rfft(cut * np.hanning(len(cut)))).argmax() * 16000 / len(cut)
        assert abs(hz - (200 + 10 * t)) < 12, (at, hz)
