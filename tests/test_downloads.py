"""
tests/test_downloads.py — «Папка для завантажень»: the folder setting, saving a file into it, «Відкрити папку».
"""
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from backend import downloads
from backend.server import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def default_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "default_dir", lambda: tmp_path / "Downloads" / downloads.FOLDER_NAME)
    # app_config is read from the real user_settings.json at import, so start from the defaults
    # (the settings file itself is isolated by conftest) instead of whatever the author last clicked
    reset = {"studio": {"download_dir": "", "download_ask_daily": True, "download_asked_on": ""}}
    client.post("/api/settings", json=reset)
    yield
    client.post("/api/settings", json=reset)


@pytest.fixture()
def fake_studio():
    """A tiny local server that answers like a studio download (Ukrainian name in Content-Disposition)."""
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/boom":
                body = b'{"detail": "\\u041d\\u0435 \\u0432\\u0438\\u0439\\u0448\\u043b\\u043e"}'
                self.send_response(409)
            else:
                body = b"VIDEO"
                self.send_response(200)
                self.send_header("Content-Disposition", f"attachment; filename*=utf-8''{quote('06 Кліп 9x16.mp4')}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_info_defaults_to_downloads_studio_folder():
    i = client.get("/api/downloads/info").json()
    assert i["is_default"] is True
    assert i["folder"].endswith(downloads.FOLDER_NAME)
    assert i["ask_daily"] is True and i["asked_on"] == ""


def test_folder_setting_is_validated_and_created(tmp_path):
    target = tmp_path / "мої кліпи"
    r = client.post("/api/settings", json={"studio": {"download_dir": str(target)}})
    assert r.status_code == 200 and target.is_dir()
    assert client.get("/api/downloads/info").json()["folder"] == str(target)
    assert client.post("/api/settings", json={"studio": {"download_dir": "relative/path"}}).status_code == 400
    assert client.post("/api/settings", json={"studio": {"download_asked_on": "yesterday"}}).status_code == 400
    assert client.post("/api/settings", json={"studio": {"download_asked_on": "2026-12-02"}}).status_code == 200


def test_save_writes_into_folder_with_the_server_file_name(tmp_path, fake_studio):
    saved = downloads.save_from_studio(fake_studio, "/api/x", tmp_path / "out")
    assert saved.name == "06 Кліп 9x16.mp4" and saved.read_bytes() == b"VIDEO"
    again = downloads.save_from_studio(fake_studio, "/api/x", tmp_path / "out")  # nothing is overwritten
    assert again.name == "06 Кліп 9x16 (2).mp4" and again.exists() and saved.exists()
    assert not list((tmp_path / "out").glob("*.part"))


def test_save_endpoint_uses_the_configured_folder(tmp_path, fake_studio, monkeypatch):
    folder = tmp_path / "saved"
    client.post("/api/settings", json={"studio": {"download_dir": str(folder)}})
    monkeypatch.setattr(downloads, "save_from_studio", _wrap(fake_studio))
    r = client.post("/api/downloads/save", json={"url": "/api/x"})
    assert r.status_code == 200
    body = r.json()
    assert Path(body["path"]).parent == folder / downloads.date.today().isoformat() and Path(body["path"]).read_bytes() == b"VIDEO"


def _wrap(host):
    real = downloads.save_from_studio

    def call(_host, link, folder):
        return real(host, link, folder)
    return call


def test_save_refuses_foreign_links_and_passes_studio_errors(fake_studio, monkeypatch):
    for bad in ("http://evil.example/x", "//evil.example/x", "/other", "/api/..\\x"):
        assert client.post("/api/downloads/save", json={"url": bad}).status_code == 400
    monkeypatch.setattr(downloads, "save_from_studio", _wrap(fake_studio))
    r = client.post("/api/downloads/save", json={"url": "/api/boom"})
    assert r.status_code == 409 and r.json()["detail"] == "Не вийшло"


def test_reveal_only_inside_the_download_folder(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(downloads, "reveal", lambda p: opened.append(p))
    folder = tmp_path / "dl"
    client.post("/api/settings", json={"studio": {"download_dir": str(folder)}})
    (folder / "a.mp4").write_bytes(b"x")
    assert client.post("/api/downloads/reveal", json={"path": str(folder / "a.mp4")}).status_code == 200
    assert opened == [(folder / "a.mp4").resolve()]
    assert client.post("/api/downloads/reveal", json={"path": str(tmp_path / "other.txt")}).status_code == 400


def test_select_command_quotes_only_the_path():
    from pathlib import PureWindowsPath

    cmd = downloads.select_command(PureWindowsPath(r"C:\Users\Артур\Downloads\Студія моментів\17 ВИТРАТИ 9x16.mp4"))
    assert cmd == r'explorer /select,"C:\Users\Артур\Downloads\Студія моментів\17 ВИТРАТИ 9x16.mp4"'


def test_pick_folder_returns_the_choice_without_saving(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "pick_folder", lambda start: str(tmp_path / "chosen"))
    assert client.post("/api/downloads/pick-folder").json() == {"folder": str(tmp_path / "chosen")}
    assert client.get("/api/downloads/info").json()["is_default"] is True


def test_download_quality_setting_is_saved_and_validated():
    try:
        for q in ("1080", "720", "best"):
            r = client.post("/api/settings", json={"studio": {"download_quality": q}})
            assert r.status_code == 200 and r.json()["values"]["studio"]["download_quality"] == q
        assert client.post("/api/settings", json={"studio": {"download_quality": "4k"}}).status_code == 400
    finally:
        client.post("/api/settings", json={"studio": {"download_quality": "best"}})


# ── dated subfolders, test files, temporary cleanup ──────────────────────────

def test_target_folder_is_today_or_temp(tmp_path):
    from datetime import date
    assert downloads.target_folder(tmp_path, False, date(2026, 12, 3)) == tmp_path / "2026-12-03"
    assert downloads.target_folder(tmp_path, True) == tmp_path / downloads.TEMP_FOLDER


def test_test_projects_are_recognised_by_title():
    assert downloads.is_test_title("Тестовий_подкаст_1") and downloads.is_test_title("test clip")
    assert not downloads.is_test_title("Подкаст про вінірі") and not downloads.is_test_title("")
    assert downloads.project_id_of("/api/projects/abc-1/clips/0/download") == "abc-1"
    assert downloads.project_id_of("/api/other") is None


def test_save_endpoint_makes_a_dated_folder_and_a_temp_one_for_tests(tmp_path, fake_studio, monkeypatch):
    from datetime import date
    root = tmp_path / "saved"
    client.post("/api/settings", json={"studio": {"download_dir": str(root)}})
    monkeypatch.setattr(downloads, "save_from_studio", _wrap(fake_studio))
    real = Path(client.post("/api/downloads/save", json={"url": "/api/x"}).json()["path"])
    assert real.parent == root / date.today().isoformat()
    from backend import db
    monkeypatch.setattr(db, "get_project", lambda pid: {"title": "Тестовий_подкаст_1"})
    test = Path(client.post("/api/downloads/save", json={"url": "/api/projects/p1/x"}).json()["path"])
    assert test.parent == root / downloads.TEMP_FOLDER


def test_purge_removes_only_old_temp_files(tmp_path):
    import os, time
    old_day = tmp_path / "2026-11-01"; old_day.mkdir()
    keep = old_day / "clip.mp4"; keep.write_bytes(b"1")
    temp = tmp_path / downloads.TEMP_FOLDER; temp.mkdir()
    old, fresh = temp / "old.mp4", temp / "fresh.mp4"
    old.write_bytes(b"1"); fresh.write_bytes(b"1")
    long_ago = time.time() - 30 * 86400
    for f in (keep, old):
        os.utime(f, (long_ago, long_ago))
    assert downloads.purge_temp(tmp_path) == 1
    assert keep.exists() and fresh.exists() and not old.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
def test_same_folder_ignores_case_slashes_and_trailing_separator():
    assert downloads.same_folder(r"C:\Users\A\Студія моментів", "c:/users/a/студія моментів/")
    assert not downloads.same_folder(r"C:\a", r"C:\b")
    assert not downloads.same_folder("", "")


def test_focus_open_window_reports_found_and_not_found(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return type("R", (), {"returncode": seen.get("rc", 0)})()

    monkeypatch.setattr(downloads.subprocess, "run", fake_run)
    assert downloads.focus_open_window(tmp_path) is True
    assert seen["env"]["STUDIO_FOLDER"] == str(tmp_path) and seen["timeout"] == 10
    seen["rc"] = 3
    assert downloads.focus_open_window(tmp_path) is False

    def boom(*a, **k):
        raise OSError("no powershell")
    monkeypatch.setattr(downloads.subprocess, "run", boom)
    assert downloads.focus_open_window(tmp_path) is False


def test_reveal_focuses_open_window_else_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(downloads.sys, "platform", "win32")
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    popen, started = [], []
    monkeypatch.setattr(downloads.subprocess, "Popen", lambda c, *a, **k: popen.append(c))
    monkeypatch.setattr(downloads.os, "startfile", lambda p: started.append(p), raising=False)
    monkeypatch.setattr(downloads, "focus_open_window", lambda folder: True)
    downloads.reveal(f)
    assert not popen and not started  # existing window focused, nothing new opened
    monkeypatch.setattr(downloads, "focus_open_window", lambda folder: False)
    downloads.reveal(f)
    assert popen and popen[0].startswith("explorer /select,")
    downloads.reveal(tmp_path)
    assert started == [str(tmp_path)]


def test_focus_script_handles_the_foreground_lock():
    # the pure script text: restore + raise + the ALT tap / thread attach that beat the foreground lock
    for needle in ("keybd_event", "AttachThreadInput", "BringWindowToTop", "SetForegroundWindow", "ShowWindow", "exit 3"):
        assert needle in downloads.FOCUS_SCRIPT


@pytest.mark.parametrize("busy, saved", [(2, True), (5, False)])
def test_a_file_held_for_a_moment_is_still_saved(tmp_path, monkeypatch, busy, saved):
    """Something looking at the fresh .part made «Скачати» fail with WinError 32."""
    part, target, real, tries = tmp_path / "a.mp4.part", tmp_path / "a.mp4", os.replace, []
    part.write_bytes(b"x")

    def held(a, b):
        tries.append(1)
        if len(tries) <= busy:
            raise PermissionError(32, "being used by another process")
        real(a, b)

    monkeypatch.setattr(downloads.os, "replace", held)
    monkeypatch.setattr(downloads.time, "sleep", lambda s: None)
    if saved:
        downloads._replace_patiently(part, target)
    else:
        with pytest.raises(PermissionError):
            downloads._replace_patiently(part, target)
    assert target.exists() == saved and len(tries) == (3 if saved else 5)
