"""Window zoom: clamped value, only works when the window registered itself, saved in settings."""
from backend import ui_zoom


def test_clamp():
    assert ui_zoom.clamp(10) == 50
    assert ui_zoom.clamp(999) == 200
    assert ui_zoom.clamp("125") == 125
    assert ui_zoom.clamp("abc") == 100


def test_apply_calls_window_only_when_registered():
    seen = []
    ui_zoom.set_applier(None)
    assert not ui_zoom.available()
    assert ui_zoom.apply(130) == 130 and seen == []
    ui_zoom.set_applier(seen.append)
    try:
        assert ui_zoom.available()
        assert ui_zoom.apply(300) == 200
        assert seen == [200]
    finally:
        ui_zoom.set_applier(None)
