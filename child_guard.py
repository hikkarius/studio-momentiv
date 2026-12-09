"""
child_guard.py — ffmpeg must never outlive the studio.

The window is closed with os._exit(0), which stops Python but not the ffmpeg it started. A 4K preview copy then kept
decoding for hours with nobody to read it, and every new start of the studio began another one: three of them
at 100% of the processor at once.

Two protections (Windows):
- install(): every ffmpeg / ffprobe the studio starts is put into a job object that kills its members when the studio
  process ends, however it ends (closed window, Ctrl+C, crash, Task Manager).
- kill_leftovers(root): at start, ends the ffmpeg of THIS project's tools folder whose parent is gone (left by a studio
  that ran without the protection above). Other programs' ffmpeg is never touched.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from typing import Optional

_NAMES = ("ffmpeg", "ffprobe")
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_KILL_ON_JOB_CLOSE = 0x2000
_TH32CS_SNAPPROCESS = 0x2
_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259

_job: Optional[int] = None  # the handle stays open as long as the studio lives


class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    return k


def _make_job(k) -> Optional[int]:
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                                     ctypes.sizeof(limits)):
        k.CloseHandle(job)
        return None
    return job


def _is_media_tool(args) -> bool:
    first = args[0] if isinstance(args, (list, tuple)) and args else args
    if isinstance(first, os.PathLike):
        first = os.fspath(first)
    if isinstance(first, bytes):
        first = first.decode("utf-8", "ignore")
    if not isinstance(first, str) or not first:
        return False
    if not isinstance(args, (list, tuple)):  # a command line: the program is its first word
        first = first.strip().split('"')[1] if first.lstrip().startswith('"') else first.split()[0]
    stem = os.path.splitext(os.path.basename(first))[0].lower()
    return stem in _NAMES


def install() -> bool:
    """Puts every ffmpeg / ffprobe started through subprocess.Popen into the kill-on-exit job."""
    global _job
    if sys.platform != "win32" or getattr(subprocess.Popen, "_studio_child_guard", False):
        return False
    try:
        k = _kernel32()
        _job = _make_job(k)
    except Exception as e:
        print(f"[!] child_guard: cannot make the job: {e}")
        return False
    if not _job:
        return False
    original_init = subprocess.Popen.__init__

    def __init__(self, *a, **kw):
        original_init(self, *a, **kw)
        try:
            args = a[0] if a else kw.get("args")
            if _is_media_tool(args) and not k.AssignProcessToJobObject(_job, int(self._handle)):
                print(f"[!] child_guard: ffmpeg is not tied to the studio (error {ctypes.get_last_error()})")
        except Exception as e:
            print(f"[!] child_guard: {e}")

    subprocess.Popen.__init__ = __init__
    subprocess.Popen._studio_child_guard = True
    return True


def _filetime(ft) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _created(k, handle) -> int:
    c, e, ker, usr = (wintypes.FILETIME() for _ in range(4))
    return _filetime(c) if k.GetProcessTimes(handle, *map(ctypes.byref, (c, e, ker, usr))) else 0


def _image_path(k, handle) -> str:
    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(len(buf))
    return buf.value if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""


def _parent_alive(k, parent_pid: int, child_created: int) -> bool:
    h = k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, parent_pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != _STILL_ACTIVE:
            return False
        return _created(k, h) <= child_created  # a parent born after its child is a reused process id
    finally:
        k.CloseHandle(h)


def kill_leftovers(root) -> int:
    """Ends ffmpeg / ffprobe from `root` (the project folder) whose starter no longer exists. Returns how many."""
    if sys.platform != "win32":
        return 0
    root_norm = os.path.normcase(os.path.abspath(str(root))) + os.sep
    killed = 0
    k = _kernel32()
    snap = k.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return 0
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if os.path.splitext(entry.szExeFile)[0].lower() in _NAMES:
                h = k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_TERMINATE, False, entry.th32ProcessID)
                if h:
                    try:
                        if (os.path.normcase(_image_path(k, h)).startswith(root_norm)
                                and not _parent_alive(k, entry.th32ParentProcessID, _created(k, h))
                                and k.TerminateProcess(h, 1)):
                            killed += 1
                    finally:
                        k.CloseHandle(h)
            ok = k.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k.CloseHandle(snap)
    return killed
