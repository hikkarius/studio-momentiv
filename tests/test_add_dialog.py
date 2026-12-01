"""Choices from the window «Налаштування для цього відео»: framing and quality travel with the queue item."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import db, queue_runner, server


@pytest.fixture
def client():
    return TestClient(server.app)


def test_queue_item_keeps_framing_and_quality(client):
    r = client.post("/api/queue", json={"urls": ["https://youtube.com/watch?v=abc"], "framing": "blur", "quality": "720"})
    item = r.json()["added"][0]
    assert item["framing"] == "blur" and item["quality"] == "720"


def test_bad_framing_is_refused(client):
    r = client.post("/api/queue", json={"urls": ["https://youtube.com/watch?v=abc"], "framing": "zoom"})
    assert r.status_code == 422


def test_full_frame_is_the_default_of_untouched_clips():
    db.create_project("p_add1", "t", "x.mp4", 600.0)
    assert db.get_project("p_add1")["default_framing"] == ""
    assert server._clip_vertical_opts("p_add1", {"vertical_opts": {}})["frame"] == "auto"
    db.set_project_framing("p_add1", "blur")
    assert server._clip_vertical_opts("p_add1", {"vertical_opts": {}})["frame"] == "blur"
    # a clip the author has already set keeps its own choice
    assert server._clip_vertical_opts("p_add1", {"vertical_opts": {"frame": "auto"}})["frame"] == "auto"
    db.set_project_framing("p_add1", "nonsense")
    assert db.get_project("p_add1")["default_framing"] == "blur"
