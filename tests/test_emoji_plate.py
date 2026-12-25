"""Colour emoji on the 9:16 title: clusters, layout in the ASS, the picture layer, the ffmpeg graph."""
import json

import emoji_plate as ep
import title_ideas
import vertical_render as vr


def test_cluster_key_drops_variation_selector_and_keeps_zwj():
    assert ep.cluster_key("🫢") == "1fae2"
    assert ep.cluster_key("❤️") == "2764"
    assert ep.cluster_key("🧑‍🤝‍🧑") == "1f9d1-200d-1f91d-200d-1f9d1"


def test_extract_marks_known_emoji_and_drops_unknown_ones():
    text, keys = ep.extract("Celebró antes de tiempo...pobre🫢😳 \U0001F9B4 fin")
    assert keys == ["1fae2", "1f633"]  # the bone (not in the set) is gone
    assert text == f"Celebró antes de tiempo...pobre {ep.mark_of(0)} {ep.mark_of(1)} fin"
    assert ep.extract("¿Qué? No — «sí»… 100% №5")[1] == []  # punctuation, digits and Cyrillic are not emoji


def test_extract_keeps_hard_line_breaks():
    text, keys = ep.extract("Uno 😳\n  dos")
    assert text == f"Uno {ep.mark_of(0)}\ndos" and keys == ["1f633"]


def test_glue_marks_joins_emoji_to_the_word_before():
    a, b = ep.mark_of(0), ep.mark_of(1)
    assert ep.glue_marks(["POBRE", a, b]) == [f"POBRE {a} {b}"]
    assert ep.glue_marks([a, "X"]) == [a, "X"]  # nothing before it: stays alone


def test_clean_removes_emoji_outside_the_set_only():
    assert ep.clean("hola 😳 \U0001F9B4") == "hola 😳"


def _hook_ass(text, **kw):
    return vr.build_ass([], 5.0, "none", hook=text, hook_sec=None, **kw)


def test_title_with_emoji_leaves_a_gap_and_a_picture_spec():
    ass = _hook_ass("Celebró antes de tiempo... pobre 🫢😳")
    spec = ep.decode(ass)
    assert [i["k"] for i in spec["items"]] == ["1fae2", "1f633"] and spec["t1"] == 5.0 and spec["fade"] == 0
    assert not any(ep.is_mark(c) for c in ass)  # no private mark leaks into the file
    assert ass.count("\\alpha&HFF&") == 2  # an invisible gap per emoji
    for it in spec["items"]:
        assert 0 <= it["x"] and it["x"] + it["s"] <= vr.OUT_W and 0 <= it["y"] and it["y"] + it["s"] <= vr.OUT_H
    a, b = spec["items"]
    assert b["x"] > a["x"] + a["s"] - 1 and abs(a["y"] - b["y"]) < 0.2 and a["s"] == b["s"]


def test_emoji_stay_with_their_word_and_a_title_without_emoji_has_no_layer():
    spec = ep.decode(_hook_ass("Un año con él... y nunca dijo que tenía esposa e hijo. 🫠", hook_style="white"))
    s = spec["items"][0]
    last_line_y = s["y"]
    assert last_line_y > 190  # the emoji is on a text line, below the top of the block
    plain = _hook_ass("Lo cachó siendo infiel... ¿con una señora?")
    assert ep.decode(plain) == {} and "EMOJI" not in plain and "alpha&HFF" not in plain


def test_fading_title_fades_its_emoji_too():
    ass = vr.build_ass([], 5.0, "none", hook="Hola 😳", hook_sec=3.0)
    spec = ep.decode(ass)
    assert spec["t1"] == 3.0 and spec["fade"] == 0.25 and "\\fad(0,250)" in ass


def test_compose_draws_pictures_into_a_transparent_layer(tmp_path):
    from PIL import Image
    out = tmp_path / "e.png"
    assert ep.compose([{"k": "1f633", "x": 100, "y": 200, "s": 60}, {"k": "nope", "x": 0, "y": 0, "s": 50}], out)
    im = Image.open(out)
    assert im.size == (1080, 1920) and im.getpixel((5, 5))[3] == 0 and im.getpixel((130, 230))[3] > 0
    assert not ep.compose([{"k": "nope", "x": 0, "y": 0, "s": 50}], tmp_path / "none.png")


def test_encode_decode_roundtrip_survives_commas():
    items = [{"k": "1f633", "x": 1.5, "y": 2.5, "s": 30.0}]
    assert ep.decode("head\n" + ep.encode(items, 0, 3, 0.25) + "\n") == {"t0": 0.0, "t1": 3.0, "fade": 0.25, "items": items}


def test_video_filter_overlays_the_emoji_layer_before_the_plate_picture():
    lay = vr.Layout("track", keyframes=[(0.0, 0.5)])
    g = vr.video_filter(lay, 1920, 1080, "subs.ass", "f", emoji={"t0": 0, "t1": 3, "fade": 0.25},
                        plate_pic={"path": "x.png", "x": 50, "y": 50, "size": 50, "all": True})
    assert f"[1:v]format=rgba,{vr.STILL_FORMAT},loop=loop=-1:size=1,fade=t=out:st=2.750:d=0.250:alpha=1[emo]" in g
    assert "[ev][emo]overlay=0:0:format=yuv420:enable='between(t,0.000,3.000)'[pv]" in g
    assert "[2:v]" in g  # the plate picture moved to input 2
    plain = vr.video_filter(lay, 1920, 1080, "subs.ass", "f")
    assert "emo" not in plain and "[v]" in plain


def test_spanish_titles_keep_only_drawable_emoji():
    raw = json.dumps([{"kind": "шок", "text": "Lo cachó... 👀 \U0001F9B4", "uk": "x"}], ensure_ascii=False)
    assert title_ideas.parse_variants(raw, "es")[0]["text"] == "Lo cachó... 👀"
    assert "👀" in title_ideas.build_prompt("texto", "", "es") and "ТІЛЬКИ з цього набору" in title_ideas.build_prompt("texto", "", "es")


def test_text_plate_draws_its_emoji_for_its_own_seconds():
    plate = {"text": "Пісня 😳", "bg": "DD3333", "fg": "FFFFFF", "scale": 1.2, "round": 0.7, "x": 50, "y": 40, "start": 1.0, "end": 3.0}
    ass = vr.build_ass([], 5.0, "none", hook="Hola 🫢", hook_sec=None, plate=plate)
    spec = ep.decode(ass, "Plate")
    assert [i["k"] for i in spec["items"]] == ["1f633"] and (spec["t0"], spec["t1"]) == (1.0, 3.0)
    assert [i["k"] for i in ep.decode(ass)["items"]] == ["1fae2"]  # the title keeps its own
    assert not any(ep.is_mark(c) for c in ass)
