"""
backend/downloads.py — «Папка для завантажень».

Every file the user downloads (clips, «Чисті відео», ZIP, SRT…) is saved by the studio itself into one
permanent folder (studio.download_dir, by default Downloads\\Студія моментів) instead of the browser's
own download place, where the files were hard to find. The page asks `save_from_studio` to fetch its own
`/api/...` link and write the answer into that folder.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import date
from email.message import Message
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import unquote

log = logging.getLogger(__name__)

FOLDER_NAME = "Студія моментів"
# Real downloads go into a subfolder named by the day («2026-12-03»), made on the first save that day.
# Files of test projects go into TEMP_FOLDER instead and are removed after TEMP_DAYS days.
TEMP_FOLDER = "_тимчасові"
TEMP_DAYS = 7
_PROJECT_LINK = re.compile(r"^/api/projects/([^/?#]+)/")
_BAD_NAME = re.compile(r'[\x00-\x1f\\/:*?"<>|]')

# run_studio.py puts the native folder dialog of its window here; without a window tkinter is used
_picker: Optional[Callable[[str], Optional[str]]] = None
_pick_lock = threading.Lock()


def set_folder_picker(fn: Optional[Callable[[str], Optional[str]]]) -> None:
    global _picker
    _picker = fn


def default_dir() -> Path:
    return Path.home() / "Downloads" / FOLDER_NAME


def current_dir() -> Path:
    from config_loader import app_config

    raw = (app_config.studio.download_dir or "").strip()
    return Path(raw) if raw else default_dir()


def is_test_title(title: str) -> bool:
    """«Тестовий_подкаст_1», «test clip»…: a project made only to check the studio, not a real video."""
    t = (title or "").strip().lower()
    return t.startswith(("тест", "test"))


def project_id_of(link: str) -> Optional[str]:
    m = _PROJECT_LINK.match(link or "")
    return m.group(1) if m else None


def target_folder(root: Path, is_test: bool = False, today: Optional[date] = None) -> Path:
    """Where a file is saved: root/<today>, or root/_тимчасові for test projects."""
    if is_test:
        return root / TEMP_FOLDER
    return root / (today or date.today()).isoformat()


def purge_temp(root: Path, days: int = TEMP_DAYS, now: Optional[float] = None) -> int:
    """Deletes files older than `days` from root/_тимчасові ONLY. Dated folders and the files in them are never touched."""
    temp = root / TEMP_FOLDER
    if not temp.is_dir():
        return 0
    limit = (now if now is not None else time.time()) - days * 86400
    removed = 0
    for f in temp.iterdir():
        try:
            if f.is_file() and not f.is_symlink() and f.stat().st_mtime < limit:
                f.unlink()
                removed += 1
        except OSError as e:
            log.warning("Could not remove a temporary download %s: %s", f, e)
    return removed


def validate_dir(raw: str) -> str:
    """Checks a folder chosen by the user: absolute, can be created and written to. '' = the default one."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    if not p.is_absolute():
        raise ValueError("Вкажіть повний шлях до папки.")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / f".studio_write_test_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        raise ValueError("У цю папку не вдається записати. Оберіть іншу.")
    return str(p)


def pick_folder(start: Optional[Path] = None) -> Optional[str]:
    """Native «choose a folder» dialog. Returns the path, or None when the user cancelled."""
    start_dir = str(start if start and start.exists() else Path.home())
    with _pick_lock:
        if _picker is not None:
            return _picker(start_dir) or None
        try:
            import tkinter
            from tkinter import filedialog

            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            try:
                return filedialog.askdirectory(initialdir=start_dir, title="Папка для завантажень") or None
            finally:
                root.destroy()
        except Exception as e:  # no tkinter: the page says so
            log.warning("No folder dialog: %s", e)
            raise RuntimeError("Не вдалося відкрити вибір папки. Вставте шлях до папки вручну.")


def _file_name(content_disposition: str, fallback: str) -> str:
    msg = Message()
    msg["content-disposition"] = content_disposition or ""
    name = msg.get_param("filename*", header="content-disposition")
    if name:
        value = name[2] if isinstance(name, tuple) else str(name)
        name = unquote(value)
    else:
        name = msg.get_filename() or ""
    name = _BAD_NAME.sub("_", name).strip(". ")
    return name or fallback


def _free_path(folder: Path, name: str) -> Path:
    target = folder / name
    n = 2
    while target.exists():
        target = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return target


