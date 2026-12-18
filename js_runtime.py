"""
JavaScript runtime for yt-dlp (Deno).

Since late 2025 YouTube needs a JS runtime for full format lists; without one yt-dlp warns and some formats vanish.
yt-dlp picks Deno up from PATH by itself. On Windows the studio keeps its own copy in tools/deno (like ffmpeg in
tools/ffmpeg), downloaded once in the background at start; friends who already have the studio get it on their next launch.
Never raises: without Deno the studio works as before.
"""
import logging
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger("shorts_core")

ROOT = Path(__file__).resolve().parent
DENO_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
MAX_ZIP_BYTES = 300 * 1024 * 1024


def deno_dir() -> Path:
    return ROOT / "tools" / "deno"


def deno_exe() -> Path:
    return deno_dir() / "deno.exe"


def add_to_path() -> bool:
    """Puts tools/deno on PATH (child yt-dlp processes inherit it). True if our Deno is there."""
    if not deno_exe().exists():
        return False
    d = str(deno_dir())
    if d not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    return True


def ensure_deno() -> bool:
    """True when some Deno is available (system or ours). Downloads ours on Windows when missing."""
    if add_to_path() or shutil.which("deno"):
        return True
    if sys.platform != "win32":
        return False
    try:
        deno_dir().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=deno_dir().parent) as tmp:
            zpath = Path(tmp) / "deno.zip"
            req = urllib.request.Request(DENO_URL, headers={"User-Agent": "studio-momentiv"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zpath, "wb") as out:
                size = 0
                while chunk := resp.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_ZIP_BYTES:
                        raise RuntimeError("deno archive is too large")
                    out.write(chunk)
            with zipfile.ZipFile(zpath) as z:
                if "deno.exe" not in z.namelist():
                    raise RuntimeError("deno.exe is not in the archive")
                z.extract("deno.exe", tmp)
            os.replace(Path(tmp) / "deno.exe", deno_exe())
        log.info("Deno для yt-dlp встановлено: %s", deno_exe())
        return add_to_path()
    except Exception as exc:
        log.warning("Не вдалося завантажити Deno для yt-dlp (YouTube працюватиме з обмеженнями): %s", exc)
        return False
