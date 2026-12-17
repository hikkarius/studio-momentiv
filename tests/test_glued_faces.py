"""A glued clip is scanned for faces piece by piece, never over the video between its pieces."""
from backend import server


def test_faces_of_pieces_skips_the_gap(monkeypatch):
    calls = []

    def fake_detect(source, a, b):
        calls.append((a, b))
        return {"w": 1, "h": 1, "samples": [[0.0, []], [1.0, []]], "cuts": [0.5]}

    monkeypatch.setattr(server.vertical_render, "detect_faces", fake_detect)
    out = server._faces_of_pieces("x.mp4", 100.0, 1000.0, [[130.0, 900.0]], False, 1)
    assert calls == [(100.0, 130.0), (900.0, 1000.0)]
    assert [t for t, _ in out["samples"]] == [0.0, 1.0, 800.0, 801.0]  # relative to the first scan's start
    assert 30.0 in out["cuts"] and 800.0 in out["cuts"]  # the edges of the seam
    assert out["pieces"] is True


def test_faces_of_pieces_plain_clip_is_one_scan(monkeypatch):
    calls = []
    monkeypatch.setattr(server.vertical_render, "detect_faces",
                        lambda s, a, b: (calls.append((a, b)), {"w": 1, "h": 1, "samples": [], "cuts": []})[1])
    out = server._faces_of_pieces("x.mp4", 10.0, 40.0, [], False, 1)
    assert calls == [(10.0, 40.0)] and "pieces" not in out
