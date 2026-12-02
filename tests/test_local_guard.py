"""The server refuses foreign Hosts (DNS rebinding) and state-changing requests from other sites (CSRF)."""
from fastapi.testclient import TestClient

from backend import server

client = TestClient(server.app)


def test_foreign_host_refused():
    r = client.get("/api/storage", headers={"Host": "evil.example:8000"})
    assert r.status_code == 403


def test_local_hosts_allowed():
    for host in ("127.0.0.1:8000", "localhost:8000", "[::1]:8000"):
        assert client.get("/api/storage", headers={"Host": host}).status_code == 200


def test_cross_site_post_refused():
    r = client.post("/api/settings/reset", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/settings/reset", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_same_origin_post_and_no_origin_allowed():
    ok = {"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000"}
    assert client.post("/api/queue/clear-finished", headers=ok).status_code == 200
    assert client.post("/api/queue/clear-finished").status_code == 200
