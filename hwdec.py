"""
How ffmpeg decodes the source video: on the GPU when there is an NVIDIA card, else with the fastest CPU decoder.

A 4K AV1 or VP9 source costs most in decoding. Every decoder gives the very same pixels, so only the time changes:
- GPU (NVDEC through -hwaccel): turned on at start when an NVIDIA GPU is found (state.get_gpu_capabilities);
  friends without one keep the CPU. For AV1 the GPU needs ffmpeg's own «av1» decoder, which ffmpeg does not pick
  by itself.
- CPU and AV1: libdav1d. Left to itself the Windows ffmpeg build picks libaom, many times slower on 4K (a 30 s
  clip could take minutes).
Any run that fails with the GPU is repeated on the CPU, and that codec stays on the CPU until the studio restarts.
Not every NVIDIA card decodes AV1 (only RTX 30xx and newer): on a GTX 1650 the GPU run of an AV1 source failed only
after ~90 s, every render. So before the first AV1 run a few frames are decoded as a test (_gpu_decodes).
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger("shorts_core")

HWDEC = {"on": False}

_lock = threading.Lock()
_codecs: Dict[Tuple[str, float], str] = {}
_decoders: Optional[set] = None
_gpu_good: set = set()  # codecs the GPU decoded here
_gpu_bad: set = set()   # codecs it failed on: the CPU from now on


def available_decoders() -> set:
    """Names of the decoders this ffmpeg has (asked once)."""
    global _decoders
    with _lock:
        if _decoders is None:
            try:
                out = subprocess.run(["ffmpeg", "-hide_banner", "-decoders"], capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=20).stdout
                _decoders = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 1 and len(ln.split()[0]) == 6}
            except (OSError, subprocess.SubprocessError):
                _decoders = set()
        return _decoders


def video_codec(source: str) -> str:
    """Codec of the first video stream ('' when unknown), remembered per file."""
    try:
        key = (os.path.abspath(source), os.path.getmtime(source))
    except OSError:
        return ""
    with _lock:
        if key in _codecs:
            return _codecs[key]
    try:
        codec = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                                "-of", "csv=p=0", source], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        codec = ""
    with _lock:
        _codecs[key] = codec
    return codec


def _gpu_args(codec: str) -> List[str]:
    return ["-hwaccel", "auto", *(["-c:v", "av1"] if codec == "av1" else [])]


def _gpu_decodes(source: str, codec: str) -> bool:
    """Whether the GPU decodes this codec here. Only AV1 is tested up front: for the other codecs ffmpeg quietly
    falls back to the CPU by itself, but its own «av1» decoder has no CPU path and just fails, slowly."""
    if codec != "av1":
        return codec not in _gpu_bad
    with _lock:
        if codec in _gpu_bad or codec in _gpu_good:
            return codec in _gpu_good
    try:
        ok = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-xerror", *_gpu_args(codec), "-i", source,
                             "-map", "0:v:0", "-frames:v", "3", "-f", "null", "-"],
                            capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    mark_gpu(codec, ok)
    return ok


def mark_gpu(codec: str, ok: bool) -> None:
    """Remembers until restart whether the GPU decodes this codec."""
    with _lock:
        if ok:
            _gpu_good.add(codec)
            return
        if codec in _gpu_bad:
            return
        _gpu_bad.add(codec)
        _gpu_good.discard(codec)
    log.warning(f"The GPU does not decode {codec or 'this video'} here: the processor decodes it from now on")


def gpu_failed(source: Optional[str]) -> None:
    """Call when a run failed the GPU way and the very same run then worked on the CPU."""
    mark_gpu(video_codec(source) if source else "", False)


def decode_tries(source: Optional[str]) -> List[List[str]]:
    """ffmpeg input options (before the source's -i), best first."""
    codec = video_codec(source) if source else ""
    cpu = ["-c:v", "libdav1d"] if codec == "av1" and "libdav1d" in available_decoders() else []
    tries = []
    if HWDEC["on"] and _gpu_decodes(source or "", codec):
        tries.append(_gpu_args(codec))
    tries.append(cpu)
    if cpu:
        tries.append([])  # whatever this ffmpeg picks by itself
    return tries


def run_decoding(build: Callable[[List[str]], List[str]], timeout: int, source: Optional[str] = None,
                 **kw) -> subprocess.CompletedProcess:
    """Runs the ffmpeg command build(dec_args) (dec_args go right before the source's -i), with the best way to
    decode source first, then the next one if that run fails. Output is captured; kw goes to subprocess.run."""
    proc = None
    gpu_failed_here = False
    for dec in decode_tries(source):
        proc = subprocess.run(build(dec), capture_output=True, timeout=timeout, **kw)
        if proc.returncode == 0:
            if gpu_failed_here:  # the same command worked on the CPU: it was the GPU
                gpu_failed(source)
            return proc
        log.warning(f"ffmpeg run with decoder options {dec or 'default'} failed, trying the next way")
        gpu_failed_here = gpu_failed_here or "-hwaccel" in dec
    return proc
