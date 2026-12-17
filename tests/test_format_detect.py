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
