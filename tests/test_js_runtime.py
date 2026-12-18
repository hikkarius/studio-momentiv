"""Deno for yt-dlp: found on PATH when ours exists, never raises, never downloads outside Windows."""
import os
import sys

import js_runtime


def test_add_to_path_only_when_exe_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(js_runtime, "ROOT", tmp_path)
    monkeypatch.setenv("PATH", "/usr/bin")
    assert js_runtime.add_to_path() is False
    d = tmp_path / "tools" / "deno"
    d.mkdir(parents=True)
    (d / "deno.exe").write_bytes(b"x")
    assert js_runtime.add_to_path() is True
    assert os.environ["PATH"].split(os.pathsep)[0] == str(d)
    js_runtime.add_to_path()  # second call does not duplicate
    assert os.environ["PATH"].split(os.pathsep).count(str(d)) == 1


def test_ensure_deno_does_not_download_off_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(js_runtime, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(js_runtime.shutil, "which", lambda _n: None)
    monkeypatch.setattr(js_runtime.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    assert js_runtime.ensure_deno() is False


def test_ensure_deno_survives_download_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(js_runtime, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(js_runtime.shutil, "which", lambda _n: None)

    def boom(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(js_runtime.urllib.request, "urlopen", boom)
    assert js_runtime.ensure_deno() is False
