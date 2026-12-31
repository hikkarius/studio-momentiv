"""Muting swear and risky words: finding them, the sound filter, starred captions, the endpoints, the AI ban-risk score."""
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import ban_risk
import languages
import pauses
import profanity
import swear_lists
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


@pytest.mark.parametrize("word", ["пздц", "пздец", "найобка", "найобку", "найобщик", "наєбка", "наїбки", "найобати", "ібе", "ібать"])
def test_chat_slang_is_swearing(word):
    assert profanity.classify(word, "uk") == "swear"


@pytest.mark.parametrize("word", ["гніда", "набкою", "губка", "скибка", "рибка", "хибе", "небіжчик", "найобережніше", "найобʼємніший", "найобширніший"])
def test_words_like_the_slang_are_ordinary(word):
    assert profanity.classify(word, "uk") is None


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
    only_swear = profanity.find_flagged(WORDS, 10.0, 30.0, topics=[])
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
    assert profanity.volume_filter([(4.0, 5.0)]) == "asetnsamples=n=64:p=0,volume=enable='between(t,4.000,5.000)':volume=0"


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
    r = ban_risk.assess("текст кліпу", "Заголовок", "Опис", ["#a"], "uk", {"swear": 2, "risky": 1, "words": ["сука"], "muted": 3}, client=fc)
    assert r["score"] == 72 and r["level"] == "high" and r["label"] == "Високий" and r["reasons"][0]["topic"] == "Наркотики"
    assert "сука" in fc.models.prompts[1] and "мат: 2" in fc.models.prompts[1] and "заглушив слів: 3" in fc.models.prompts[1]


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


def test_ban_risk_reads_the_clip_as_it_is_now(tmp_path, monkeypatch):
    """Silenced words, cut pieces, edited subtitles and the new title: the AI must get these, not the first version of the clip."""
    pid = _project(tmp_path)
    url = f"/api/projects/{pid}/clips/1"
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], WORDS, "uk"))
    monkeypatch.setattr(ban_risk, "CANDIDATE_MODELS", ["m1"])
    fake = _client(GOOD, GOOD, GOOD)
    monkeypatch.setattr(ban_risk, "get_gemini_client", lambda: fake)
    prompts = fake.models.prompts

    first = client.post(url + "/ban-risk", json={"state": "a"}).json()["risk"]
    assert "«Привіт, сука наркотики. себе»" in prompts[0]
    assert first["found"] == {"swear": 1, "risky": 1, "words": ["сука", "наркотики."], "muted": 0}
    assert "Заголовок на відео: немає" in prompts[0] and "before" not in first and first["state"] == "a"

    assert client.post(url + "/mutes/detect", json={"topics": []}).status_code == 200  # «сука» without sound
    changed = client.patch(url, json={"removed": [[11.45, 12.05]], "vertical_opts": {
        "hook": True, "hook_text": "Новий заголовок", "edits": {"12.10": {"w": "тебе"}}}})
    assert changed.status_code == 200
    second = client.post(url + "/ban-risk", json={"state": "b"}).json()["risk"]
    assert f"«Привіт, {ban_risk.HIDDEN} себе»" in prompts[1] and f"субтитри: «Привіт, {ban_risk.HIDDEN} тебе»" in prompts[1]
    assert "наркотики." not in prompts[1] and "сука" not in prompts[1] and "Заголовок на відео: Новий заголовок" in prompts[1]
    assert second["found"] == {"swear": 0, "risky": 0, "words": [], "muted": 1} and second["before"] == 72 and second["state"] == "b"

    client.patch(url, json={"vertical_opts": {"edits": {}}})
    client.post(url + "/ban-risk", json={"title": "Повний п***ць, друже"})
    assert f"Заголовок на відео: Повний {ban_risk.HIDDEN}, друже" in prompts[2]
    assert "На екрані субтитри" not in prompts[2]  # the same words are hidden in the sound and on the screen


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


# language: (swearing, delicate words, ordinary words that look alike)
BY_LANG = {
    "uk": ("гівно йобаний довбойоб від'їбись дупа виблядок хєр", "зброя пістолет вибухівка терорист героїн зарізав вб'ють повісився", "треба хліб кохує питали минеться героїня педикюр дупло геройський"),
    "ru": ("дерьмо долбоёб ёбаный выебываться выблядок", "взрывчатка террорист оружие зарезал героин повесился", "вебинар Себастьян учёба убыток убывать героиня наркоз повысилась педикюр вбивать требует"),
    "en": ("fuck Bullshit asshole dick whore", "kill suicide cocaine rape gun Nazi", "who're class cocktail grape skill therapist Dickens"),
    "pl": ("kurwa chuj spierdalaj jebany gówno skurwysyn", "zabić morderstwo narkotyki gwałt broń", "sukces sukienka gwałtowny zabawa obejrzeć morda masakra"),
    "de": ("Scheiße Arschloch gefickt Hurensohn Wichser", "töten Mord Selbstmord Drogen Waffe Vergewaltigung", "war Toten kriegen Waffel Drogerie sechs gewehrt"),
    "fr": ("putain merde connard d'enculé pédé", "tuer l'assassin suicide drogue viol armes", "violent violence violet armée content culotte concert nickel"),
    "es": ("¡Mierda! puta pinche culo coño verga cabrón", "asesinó Matarlo, violación mató cocaína narco pistola", "materia cuánto Cuéntame, cono violín computadora vergüenza puñetazo chingón"),
    "it": ("cazzo vaffanculo stronzo coglione merda", "uccidere omicidio droga stupro l'arma", "nazione sessione cogliere scopo cazzotto figata"),
    "pt": ("caralho porra foder buceta cu", "matar assassinato drogas estupro suicídio arma", "sexta mato porque transação drogaria computador nação"),
}


