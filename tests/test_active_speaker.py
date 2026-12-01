"""Light-ASD (active_speaker.py): the speaker model runs without torch and gives one score per face frame."""
import numpy as np
import pytest

import active_speaker

pytestmark = pytest.mark.skipif(not active_speaker.available(), reason="onnxruntime or the model is missing")


def test_mfcc_rows_every_10_ms():
    t = np.arange(16000 * 2) / 16000
    feat = active_speaker.mfcc((np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16))
    assert feat.shape == (199, 13)
    assert np.isfinite(feat).all()


def test_model_scores_each_frame():
    rng = np.random.default_rng(0)
    faces = [rng.integers(0, 255, (112, 112), dtype=np.uint8) for _ in range(60)]  # 2.4 s at 25 fps
    audio = rng.normal(size=(240, 13)).astype(np.float32)
    scores = active_speaker._run(audio, faces)
    assert len(scores) == 60
    assert all(np.isfinite(scores))


def test_crop_is_the_model_size():
    gray = np.full((720, 1280), 128, np.uint8)
    assert active_speaker._crop(gray, [0.5, 0.4, 0.05, 0.1], 1280, 720).shape == (112, 112)


def test_no_people_keeps_samples(tmp_path):
    faces = {"w": 1920, "h": 1080, "samples": [[0.0, []], [0.25, []]], "cuts": []}
    out = active_speaker.score_faces("missing.mp4", 0, 0.5, faces)
    assert out["samples"] == [[0.0, []], [0.25, []]]
