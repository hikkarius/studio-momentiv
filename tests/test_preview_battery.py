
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


def test_building_tells_the_editor_while_the_copy_is_in_line(tmp_path):
    out = str(tmp_path / "preview.mp4")
    assert not pp.building(tmp_path)
    pp._pending.add(out)
    try:
        assert pp.building(tmp_path)
    finally:
        pp._pending.discard(out)
    assert not pp.building(tmp_path)


def test_preview_state_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from backend import server
    c = TestClient(server.app)
    pdir = server.OUTPUT_DIR / "p_state1"
    pdir.mkdir(parents=True, exist_ok=True)
    assert c.get("/api/projects/p_state1/preview-state").json() == {"ready": False, "building": False, "preview_path": None}
    out = str(pp.path_for(pdir))
    pp._pending.add(out)
    try:
        assert c.get("/api/projects/p_state1/preview-state").json()["building"] is True
    finally:
        pp._pending.discard(out)
    pp.path_for(pdir).write_bytes(b"x" * 2000)
    r = c.get("/api/projects/p_state1/preview-state").json()
    assert r["ready"] is True and r["building"] is False and r["preview_path"]