@pytest.mark.parametrize("lang", list(BY_LANG))
def test_every_language_of_the_menu_has_its_words(lang):
    swear, delicate, ordinary = (words.split() for words in BY_LANG[lang])
    assert [w for w in swear if profanity.classify(w, lang) != "swear"] == []
    assert [w for w in delicate if profanity.classify(w, lang) != "risky"] == []
    assert [w for w in ordinary if profanity.classify(w, lang)] == []


def test_the_menu_and_the_lists_know_the_same_languages():
    assert {profanity.short_lang(c) for c in languages.LANGUAGES} | {"ru"} == set(swear_lists.BY_LANGUAGE)  # Russian comes through «Авто»
    assert profanity.knows("uk-ru") and not profanity.knows("nl") and not profanity.knows("")


def test_a_word_is_dangerous_only_in_its_own_language():
    assert profanity.classify("war", "en") == "risky" and profanity.classify("war", "de") is None  # German «was»
    assert profanity.classify("cono", "es") is None and profanity.classify("matar", "en") is None
    assert profanity.classify("fuck", "es") == "swear"  # said as it is everywhere


def test_topics_can_be_chosen():
    words = [{"start": float(i), "end": i + 0.5, "word": w} for i, w in enumerate(["сука", "кокаїн", "пістолет", "війна"])]

    def kinds(topics):
        return [int(a) for a, _, _ in profanity.find_flagged(words, 0.0, 10.0, "uk", topics)]
    assert kinds(None) == [0, 1, 2]  # the war is off until it is asked for
    assert kinds(["war"]) == [0, 3] and kinds([]) == [0]
    assert profanity.find("пістолет", "uk") == ("risky", "weapons")


def test_the_page_has_the_same_topics():
    js = (Path(__file__).parent.parent / "frontend/js/editor.js").read_text(encoding="utf-8")
    block = js[js.index("const TOPICS = ["):js.index("const TOPICS_KEY")]
    rows = re.findall(r'\["(\w+)", "([^"]+)", (true|false)\]', block)
    assert {i: name for i, name, _ in rows} == swear_lists.TOPICS
    assert [i for i, _, on in rows if on == "true"] == swear_lists.DEFAULT_TOPICS


def test_detect_tells_when_the_language_has_no_list(tmp_path, monkeypatch):
    pid = _project(tmp_path)
    url = f"/api/projects/{pid}/clips/1/mutes/detect"
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], [{"start": 11.0, "end": 11.5, "word": "kurwa"}], "pl"))
    data = client.post(url, json={}).json()
    assert data["swear"] == 1 and data["known"] is True
    monkeypatch.setattr("backend.server.load_transcript_cache", lambda p, **kw: ([], [{"start": 11.0, "end": 11.5, "word": "klootzak"}], "nl"))
    data = client.post(url, json={}).json()
    assert data["mutes"] == [] and data["known"] is False


@pytest.mark.parametrize("word", ["бл**ть", "пи***", "х**ня,", "f*ck", "****", "еб***шим"])
def test_words_whisper_censored_itself_are_swearing(word):
    """The text has stars, but the voice says the word: it must be silenced in every language."""
    assert profanity.classify(word, "uk") == profanity.classify(word, "nl") == "swear"


def test_a_note_in_stars_is_not_a_word():
    assert profanity.classify("*музика*", "uk") is None and profanity.classify("*", "uk") is None and profanity.classify("5*3", "uk") is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_silence_starts_and_ends_on_the_word(tmp_path):
    """At 22 kHz an audio frame lasts 46 ms: the silence used to start and end that much too late."""
    src, out = tmp_path / "v.mp4", tmp_path / "muted.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=22050", "-t", "5", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True, timeout=60)
    pauses.render_with_cuts(str(src), 0.0, 4.0, [], str(out), mute_filter=profanity.volume_filter([(2.0, 2.5)]))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    samples = memoryview(raw).cast("h")
    quiet = [i for i in range(0, len(samples) - 80, 80) if 1.5 < i / 16000 < 3.0 and max(abs(x) for x in samples[i:i + 80]) < 400]
    assert abs(quiet[0] / 16000 - 2.0) < 0.015 and abs(quiet[-1] / 16000 + 0.005 - 2.5) < 0.015


def test_title_text_is_starred_out():
    r = client.post("/api/swear-text", json={"text": "Ця сука продала кокаїн!", "lang": "uk"}).json()
    assert r == {"text": "Ця с**а продала к****н!", "words": ["сука", "кокаїн"]}
    assert client.post("/api/swear-text", json={"text": r["text"], "lang": "uk"}).json()["words"] == []  # not found again
    assert client.post("/api/swear-text", json={"text": "Продала кокаїн", "lang": "uk", "topics": []}).json()["words"] == []



@pytest.mark.parametrize("title,lang,want", [
    ("Ця сука бреше", "uk", "Ця с__а бреше"),
    ("Ця с**а бреше", "uk", "Ця с__а бреше"),  # starred out by the author: Windows would drop the stars, «са»
    ("Сука/блядь, що це?", "uk", "С__а/б___ь, що це?"),
    ("Він продав кокаїн", "uk", "Він продав кокаїн"),  # a delicate topic is not swearing
    ("Скільки коштує 5*3", "uk", "Скільки коштує 5*3"),
    ("What the fuck happened", "en", "What the f__k happened"),
    ("Una perra vida", "xx", "Una perra vida"),
])
def test_swearing_in_a_file_name(title, lang, want):
    assert profanity.mask_file_name(title, lang) == want
