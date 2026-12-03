"""«Унікалізація»: effect settings, the ffmpeg graph and the plate."""
import subprocess

import vertical_render as vr


def test_defaults_mirror_on_rest_off():
    fx = vr.normalize_opts({})["fx"]
    assert fx["mirror"] is True
    assert fx["hdr"]["on"] is False and fx["hdr"]["sharp"] == 30
    assert fx["vig"]["on"] is False and fx["plate"] is None


def test_normalize_clamps_and_rejects_bad_values():
    fx = vr.normalize_fx({"hdr": {"on": True, "sharp": 999, "glow": 5}, "plate": {"on": True, "color": "zzz", "img": "../../etc/passwd", "from": 5, "to": 1}})
    assert fx["hdr"]["sharp"] == 100 and "glow" not in fx["hdr"]
    assert vr.normalize_fx({"hdr": {"sharp": "x"}})["hdr"]["sharp"] == 30
    p = fx["plate"]
    assert p["color"] == vr.PLATE_COLORS[0] and p["img"] is None and p["to"] > p["from"]
    assert vr.normalize_fx({"plate": {"img": "a1b2.png"}})["plate"]["img"] == "a1b2.png"


def test_graph_runs_in_ffmpeg():
    fx = vr.normalize_fx({"mirror": True, "hdr": {"on": True, "sharp": 100}, "vig": {"on": True}})
    g = vr.fx_graph(fx, "in", "out")
    assert g.startswith("[in]hflip") and g.endswith("[out]")
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=10", "-t", "0.3",
                        "-filter_complex", "[0:v]null[in];" + g, "-map", "[out]", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_nothing_on_means_no_graph():
    assert vr.fx_graph({"mirror": False, "hdr": {"on": False}, "vig": {"on": False}}) == ""


def test_video_filter_chain_order():
    layout = vr.Layout(kind="blur")
    fx = vr.normalize_fx({})
    fc = vr.video_filter(layout, 1920, 1080, "subs.ass", "f", fx=fx)
    assert fc.index("hflip") < fc.index("ass=") and fc.endswith("[v]")
    pic = {"size": 50, "x": 50, "y": 70, "key": True, "keysens": 40, "all": False, "start": 1.0, "end": 2.0}
    fc2 = vr.video_filter(layout, 1920, 1080, None, "f", fx=fx, plate_pic=pic)
    assert "chromakey" in fc2 and "between(t,1.000,2.000)" in fc2 and fc2.endswith("[v]")


def test_plate_in_ass_and_window():
    ass = vr.build_ass([], 5.0, "none", plate={"text": "Одна пісня", "bg": "6A1FD0", "fg": "FFFFFF", "scale": 1.0,
                                              "round": 0.7, "x": 50, "y": 72, "start": 1.0, "end": 3.0})
    assert "ОДНА ПІСНЯ" in ass and "0:00:01.00" in ass and "0:00:03.00" in ass


def test_template_keeps_effects_but_not_the_plate():
    clip = {"fx": {"mirror": False, "plate": {"on": True, "text": "мій"}}}
    tpl = vr.template_of(clip)
    assert tpl["fx"]["mirror"] is False and tpl["fx"]["plate"] is None
    merged = vr.apply_template(clip, {"style": "hl", "fx": {"mirror": True, "vig": {"on": True}}})
    assert merged["fx"]["mirror"] is True and merged["fx"]["vig"]["on"] is True and merged["fx"]["plate"]["text"] == "мій"
    old = vr.apply_template(clip, {"style": "hl"})  # a template saved before «Унікалізація»
    assert old["fx"]["mirror"] is False


def test_clean_video_cache_ignores_the_plate():
    base = vr.normalize_opts({"fx": {"plate": {"on": True, "text": "а"}}})
    other = vr.normalize_opts({"fx": {"plate": {"on": True, "text": "б"}}})
    assert vr.cache_key(0, 5, base, False) == vr.cache_key(0, 5, other, False)
    assert vr.cache_key(0, 5, base, True) != vr.cache_key(0, 5, other, True)


def test_colour_looks_and_grain_run_in_ffmpeg():
    d = vr.normalize_opts({})["fx"]
    assert d["color"] == {"on": False, "preset": "warm", "powers": {k: 60.0 for k in vr.COLOR_PRESETS}} and d["grain"] == {"on": False, "power": 25.0}
    assert vr.normalize_fx({"color": {"preset": "bogus"}})["color"]["preset"] == "warm"
    for preset in vr.COLOR_PRESETS:
        fx = vr.normalize_fx({"mirror": False, "color": {"on": True, "preset": preset, "powers": {preset: 100}}, "grain": {"on": True, "power": 100}})
        g = vr.fx_graph(fx, "in", "out")
        assert "noise=alls=40.0:allf=t" in g
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=10", "-t", "0.3",
                            "-filter_complex", "[0:v]null[in];" + g, "-map", "[out]", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, (preset, r.stderr)
    assert vr.fx_graph({"mirror": False, "color": {"on": False}, "grain": {"on": False}}) == ""


def test_each_colour_look_keeps_its_own_strength():
    fx = vr.normalize_fx({"mirror": False, "color": {"on": True, "preset": "vivid", "powers": {"warm": 30, "vivid": 100}}})
    assert fx["color"]["powers"]["warm"] == 30 and fx["color"]["powers"]["cold"] == 60
    assert "saturation=1.450" in vr.fx_graph(fx, "in", "out")
