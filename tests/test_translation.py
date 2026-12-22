"""Ukrainian helper translation of clip titles and spoken lines for foreign-language videos."""
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import title_ideas
import translation
from backend import db, server
from backend.server import app

client = TestClient(app)


class FakeModels:
    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return SimpleNamespace(text=a)


def fake_client(*answers):
    return SimpleNamespace(models=FakeModels(answers))


def test_translate_texts_one_call_same_order():
    c = fake_client(json.dumps(["Привіт", "Світ"], ensure_ascii=False))
    assert translation.translate_texts(["Hello", "World"], "en", "x", client=c) == ["Привіт", "Світ"]
    assert len(c.models.prompts) == 1 and "англійська" in c.models.prompts[0]


def test_wrong_count_falls_through_to_error(monkeypatch):
    monkeypatch.setattr(translation, "CANDIDATE_MODELS", ["m1"])
    c = fake_client(json.dumps(["лише один"]))
    with pytest.raises(translation.TranslationError):
        translation.translate_texts(["a", "b"], "en", "x", client=c)


def test_quota_message(monkeypatch):
    monkeypatch.setattr(translation, "CANDIDATE_MODELS", ["m1"])
    c = fake_client(RuntimeError("429 RESOURCE_EXHAUSTED quota"))
    with pytest.raises(translation.TranslationError) as e:
        translation.translate_texts(["a"], "en", "x", client=c)
    assert "Ліміт" in str(e.value)


def test_clip_lines_overlap_only():
    segs = [{"start": 0, "end": 5, "text": "before"}, {"start": 8, "end": 12, "text": " inside  one "},
            {"start": 40, "end": 45, "text": "after"}]
    lines = translation.clip_lines(segs, 10, 30)
    assert [ln["text"] for ln in lines] == ["inside one"]


def test_title_ideas_get_uk_only_for_foreign_language():
    raw = json.dumps([{"kind": "шок", "text": "Wow", "uk": "Ого"}, {"kind": "питання", "text": "Why?", "uk": "Чому?"}])
    v = title_ideas.parse_variants(raw)
    assert v[0] == {"kind": "шок", "text": "Wow", "uk": "Ого"}
    assert "\"uk\"" in title_ideas.build_prompt("text", "t", "en")
    assert "\"uk\"" not in title_ideas.build_prompt("text", "t", "uk")


def _project(monkeypatch, lang="en"):
    pid = f"test_tr_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Podcast", "/tmp/none.mp4", 600)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 40.0, "title": "HONEST BUSINESS", "score": 90}])
    segs = [{"start": 11, "end": 15, "text": "Hello there"}]
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: (segs, [], lang))
    return pid


def test_translate_endpoints_save_and_reuse(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_path)
    pid = _project(monkeypatch)
    calls = []
    monkeypatch.setattr(translation, "translate_texts", lambda items, lang, what, client=None: (calls.append(items) or [f"uk:{t}" for t in items]))
    r = client.post(f"/api/projects/{pid}/translate", json={})
    assert r.status_code == 200 and r.json()["titles"] == {"1": "uk:HONEST BUSINESS"}
    r = client.post(f"/api/projects/{pid}/translate", json={"clip_index": 1})
    assert r.json()["clips"]["1"][0]["uk"] == "uk:Hello there"
    n = len(calls)
    client.post(f"/api/projects/{pid}/translate", json={})
    client.post(f"/api/projects/{pid}/translate", json={"clip_index": 1})
    assert len(calls) == n  # already translated: no new Gemini calls
    g = client.get(f"/api/projects/{pid}/translation").json()
    assert g["foreign"] is True and g["titles"]["1"] == "uk:HONEST BUSINESS"


def test_ukrainian_video_is_not_translated(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_path)
    pid = _project(monkeypatch, lang="uk")
    assert client.post(f"/api/projects/{pid}/translate", json={}).status_code == 400
    assert client.get(f"/api/projects/{pid}/translation").json()["foreign"] is False


def test_gemini_failure_gives_503(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_path)
    pid = _project(monkeypatch)
    def boom(*a, **k):
        raise translation.TranslationError("Ліміт")
    monkeypatch.setattr(translation, "translate_texts", boom)
    r = client.post(f"/api/projects/{pid}/translate", json={})
    assert r.status_code == 503 and "Ліміт" in r.json()["detail"]


def test_a_new_clip_with_an_old_number_does_not_get_the_old_translation(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_path)
    pid = _project(monkeypatch)
    monkeypatch.setattr(translation, "translate_texts", lambda items, lang, what, client=None: [f"uk:{t}" for t in items])
    client.post(f"/api/projects/{pid}/translate", json={})
    client.post(f"/api/projects/{pid}/translate", json={"clip_index": 1})
    db.save_candidate_clips(pid, [{"start": 100.0, "end": 130.0, "title": "OTHER", "score": 90}])  # searched again
    g = client.get(f"/api/projects/{pid}/translation").json()
    assert g["titles"] == {} and g["clips"] == {}
    assert client.post(f"/api/projects/{pid}/translate", json={}).json()["titles"] == {"1": "uk:OTHER"}
