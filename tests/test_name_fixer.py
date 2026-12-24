"""tests/test_name_fixer.py — «Виправити імʼя в усьому відео»: similar words, corrections in the transcript cache, API."""
import json

import pytest
from fastapi.testclient import TestClient

import name_fixer
import transcription
from backend import db, server


def words(text):
    return [{"start": i * 0.5, "end": i * 0.5 + 0.4, "word": " " + w} for i, w in enumerate(text.split())]


def found(text, was, now):
    return {f["was"]: f for f in name_fixer.find_lookalikes(words(text), was, now)}


def test_similar_spellings_are_offered_in_their_case():
    f = found("Андрій Підняков. і Пєдняков, Бідняков Бідняков дав Біднякову те що Бєдняков", "Підняков", "Бєдняков")
    assert {w: x["now"] for w, x in f.items()} == {
        "Підняков": "Бєдняков", "Пєдняков": "Бєдняков", "Бідняков": "Бєдняков", "Біднякову": "Бєднякову"}
    assert f["Бідняков"]["count"] == 2 and all(x["sure"] for x in f.values())


def test_name_typed_in_the_case_of_the_clicked_word():
    f = found("дав Біднякову а Підняков каже", "Біднякову", "Бєднякову")
    assert f["Біднякову"]["now"] == "Бєднякову" and f["Підняков"]["now"] == "Бєдняков"
    assert found("Крещену Кришціану", "Крещену", "Кріштіану")["Кришціану"]["now"] == "Кріштіану"  # never changes
    assert name_fixer.base_form("Ана", "Анна") == "Анна"


def test_short_names_and_ordinary_words_are_not_ticked():
    f = found("Толя і Толя а Уля каже", "Уля", "Оля")
    assert not f.get("Толя", {"sure": False})["sure"]
    assert "Тоді" not in found("Тоді Тося тоді", "Тося", "Тоня")
    assert "Роман" not in found("Роман Рима", "Рима", "Рома")  # another form of the name, not a mistake


def test_clicked_word_always_comes_first_and_the_list_is_short():
    many = " ".join(f"Підняко{c}" for c in "абвгдежзиклмнопрст")
    f = name_fixer.find_lookalikes(words("Крещена " + many), "Крещена", "Підняков")
    assert f[0]["was"] == "Крещена" and len(f) == name_fixer.MAX_OFFERED + 1


def test_merge_follows_corrections_made_before():
    assert name_fixer.merge({"Підняков": "Бедняков"}, {"Бедняков": "Бєдняков"}) == {
        "Підняков": "Бєдняков", "Бедняков": "Бєдняков"}
    assert name_fixer.merge({"Ема": "Емма"}, {"Емма": "Ема"}) == {"Емма": "Ема"}


def test_apply_keeps_punctuation_timing_and_other_words():
    seg = [{"start": 0, "end": 2, "text": " Це «Підняков», а Піднякова ні."}]
    s, w = name_fixer.apply(seg, words("«Підняков», Піднякова"), {"Підняков": "Бєдняков"})
    assert s == [{"start": 0, "end": 2, "text": " Це «Бєдняков», а Піднякова ні."}]
    assert [x["word"] for x in w] == [" «Бєдняков»,", " Піднякова"] and w[0]["end"] == 0.4


@pytest.fixture
def video(tmp_path):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"video")
    transcription.save_transcript_cache(
        str(f), [{"start": 0, "end": 2, "text": "Це Підняков."}], words("Це Підняков."), "uk")
    return str(f)


def raw(video):
    return json.loads(transcription._cache_path(video).read_text(encoding="utf-8"))


def test_cache_gives_corrected_text_and_keeps_what_whisper_heard(video):
    transcription.save_name_fixes(video, lambda _: {"Підняков": "Бєдняков"})
    for got in (transcription.load_transcript_cache(video), transcription.load_transcript_cache_for(video, "uk")):
        assert got[0][0]["text"] == "Це Бєдняков." and got[1][1]["word"] == " Бєдняков."
    assert raw(video)["words"][1]["word"] == " Підняков."
    transcription.save_name_fixes(video, lambda _: {})
    assert transcription.load_transcript_cache(video)[0][0]["text"] == "Це Підняков."


def test_corrections_survive_a_new_transcription(video, monkeypatch):
    transcription.save_name_fixes(video, lambda _: {"Підняков": "Бєдняков"})
    heard = ([{"start": 0, "end": 1, "text": "Підняков"}], words("Підняков"), "en")
    monkeypatch.setattr(transcription, "transcribe_media", lambda *a: heard)
    segments, w, _, cached = transcription.transcribe_video(video, language="en")
    assert not cached and segments[0]["text"] == "Бєдняков" and w[0]["word"] == " Бєдняков"
    assert raw(video)["names"] == {"Підняков": "Бєдняков"} and raw(video)["segments"][0]["text"] == "Підняков"


def test_api_find_fix_and_undo(video, monkeypatch):
    monkeypatch.setattr(server, "load_transcript_cache", transcription.load_transcript_cache)  # e2e tests replace it for the session
    db.init_db()
    db.create_project("p1", "v", video, 10.0)
    api = TestClient(server.app)
    r = api.post("/api/projects/p1/names/lookalikes", json={"was": "Підняков.", "now": " Бєдняков "})
    assert r.json()["found"] == [{"was": "Підняков", "now": "Бєдняков", "count": 1, "sure": True}]
    assert api.post("/api/projects/p1/names/lookalikes", json={"was": "Підняков", "now": "Андрій Бєдняков"}).status_code == 400
    r = api.post("/api/projects/p1/names", json={"names": {"Підняков": "Бєдняков"}}).json()
    assert r == {"before": {}, "after": {"Підняков": "Бєдняков"}}
    assert transcription.load_transcript_cache(video)[1][1]["word"] == " Бєдняков."
    assert api.put("/api/projects/p1/names", json={"names": r["before"]}).status_code == 200
    assert transcription.load_transcript_cache(video)[1][1]["word"] == " Підняков."
    assert api.post("/api/projects/nope/names", json={"names": {}}).status_code == 404
