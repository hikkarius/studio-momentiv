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


def test_fix_words_sends_chunks_at_the_same_time_and_keeps_order():
    import threading
    import time as _t
    words = _w(" ".join(f"w{i}" for i in range(40)))
    running, peak, lock = [0], [0], threading.Lock()

    def gen(prompt):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        _t.sleep(0.05)
        first = prompt.split("0|", 1)[1].split()[0]  # first word of the chunk
        with lock:
            running[0] -= 1
        return [{"n": 0, "t": " ".join(x.upper() if x == first else x
                                         for x in prompt.split("0|", 1)[1].split("\n")[0].split())}]

    fixed, n = fix_words(words, "іспанська", gen, chunk_words=10, workers=3)
    assert peak[0] == 3                      # three chunks were in flight together
    assert n == 4                            # first word of each of the 4 chunks
    assert [w["word"] for w in fixed][::10] == ["W0", "W10", "W20", "W30"]
    assert [w["word"] for w in fixed][1] == "w1"
    assert [(w["start"], w["end"]) for w in fixed] == [(w["start"], w["end"]) for w in words]


def test_a_45_min_show_needs_about_half_the_requests():
    from transcript_fixer import CHUNK_WORDS
    words_45_min = 7600                      # the audited Spanish show
    assert -(-words_45_min // CHUNK_WORDS) <= 9
