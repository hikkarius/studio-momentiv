"""Muting swear and risky words: finding them, the sound filter, starred captions, the endpoints, the AI ban-risk score."""
import json
import shutil
import subprocess
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import ban_risk
import pauses
import profanity
from backend import db, server
from backend.server import app

client = TestClient(app)


def _project(tmp_path):
    pid = f"test_mutes_{uuid.uuid4().hex[:8]}"
    src = tmp_path / "v.mp4"
    src.write_bytes(b"dummy")
    db.create_project(pid, "Подкаст", str(src), 120.0)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 30.0, "title": "Перший", "score": 70}])
    return pid


WORDS = [
    {"start": 10.5, "end": 10.9, "word": "Привіт,"},
    {"start": 11.0, "end": 11.4, "word": "сука"},
    {"start": 11.5, "end": 12.0, "word": "наркотики."},
    {"start": 12.1, "end": 12.4, "word": "себе"},
    {"start": 40.0, "end": 40.4, "word": "нахуй"},  # outside the clip
]


@pytest.mark.parametrize("word", ["сука", "Сука,", "блять", "блядь", "нахуй", "хуйня", "пізда", "заїбав", "охуєнно", "fuck", "Fucking", "shit", "мудак", "пиздец"])
def test_swear_words_are_found(word):
    assert profanity.classify(word) == "swear"


@pytest.mark.parametrize("word", ["себе", "небо", "сучасний", "хліб", "ребята", "Херсон", "хутір", "худе", "ебола", "ибо", "дорога", "сукня", "бляшка", "hello", "assume"])
def test_normal_words_are_left_alone(word):
    assert profanity.classify(word) is None


@pytest.mark.parametrize("word", ["наркотики", "вбивство", "убили", "суїцид", "kill", "drugs", "терорист"])
def test_risky_words_are_found(word):
    assert profanity.classify(word) == "risky"


def test_mask_word_keeps_punctuation():
    assert profanity.mask_word("сука") == "с**а"
    assert profanity.mask_word("Блять,") == "Б***ь,"
    assert profanity.mask_word("«fuck!»") == "«f**k!»"
    assert profanity.mask_word("я") == "я"


def test_find_flagged_pads_and_filters_by_kind():
    found = profanity.find_flagged(WORDS, 10.0, 30.0)
    assert [(k) for _, _, k in found] == ["swear", "risky"]
    word = next(w for w in WORDS if profanity.classify(w["word"]) == "swear")
    assert word["start"] < found[0][0] and found[0][1] < word["end"]  # only the middle: start and end stay audible
    only_swear = profanity.find_flagged(WORDS, 10.0, 30.0, include_risky=False)
    assert [k for _, _, k in only_swear] == ["swear"]


def test_normalize_mutes_clamps_merges_and_drops_junk():
    raw = [[9.0, 11.0, "swear"], [10.9, 12.0, "own"], [20.0, 20.0, "own"], ["x", 1], [29.9, 35.0, "own"]]
    out = profanity.normalize_mutes(raw, 10.0, 30.0)
    assert out[0] == (10.0, 12.0, "swear")  # clamped to the clip, the two overlapping ones joined, swear wins
    assert len(out) == 2 and out[1][0] == 29.9 and out[1][1] == 30.0


def test_mutes_on_the_cut_timeline():
    spans = profanity.on_output_timeline([(14.0, 15.0, "own")], 10.0, None)
    assert spans == [(4.0, 5.0)]
    cuts_rel = [(1.0, 2.0)]  # one second removed before the mute
    assert profanity.on_output_timeline([(14.0, 15.0, "own")], 10.0, cuts_rel) == [(3.0, 4.0)]
    assert profanity.on_output_timeline([(11.2, 11.8, "own")], 10.0, cuts_rel) == []  # inside a cut: nothing left to mute
    assert profanity.volume_filter([]) == ""
    assert profanity.volume_filter([(4.0, 5.0)]) == "volume=enable='between(t,4.000,5.000)':volume=0"


