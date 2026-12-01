"""Launcher logic (run_studio.py): flags, fallback to the browser, «already running». No real window or server."""
import builtins
import io
import subprocess
import sys
import types

import pytest

import run_studio


def test_parse_args_defaults():
    args = run_studio.parse_args([])
    assert args.browser is False
    assert args.port == 8000


def test_parse_args_flags():
    args = run_studio.parse_args(["--browser", "--port", "8011"])
    assert args.browser is True
    assert args.port == 8011


def test_window_only_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert run_studio.use_window(run_studio.parse_args([])) is True
    assert run_studio.use_window(run_studio.parse_args(["--browser"])) is False
    monkeypatch.setattr(sys, "platform", "linux")
    assert run_studio.use_window(run_studio.parse_args([])) is False


def test_load_webview_none_when_not_installed(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "webview" or name.startswith("webview."):
            raise ImportError("No module named 'webview'")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert run_studio.load_webview() is None


def test_no_webview_falls_back_to_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(run_studio, "load_webview", lambda: None)
    monkeypatch.setattr(run_studio, "has_console", lambda: True)
    monkeypatch.setattr(run_studio, "main_browser", lambda port: calls.append(("browser", port)))
    run_studio.main_window(8011)
    assert calls == [("browser", 8011)]


def test_no_console_fallback_starts_browser_mode_in_own_console(monkeypatch):
    started = []
    monkeypatch.setattr(run_studio, "has_console", lambda: False)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    run_studio.browser_fallback(8011)
    assert started and started[0][-3:] == ["--browser", "--port", "8011"]


def test_port_busy_focuses_existing_window(monkeypatch):
    monkeypatch.setattr(run_studio, "load_webview", lambda: types.SimpleNamespace())
    monkeypatch.setattr(run_studio, "port_busy", lambda port, host=run_studio.HOST: True)
    monkeypatch.setattr(run_studio, "focus_existing_window", lambda: True)
    monkeypatch.setattr(run_studio, "make_server", lambda port: pytest.fail("no second server"))
    monkeypatch.setattr(run_studio, "run_window", lambda *a, **kw: pytest.fail("no second window"))
    run_studio.main_window(8011)


def test_port_busy_without_window_opens_one_without_server(monkeypatch):
    windows = []
    monkeypatch.setattr(run_studio, "load_webview", lambda: types.SimpleNamespace())
    monkeypatch.setattr(run_studio, "port_busy", lambda port, host=run_studio.HOST: True)
    monkeypatch.setattr(run_studio, "focus_existing_window", lambda: False)
    monkeypatch.setattr(run_studio, "make_server", lambda port: pytest.fail("no second server"))
    monkeypatch.setattr(run_studio, "run_window", lambda wv, url, own_server: windows.append((url, own_server)))
    run_studio.main_window(8011)
    assert windows == [("http://127.0.0.1:8011", False)]


class _FakeServer:
    def __init__(self):
        self.should_exit = False
        self.stopped = False

    def run(self):
        import time
        while not self.should_exit:
            time.sleep(0.01)
        self.stopped = True


def test_window_closed_stops_server(monkeypatch):
    server = _FakeServer()
    monkeypatch.setattr(run_studio, "load_webview", lambda: types.SimpleNamespace())
    monkeypatch.setattr(run_studio, "port_busy", lambda port, host=run_studio.HOST: False)
    monkeypatch.setattr(run_studio, "wait_for_port", lambda port, timeout=30, alive=None: True)
    monkeypatch.setattr(run_studio, "make_server", lambda port: server)
    monkeypatch.setattr(run_studio, "run_window", lambda wv, url, own_server: None)
    run_studio.main_window(8011)
    assert server.should_exit and server.stopped


def test_window_failure_stops_server_and_falls_back(monkeypatch):
    server = _FakeServer()
    fallback = []

    def boom(*a, **kw):
        raise RuntimeError("no WebView2")

    monkeypatch.setattr(run_studio, "load_webview", lambda: types.SimpleNamespace())
    monkeypatch.setattr(run_studio, "port_busy", lambda port, host=run_studio.HOST: False)
    monkeypatch.setattr(run_studio, "wait_for_port", lambda port, timeout=30, alive=None: True)
    monkeypatch.setattr(run_studio, "make_server", lambda port: server)
    monkeypatch.setattr(run_studio, "run_window", boom)
    monkeypatch.setattr(run_studio, "browser_fallback", lambda port: fallback.append(port))
    run_studio.main_window(8011)
    assert server.stopped and fallback == [8011]


def test_redirect_output_when_no_console(monkeypatch, tmp_path):
    log = tmp_path / "studio_window.log"
    log.write_bytes(b"x" * (run_studio.WINDOW_LOG_MAX_BYTES + 1))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    run_studio.redirect_output_to_log(log)
    print("hello")
    sys.stdout.flush()
    text = log.read_text(encoding="utf-8")
    sys.stdout.close()
    assert "hello" in text and len(text) < 1000  # the big old log was started afresh


def test_redirect_output_keeps_console(monkeypatch, tmp_path):
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    run_studio.redirect_output_to_log(tmp_path / "x.log")
    assert sys.stdout is out
    assert not (tmp_path / "x.log").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
def test_hide_child_consoles_adds_no_window(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, *a, **kw: seen.append(kw.get("creationflags")))
    monkeypatch.setattr(subprocess.Popen, "_studio_no_window", False, raising=False)
    run_studio.hide_child_consoles()
    subprocess.Popen.__new__(subprocess.Popen).__init__(["x"])
    subprocess.Popen.__new__(subprocess.Popen).__init__(["x"], creationflags=subprocess.CREATE_NEW_CONSOLE)
    assert seen[0] & subprocess.CREATE_NO_WINDOW
    assert seen[1] == subprocess.CREATE_NEW_CONSOLE
