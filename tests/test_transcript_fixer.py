"""transcript_fixer.py: Gemini spelling fixes never move timing or change the word count."""
from transcript_fixer import accept_word, apply_line, fix_words, rebuild_segments


def _w(text, t=0.0):
    return [{"start": t + i * 0.5, "end": t + i * 0.5 + 0.4, "word": x} for i, x in enumerate(text.split())]


def test_accept_word_keeps_close_spellings_only():
    assert accept_word("Marían", "Marian")
    assert accept_word("estupida", "estúpida")
    assert not accept_word("casa", "elefante")


def test_apply_line_requires_same_word_count():
    old = "Yo me llamo Lisbeth".split()
    assert apply_line(old, "Yo me llamo Lizbeth") == "Yo me llamo Lizbeth".split()
    assert apply_line(old, "Me llamo Lizbeth") == old          # a word dropped: the line stays
    assert apply_line(old, "Yo me llamo Gustavo") == old        # a word replaced by a stranger


def test_fix_words_replaces_and_keeps_timing():
    words = _w("Yo me llamo Lisbeth y ella es Marían")
    fixed, n = fix_words(words, "іспанська", lambda p: [{"n": 0, "t": "Yo me llamo Lizbeth y ella es Marian"}])
    assert n == 2
    assert [w["word"] for w in fixed][3] == "Lizbeth" and fixed[7]["word"] == "Marian"
    assert [(w["start"], w["end"]) for w in fixed] == [(w["start"], w["end"]) for w in words]
    assert words[3]["word"] == "Lisbeth"                         # the input is not changed


def test_fix_words_survives_a_failed_chunk():
    words = _w("uno dos tres")

    def boom(_):
        raise RuntimeError("503")

    fixed, n = fix_words(words, "іспанська", boom)
    assert n == 0 and fixed == words


def test_rebuild_segments_rewrites_matching_segments_only():
    old = _w("a b c d")
    new = [dict(w) for w in old]
    new[1]["word"] = "B"
    segs = [{"start": 0.0, "end": 0.9, "text": "a b"}, {"start": 1.0, "end": 1.9, "text": "c d"}]
    out = rebuild_segments(segs, old, new)
    assert out[0]["text"] == "a B" and out[1]["text"] == "c d"
