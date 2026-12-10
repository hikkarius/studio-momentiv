"""Three hook titles from the AI for the 9:16 title plate, and learning from the author's picks."""
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import title_ideas
from backend import db, server
from backend.server import app

client = TestClient(app)

GOOD = json.dumps([
    {"kind": "шок", "text": "90% людей не знають цього про гроші"},
    {"kind": "питання", "text": "Чи можна стати мільйонером чесно?"},
    {"kind": "інтрига", "text": "«Він сказав те, що всі бояться визнати»"},
], ensure_ascii=False)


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


def _project():
    pid = f"test_titles_{uuid.uuid4().hex[:8]}"
    db.create_project(pid, "Подкаст", "/tmp/none.mp4", 600)
    db.save_candidate_clips(pid, [{"start": 10.0, "end": 40.0, "title": "ЧЕСНИЙ БІЗНЕС", "score": 90}])
    return pid


def test_parse_variants_cleans_and_orders():
    raw = json.dumps({"titles": [
        {"kind": "інтрига", "text": "  Він   сказав  "},
        {"kind": "Шок", "text": "90% людей"},
        {"kind": "шок", "text": "дубль іншого виду"},
        {"kind": "мем", "text": "невідомий вид"},
    ]}, ensure_ascii=False)
    assert title_ideas.parse_variants(raw) == [
        {"kind": "шок", "text": "90% людей"},
        {"kind": "інтрига", "text": "Він сказав"},
    ]


def test_prompt_shows_the_authors_picks():
    taste = {"recent": [{"kind": "питання", "text": "А ти б зміг?"}], "counts": {"питання": 5, "шок": 1}, "total": 6}
    p = title_ideas.build_prompt("текст кліпу", "НАЗВА", "uk", taste)
    assert "А ти б зміг?" in p and "«питання»" in p
    assert "раніше обрав" not in title_ideas.build_prompt("текст", "НАЗВА", "uk", None)


def test_suggest_titles_tries_next_model(monkeypatch):
    monkeypatch.setattr(title_ideas, "CANDIDATE_MODELS", ["m1", "m2"])
    fc = fake_client(RuntimeError("503 UNAVAILABLE"), GOOD)
    out = title_ideas.suggest_titles("слова кліпу", "НАЗВА", client=fc)
    assert [v["kind"] for v in out] == ["шок", "питання", "інтрига"]
    assert out[2]["text"] == "Він сказав те, що всі бояться визнати"


@pytest.mark.parametrize("err, msg", [
    ("429 RESOURCE_EXHAUSTED quota", title_ideas.QUOTA_MESSAGE),
    ("API_KEY_INVALID", title_ideas.BAD_KEY_MESSAGE),
    ("503 UNAVAILABLE", title_ideas.BUSY_MESSAGE),
])
def test_suggest_titles_honest_errors(monkeypatch, err, msg):
    monkeypatch.setattr(title_ideas, "CANDIDATE_MODELS", ["m1", "m2"])
    with pytest.raises(title_ideas.TitleIdeasError) as e:
        title_ideas.suggest_titles("слова", "НАЗВА", client=fake_client(RuntimeError(err), RuntimeError(err)))
    assert str(e.value) == msg


def test_empty_clip_text_is_not_sent():
    with pytest.raises(title_ideas.TitleIdeasError):
        title_ideas.suggest_titles("  ", "НАЗВА", client=fake_client())


def test_title_ideas_endpoint_stores_variants(monkeypatch):
    pid = _project()
    seen = {}
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: (
        [], [{"start": 5.0, "end": 5.5, "word": "до"}, {"start": 12.0, "end": 12.4, "word": "Чесно"}, {"start": 13.0, "end": 13.3, "word": "кажучи"}], "uk"))

    def fake_suggest(text, title, lang, taste=None, client=None, why=""):
        seen.update(text=text, title=title, lang=lang)
        return [{"kind": "шок", "text": "90% людей"}]
    monkeypatch.setattr(server.title_ideas, "suggest_titles", fake_suggest)
    r = client.post(f"/api/projects/{pid}/clips/1/title-ideas")
    assert r.status_code == 200
    assert seen == {"text": "Чесно кажучи", "title": "ЧЕСНИЙ БІЗНЕС", "lang": "uk"}
    assert db.get_candidate_clips(pid)[0]["title_variants"] == [{"kind": "шок", "text": "90% людей"}]