def _replace_patiently(part: Path, target: Path) -> None:
    """os.replace, but whatever still holds the fresh file on Windows (an antivirus, a cloud disk) gets a few seconds to let go."""
    for pause in (0.2, 0.5, 1.0, 2.0, None):
        try:
            os.replace(part, target)
            return
        except PermissionError:
            if pause is None:
                raise
            time.sleep(pause)


def save_from_studio(host: str, link: str, folder: Path) -> Path:
    """Fetches the studio's own `link` (a path starting with /api/) and saves the answer into `folder`."""
    if not link.startswith("/api/") or "\\" in link or link.startswith("//"):
        raise ValueError("Це не посилання на файл студії.")
    folder.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(f"http://{host}{link}", headers={"Host": host})
    with urllib.request.urlopen(req, timeout=3600) as resp:  # a vertical render may take minutes
        name = _file_name(resp.headers.get("Content-Disposition", ""), "clip.mp4")
        target = _free_path(folder, name)
        part = target.with_name(target.name + ".part")
        try:
            with open(part, "wb") as out:
                shutil.copyfileobj(resp, out, 1024 * 1024)
            _replace_patiently(part, target)
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
    return target


def select_command(path: Path) -> str:
    """Command line `explorer /select,"<path>"`.

    Passed as ONE string on purpose: with a list, subprocess quotes the whole `/select,C:\\a b\\c.mp4`
    argument, Explorer cannot parse it and silently opens «Документи» (paths with spaces/Cyrillic).
    """
    return f'explorer /select,"{path}"'


def same_folder(a: str, b: str) -> bool:
    """True when two Windows paths name the same folder (case, slashes and trailing separator ignored)."""
    def norm(p: str) -> str:
        return os.path.normcase(os.path.normpath(p.strip())) if p and p.strip() else ""
    na, nb = norm(a), norm(b)
    return bool(na) and na == nb


# The folder to look for comes in the STUDIO_FOLDER environment variable, never pasted into the script text
# (no quoting problems with spaces/Cyrillic, nothing to inject).
FOCUS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$target = [IO.Path]::GetFullPath($env:STUDIO_FOLDER).TrimEnd('\').ToLowerInvariant()
Add-Type -Namespace Win -Name User32 -MemberDefinition '
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, IntPtr pid);
[DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a, uint b, bool attach);
[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
[DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();'
function Focus-Window($h) {
  # Windows refuses SetForegroundWindow from a background process: tap ALT and attach to the foreground thread first
  [Win.User32]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
  [Win.User32]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
  $fg = [Win.User32]::GetForegroundWindow()
  $fgThread = [Win.User32]::GetWindowThreadProcessId($fg, [IntPtr]::Zero)
  $me = [Win.User32]::GetCurrentThreadId()
  $attached = $false
  if ($fgThread -ne 0 -and $fgThread -ne $me) { $attached = [Win.User32]::AttachThreadInput($me, $fgThread, $true) }
  if ([Win.User32]::IsIconic($h)) { [void][Win.User32]::ShowWindow($h, 9) }
  [void][Win.User32]::BringWindowToTop($h)
  [void][Win.User32]::SetForegroundWindow($h)
  if ($attached) { [void][Win.User32]::AttachThreadInput($me, $fgThread, $false) }
}
foreach ($w in (New-Object -ComObject Shell.Application).Windows()) {
  try {
    $p = $w.Document.Folder.Self.Path
    if ($p -and ([IO.Path]::GetFullPath($p).TrimEnd('\').ToLowerInvariant() -eq $target)) {
      Focus-Window ([IntPtr]$w.HWND)
      exit 0
    }
  } catch { }
}
exit 3
"""


def focus_open_window(folder: Path) -> bool:
    """Brings an already open Explorer window of `folder` to the front. False if none (or on any failure)."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", FOCUS_SCRIPT],
            env={**os.environ, "STUDIO_FOLDER": str(folder)},
            capture_output=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001 - fall back to opening a new window
        log.debug("focus_open_window failed", exc_info=True)
        return False


def reveal(path: Path) -> None:
    """Opens Explorer with the file selected (the folder if the file is gone).

    If a window of that folder is already open, it is brought to the front instead of opening a new one.
    """
    if sys.platform != "win32":
        raise RuntimeError("Відкрити папку можна лише у Windows.")
    focus_dir = path.parent if path.is_file() else (path if path.suffix == "" else path.parent)
    if focus_dir.is_dir() and focus_open_window(focus_dir):
        return
    if path.is_file():
        subprocess.Popen(select_command(path))  # explorer's exit code is always 1: no check
    else:
        folder = path if path.suffix == "" else path.parent
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))  # type: ignore[attr-defined]
