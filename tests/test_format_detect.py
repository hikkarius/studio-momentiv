from constants import FilterMode
from format_detect import format_features, suggest_mode


def _segs(n, seg_len, q_every, text="Hola"):
    out = []
    for i in range(n):
        t = text + ("?" if q_every and i % q_every == 0 else ".")
        out.append({"start": i * (seg_len + 0.5), "end": i * (seg_len + 0.5) + seg_len, "text": t})
    return out


def test_too_short_gives_nothing():
    assert format_features(_segs(5, 1.0, 1), 60) == {}
    assert suggest_mode(_segs(5, 1.0, 1), 60) is None


def test_interview_has_no_hint():
    segs = _segs(400, 4.0, 10, "palabra " * 6)
    assert suggest_mode(segs, 1800) is None


def test_show_with_many_questions_is_round_show():
    segs = _segs(900, 1.5, 1, "pregunta amigo")
    mode, reason = suggest_mode(segs, 1800)
    assert mode == FilterMode.SHOW_ROUND and reason


def test_fast_talk_show_is_exposure():
    segs = _segs(900, 1.5, 1, "una dos tres cuatro cinco seis siete ocho nueve diez once doce")
    assert suggest_mode(segs, 1800)[0] == FilterMode.EXPOSE


def test_laughter_markers_mean_comedy():
    segs = _segs(100, 3.0, 0, "jaja")
    assert suggest_mode(segs, 1800)[0] == FilterMode.COMEDY


def test_is_auto_and_normalize():
    from format_detect import is_auto, normalize_filter
    assert is_auto("Auto") and is_auto("авто") and not is_auto("Comedy")
    assert normalize_filter("Auto") == "Auto"
    assert normalize_filter("Comedy") == FilterMode.COMEDY.value
    assert normalize_filter("nonsense") == FilterMode.VIRAL_HOOKS.value


class _Resp:
    def __init__(self, text):
        self.text = text


def test_gemini_answer_is_used(monkeypatch):
    import ai_selector
    from format_detect import classify_with_gemini, pick_mode
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1"])
    monkeypatch.setattr(ai_selector, "_generate",
                        lambda c, m, p, s, t: _Resp('{"format": "standup", "reason": "жарти для залу"}'))
    segs = _segs(200, 3.0, 0, "joke")
    assert classify_with_gemini(segs, 1800, client=object()) == (FilterMode.COMEDY, "жарти для залу", "")
    assert pick_mode(segs, 1800, client=object())[0] == FilterMode.COMEDY


def test_gemini_other_means_viral_even_when_statistics_say_show(monkeypatch):
    import ai_selector
    from format_detect import pick_mode
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1"])
    monkeypatch.setattr(ai_selector, "_generate", lambda c, m, p, s, t: _Resp('{"format": "other", "reason": "інтерв\'ю"}'))
    segs = _segs(900, 1.5, 1, "pregunta amigo")
    assert pick_mode(segs, 1800, client=object()) == (FilterMode.VIRAL_HOOKS, "інтерв'ю", "")


def test_gemini_failure_falls_back_to_statistics(monkeypatch):
    import ai_selector
    from format_detect import pick_mode

    def boom(*a):
        raise RuntimeError("503")
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1", "m2"])
    monkeypatch.setattr(ai_selector, "_generate", boom)
    segs = _segs(900, 1.5, 1, "pregunta amigo")
    assert pick_mode(segs, 1800, client=object())[0] == FilterMode.SHOW_ROUND


def test_gemini_garbage_falls_back(monkeypatch):
    import ai_selector
    from format_detect import classify_with_gemini
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1"])
    monkeypatch.setattr(ai_selector, "_generate", lambda c, m, p, s, t: _Resp("not json"))
    assert classify_with_gemini(_segs(200, 3.0, 0), 1800, client=object()) is None


def test_a_mixed_video_names_its_second_kind(monkeypatch):
    import ai_selector
    from format_detect import pick_mode
    monkeypatch.setattr(ai_selector, "available_models", lambda: ["m1"])
    answer = {"text": '{"format": "other", "also": "humor", "reason": "подкаст із жартами."}'}
    monkeypatch.setattr(ai_selector, "_generate", lambda c, m, p, s, t: _Resp(answer["text"]))
    segs = _segs(200, 3.0, 0, "joke")
    pick = pick_mode(segs, 1800, client=object())
    assert pick.mode == FilterMode.VIRAL_HOOKS and pick.reason == "подкаст із жартами" and "гумор" in pick.also
    # humour in a stand-up is not a second kind; «none» and an unknown word mean nothing else
    for text in ('{"format": "standup", "also": "humor", "reason": "x"}', '{"format": "other", "also": "none", "reason": "x"}',
                 '{"format": "other", "also": "???", "reason": "x"}'):
        answer["text"] = text
        assert pick_mode(segs, 1800, client=object()).also == ""