def test_title_ideas_endpoint_error_is_plain_text(monkeypatch):
    pid = _project()
    monkeypatch.setattr(server, "load_transcript_cache", lambda *a, **k: ([], [{"start": 12.0, "end": 12.4, "word": "слово"}], "uk"))

    def boom(*a, **k):
        raise title_ideas.TitleIdeasError(title_ideas.QUOTA_MESSAGE)
    monkeypatch.setattr(server.title_ideas, "suggest_titles", boom)
    r = client.post(f"/api/projects/{pid}/clips/1/title-ideas")
    assert r.status_code == 503 and r.json()["detail"] == title_ideas.QUOTA_MESSAGE


def test_title_choice_one_per_clip_and_counts():
    pid = _project()
    assert client.post(f"/api/projects/{pid}/clips/1/title-choice", json={"kind": "шок", "text": "90% людей"}).json()["taste"] == 1
    r = client.post(f"/api/projects/{pid}/clips/1/title-choice", json={"kind": "питання", "text": "А ти?"})
    assert r.json()["taste"] == 1  # a new pick for the same clip replaces the old one
    t = db.title_choices()
    assert t["recent"] == [{"kind": "питання", "text": "А ти?"}] and t["counts"] == {"питання": 1}
    db.add_title_choice(pid, 1, "щось дивне", "Свій текст")
    assert db.title_choices()["recent"][0]["kind"] == "свій"
    assert client.post(f"/api/projects/{pid}/clips/9/title-choice", json={"kind": "шок", "text": "x"}).status_code == 404


def test_prompt_asks_for_bait_not_topics():
    p = title_ideas.build_prompt("він сказав що", "ЄВРЕЇ ТА КЕРІВНИЦТВО", "uk", why="Гостра тема")
    assert "Відкрита петля" in p and "Заборонено" in p and "Чому цей момент обрали: Гостра тема" in p
    assert "\"шок\": смілива" in p


def test_spanish_prompt_asks_for_personal_hooks_not_caps_labels():
    p = title_ideas.build_prompt("texto del clip", "¿QUIÉN ES JAN?", "es")
    assert "Мексика" in p and "tú" in p and "БЕЗ КАПСЛОКА" in p and "Lo cachó siendo infiel" in p
    assert f"До {title_ideas.MAX_LEN_ES} знаків" in p
    assert 'поле "uk"' in p  # the Ukrainian translation for the author stays
    for kind in ("шок", "питання", "інтрига"):
        assert f'"{kind}"' in p


def test_other_languages_keep_the_old_style():
    for code in ("uk", "ru"):
        p = title_ideas.build_prompt("текст", "НАЗВА", code)
        assert "Мексика" not in p and f"До {title_ideas.MAX_LEN} знаків" in p and "Без лапок, без емодзі" in p


def test_spanish_titles_may_be_longer_than_the_default_limit():
    long_es = "¿" + "a quién le dices te amo más seguido " * 4
    raw = json.dumps([{"kind": "питання", "text": long_es, "uk": "x"}], ensure_ascii=False)
    assert len(title_ideas.parse_variants(raw, "es")[0]["text"]) == title_ideas.MAX_LEN_ES
    assert len(title_ideas.parse_variants(raw, "uk")[0]["text"]) == title_ideas.MAX_LEN


def test_suggest_titles_passes_spanish_limit(monkeypatch):
    monkeypatch.setattr(title_ideas, "CANDIDATE_MODELS", ["m1"])
    text = "¿" + "x" * 99 + "?"
    answer = json.dumps([{"kind": "шок", "text": text}, {"kind": "питання", "text": "¿Y tú?"}], ensure_ascii=False)
    out = title_ideas.suggest_titles("texto", "", "es", client=fake_client(answer))
    assert out[0]["text"] == text  # 101 chars survive for Spanish