def test_caption_words_are_starred_where_muted():
    words = [{"start": 1.0, "end": 1.4, "word": "сука"}, {"start": 1.5, "end": 1.9, "word": "добре"}]
    out = profanity.mask_caption_words(words, [(10.9, 11.5, "swear")], start=10.0)
    assert [w["word"] for w in out] == ["с**а", "добре"]


def test_detect_endpoint_saves_mutes_keeps_own_and_switch(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    client.patch(f"/api/projects/{pid}/clips/1", json={"mutes": [[20.0, 21.0, "own"]]})
    data = client.post(f"/api/projects/{pid}/clips/1/mutes/detect", json={}).json()
    assert data["swear"] == 1 and data["risky"] == 1
    kinds = [m[2] for m in data["mutes"]]
    assert kinds == ["swear", "risky", "own"]
    only = client.post(f"/api/projects/{pid}/clips/1/mutes/detect", json={"include_risky": False}).json()
    assert [m[2] for m in only["mutes"]] == ["swear", "own"]
    clip = client.patch(f"/api/projects/{pid}/clips/1", json={"mutes_off": True}).json()["clip"]
    assert clip["mutes_off"] == 1 and len(clip["mutes"]) == 2 and server._clip_mutes(clip) == []
    clip = client.patch(f"/api/projects/{pid}/clips/1", json={"mutes_off": False}).json()["clip"]
    assert len(server._clip_mutes(clip)) == 2
    assert client.patch(f"/api/projects/{pid}/clips/1", json={"mutes": [[1, 2, "own"]]}).json()["clip"]["mutes"] == []  # outside the clip


def test_srt_has_starred_words(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    monkeypatch.setattr("subtitles_generator.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    assert "сука" in client.get(f"/api/projects/{pid}/clips/1/export-srt").text
    client.post(f"/api/projects/{pid}/clips/1/mutes/detect", json={})
    srt = client.get(f"/api/projects/{pid}/clips/1/export-srt").text
    assert "с**а" in srt and "сука" not in srt and "н*******и" in srt


def test_srt_stars_subtitles_only_words(tmp_path, monkeypatch):
    """«Це мат · лише субтитри»: no mute (the sound stays), but SRT, like the vertical captions, shows «с**а»."""
    pid = _project(tmp_path)
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    monkeypatch.setattr("subtitles_generator.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    r = client.patch(f"/api/projects/{pid}/clips/1", json={"vertical_opts": {"edits": {"11.00": {"s": True}}}})
    assert r.status_code == 200 and r.json()["clip"]["mutes"] == []
    srt = client.get(f"/api/projects/{pid}/clips/1/export-srt").text
    assert "с**а" in srt and "сука" not in srt and "наркотики" in srt


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_muted_second_is_silent_in_the_render(tmp_path):
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-t", "6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    out = tmp_path / "muted.mp4"
    flt = profanity.volume_filter([(1.0, 2.0)])  # on the finished clip: from 1 s to 2 s
    pauses.render_with_cuts(str(src), 1.0, 5.0, [], str(out), mute_filter=flt)
    levels = pauses.audio_levels(str(out), 0.0, 4.0)
    R = pauses.LEVEL_RATE
    loud = max(levels[:int(0.8 * R)])
    quiet = max(levels[int(1.2 * R):int(1.8 * R)])
    assert loud > -40 and quiet < -60
    assert max(levels[int(2.3 * R):]) > -40


GOOD = json.dumps({"score": 72, "level": "high", "summary": "Є наркотики.", "advice": "Заглуши слово.",
                   "reasons": [{"topic": "Наркотики", "quote": "наркотики", "why": "TikTok обмежує", "fix": "заглушити"}]}, ensure_ascii=False)


class _Models:
    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return SimpleNamespace(text=a)


def _client(*answers):
    return SimpleNamespace(models=_Models(answers))


def test_ban_risk_parsed_and_prompt_has_what_was_found(monkeypatch):
    monkeypatch.setattr(ban_risk, "CANDIDATE_MODELS", ["m1", "m2"])
    fc = _client(RuntimeError("503 UNAVAILABLE"), GOOD)
    r = ban_risk.assess("текст кліпу", "Заголовок", "Опис", ["#a"], "uk", {"swear": 2, "risky": 1, "words": ["сука"], "muted": True}, client=fc)
    assert r["score"] == 72 and r["level"] == "high" and r["label"] == "Високий" and r["reasons"][0]["topic"] == "Наркотики"
    assert "сука" in fc.models.prompts[1] and "мат: 2" in fc.models.prompts[1]


def test_ban_risk_score_is_clamped_and_level_derived():
    r = ban_risk.parse_result('{"score": 250, "reasons": []}')
    assert r["score"] == 100 and r["level"] == "high"
    with pytest.raises(ValueError):
        ban_risk.parse_result('{"summary": "no score"}')


@pytest.mark.parametrize("err, msg", [
    ("429 RESOURCE_EXHAUSTED quota", ban_risk.QUOTA_MESSAGE),
    ("API_KEY_INVALID", ban_risk.BAD_KEY_MESSAGE),
    ("503 UNAVAILABLE", ban_risk.BUSY_MESSAGE),
])
def test_ban_risk_honest_errors(monkeypatch, err, msg):
    monkeypatch.setattr(ban_risk, "CANDIDATE_MODELS", ["m1", "m2"])
    with pytest.raises(ban_risk.BanRiskError) as e:
        ban_risk.assess("слова", "З", "О", [], "uk", {}, client=_client(RuntimeError(err), RuntimeError(err)))
    assert str(e.value) == msg


def test_ban_risk_endpoint_stores_the_answer(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    monkeypatch.setattr(ban_risk, "CANDIDATE_MODELS", ["m1"])
    monkeypatch.setattr(ban_risk, "get_gemini_client", lambda: _client(GOOD))
    data = client.post(f"/api/projects/{pid}/clips/1/ban-risk").json()
    assert data["risk"]["score"] == 72 and data["risk"]["found"]["swear"] == 1
    assert db.get_candidate_clips(pid)[0]["ban_risk"]["score"] == 72
    monkeypatch.setattr(ban_risk, "get_gemini_client", lambda: _client(RuntimeError("429 quota"), RuntimeError("429 quota")))
    res = client.post(f"/api/projects/{pid}/clips/1/ban-risk")
    assert res.status_code == 503


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
@pytest.mark.parametrize("cuts", [None, [(1.7, 2.3)]])
def test_vertical_render_mutes_the_sound(tmp_path, cuts):
    import vertical_render as vr
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=black:size=640x360:rate=25:d=6",
                    "-f", "lavfi", "-i", "sine=frequency=300:d=6", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True, timeout=60)
    out = tmp_path / "v916.mp4"
    vr.render_vertical(str(src), 0.0, 6.0, str(out), vr.Layout("blur"), None, cuts_rel=cuts,
                       mute_filter=profanity.volume_filter([(3.0, 4.0)]))
    levels = pauses.audio_levels(str(out), 0.0, 5.0)
    R = pauses.LEVEL_RATE
    assert max(levels[int(0.5 * R):int(2.8 * R)]) > -40
    assert max(levels[int(3.2 * R):int(3.8 * R)]) < -60
    assert max(levels[int(4.2 * R):int(5.0 * R)]) > -40


def test_core_span_keeps_the_edges_audible():
    a, b = profanity.core_span(10.0, 11.0)
    assert (a, b) == (10.13, 10.87)
    a, b = profanity.core_span(10.0, 10.1)  # short word: still a minimum of silence, centred
    assert abs((b - a) - profanity.MIN_LEN) < 1e-9 and abs((a + b) / 2 - 10.05) < 1e-9


def test_spanish_words_are_only_for_the_check_tab():
    for w, kind in (("¡Mierda!", "swear"), ("asesinó", "risky"), ("Matarlo,", "risky"), ("violación", "risky"), ("materia", None), ("cuánto", None), ("Cuéntame,", None), ("chingón", None), ("violín", None), ("computadora", None)):
        assert profanity.classify_for_check(w, "es") == kind, w
        assert profanity.classify(w) is None  # «Заглушити мат» and the subtitles are as before
    assert profanity.classify_for_check("matar", "en") is None and profanity.classify_for_check("fuck", "es") == "swear"
