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


def test_same_origin_on_another_port_allowed_but_not_a_foreign_site():
    """`run_studio.py --port N` and the browser tests run on other ports: the page's own origin (Origin = Host) keeps working."""
    own = {"Origin": "http://127.0.0.1:8123", "Host": "127.0.0.1:8123"}
    assert client.post("/api/queue/clear-finished", headers=own).status_code == 200
    own_localhost = {"Origin": "http://localhost:8123", "Host": "localhost:8123"}
    assert client.post("/api/queue/clear-finished", headers=own_localhost).status_code == 200
    foreign = {"Origin": "https://evil.example", "Host": "127.0.0.1:8123"}
    assert client.post("/api/queue/clear-finished", headers=foreign).status_code == 403
    other_local_port = {"Origin": "http://127.0.0.1:9999", "Host": "127.0.0.1:8123"}  # another local page is not this page
    assert client.post("/api/queue/clear-finished", headers=other_local_port).status_code == 403
    other_port_8000_host = {"Origin": "http://127.0.0.1:9999", "Host": "127.0.0.1:8000"}
    assert client.post("/api/queue/clear-finished", headers=other_port_8000_host).status_code == 403
    https_same_host = {"Origin": "https://127.0.0.1:8123", "Host": "127.0.0.1:8123"}  # not the page we serve (plain http)
    assert client.post("/api/queue/clear-finished", headers=https_same_host).status_code == 403
    rebinding = {"Origin": "http://evil.example:8123", "Host": "evil.example:8123"}  # Host must still be local
    assert client.post("/api/queue/clear-finished", headers=rebinding).status_code == 403
    assert client.post("/api/queue/clear-finished", headers={**own, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/queue/clear-finished", headers={"Host": "127.0.0.1:8123"}).status_code == 200  # no Origin: as before
