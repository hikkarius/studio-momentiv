
from backend import preview_proxy as pp


def test_on_battery_skips_copy_without_marking_failed(monkeypatch, tmp_path):
    out = str(tmp_path / "preview.mp4")
    pp._pending.add(out)
    called = []
    monkeypatch.setattr(pp, "on_battery", lambda: True)
    monkeypatch.setattr(pp, "make", lambda *a, **k: called.append(1))
    pp._process(str(tmp_path / "src.mp4"), out)
    assert not called
    assert out not in pp._failed
    assert out not in pp._pending


def test_plugged_in_runs_make(monkeypatch, tmp_path):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    out = str(tmp_path / "preview.mp4")
    pp._pending.add(out)
    called = []
    monkeypatch.setattr(pp, "on_battery", lambda: False)
    monkeypatch.setattr(pp, "make", lambda *a, **k: called.append(1) or None)
    pp._process(str(src), out)
    assert called
    pp._failed.discard(out)
