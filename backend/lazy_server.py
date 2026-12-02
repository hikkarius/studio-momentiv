"""
lazy_server.py — a stand-in for `backend.server` for route modules split out of server.py.

server.py imports those modules, so they cannot import it at the top. Attributes are looked up
on every access, so tests that replace `server.UPLOADS_DIR`, `server._stream_path` and so on
still reach the code that now lives in another module.
"""
from __future__ import annotations

import importlib


class _LazyServer:
    def __getattr__(self, name: str):
        return getattr(importlib.import_module("backend.server"), name)


server = _LazyServer()
