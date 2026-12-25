"""
How ffmpeg decodes the source video: on the GPU when there is an NVIDIA card, else with the fastest CPU decoder.

A 4K AV1 or VP9 source costs most in decoding. Every decoder gives the very same pixels, so only the time changes:
- GPU (NVDEC through -hwaccel): turned on at start when an NVIDIA GPU is found (state.get_gpu_capabilities);
  friends without one keep the CPU. For AV1 the GPU needs ffmpeg's own «av1» decoder, which ffmpeg does not pick
  by itself.
- CPU and AV1: libdav1d. Left to itself the Windows ffmpeg build picks libaom, many times slower on 4K (a 30 s
  clip could take minutes).
Any run that fails with the GPU is repeated on the CPU, and that codec stays on the CPU for RECHECK_AFTER seconds, then
the GPU is tried again (one hiccup used to leave the processor decoding until the studio restarted: 2-4 times slower).
Not every NVIDIA card decodes AV1 (only RTX 30xx and newer): on a GTX 1650 the GPU run of an AV1 source failed only
after ~90 s, every render. So before the first AV1 run a few frames are decoded as a test (_gpu_decodes).
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger("shorts_core")

HWDEC = {"on": False}

_lock = threading.Lock()
_codecs: Dict[Tuple[str, float], str] = {}
_decoders: Optional[set] = None
_gpu_good: set = set()  # codecs the GPU decoded here
_gpu_bad: set = set()   # codecs it failed on: the CPU from now on
_cuda_scale_good: set = set()  # codecs where frames can stay on the GPU and be scaled there (scale_cuda)
_cuda_scale_bad: set = set()
RECHECK_AFTER = 600.0  # s; a «the GPU can't» verdict is forgotten after this long and the GPU is tried again
_bad_until: Dict[Tuple[str, str], float] = {}  # ("gpu" | "cuda", codec) -> monotonic time the verdict expires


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


def _forget_expired() -> None:
    """Drops the «bad» verdicts old enough to be checked again (call with _lock held)."""
    now = time.monotonic()
    for key, until in list(_bad_until.items()):
        if now >= until:
            del _bad_until[key]
            (_gpu_bad if key[0] == "gpu" else _cuda_scale_bad).discard(key[1])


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
    # not «auto»: on a laptop with two graphics chips it takes the built-in one (AMD through DXVA2), which has no AV1
    return ["-hwaccel", "cuda", *(["-c:v", "av1"] if codec == "av1" else [])]


def _gpu_decodes(source: str, codec: str) -> bool:
    """Whether the GPU decodes this codec here. Only AV1 is tested up front: for the other codecs ffmpeg quietly
    falls back to the CPU by itself, but its own «av1» decoder has no CPU path and just fails, slowly."""
    with _lock:
        _forget_expired()
        if codec != "av1":
            return codec not in _gpu_bad
        if codec in _gpu_bad or codec in _gpu_good:
            return codec in _gpu_good
    ok, why = False, ""
    for attempt in range(2):  # one failed test proves little: the GPU may just be busy this second
        try:
            proc = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-xerror", *_gpu_args(codec), "-i", source,
                                   "-map", "0:v:0", "-frames:v", "3", "-f", "null", "-"],
                                  capture_output=True, timeout=45)
            ok = proc.returncode == 0
            why = (proc.stderr or b"").decode("utf-8", "replace").strip()[-200:]
        except (OSError, subprocess.SubprocessError) as e:
            ok, why = False, str(e)
        if ok:
            break
        if attempt == 0:
            time.sleep(1.0)
    mark_gpu(codec, ok, why)
    return ok


def mark_gpu(codec: str, ok: bool, why: str = "") -> None:
    """Remembers whether the GPU decodes this codec: «yes» until restart, «no» for RECHECK_AFTER seconds."""
    with _lock:
        if ok:
            _gpu_good.add(codec)
            return
        _bad_until[("gpu", codec)] = time.monotonic() + RECHECK_AFTER
        if codec in _gpu_bad:
            return
        _gpu_bad.add(codec)
        _gpu_good.discard(codec)
    log.warning(f"The GPU does not decode {codec or 'this video'} right now: the processor decodes it for the next "
                f"{RECHECK_AFTER / 60:.0f} min" + (f" ({why})" if why else ""))


def gpu_failed(source: Optional[str]) -> None:
    """Call when a run failed the GPU way and the very same run then worked on the CPU."""
    mark_gpu(video_codec(source) if source else "", False)


def _cuda_args(codec: str) -> List[str]:
    return ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda", *(["-c:v", "av1"] if codec == "av1" else [])]


def _cuda_scale_works(source: str, codec: str) -> bool:
    """Whether frames of this codec can stay on the GPU and be scaled there (a few frames are tried once)."""
    with _lock:
        _forget_expired()
        if codec in _cuda_scale_bad or codec in _cuda_scale_good:
            return codec in _cuda_scale_good
    ok = False
    for attempt in range(2):  # see _gpu_decodes: a busy GPU must not switch GPU scaling off
        try:
            ok = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-xerror", *_cuda_args(codec), "-t", "0.3",
                                 "-i", source, "-an", "-vf", "scale_cuda=64:36,hwdownload,format=nv12", "-f", "null", "-"],
                                capture_output=True, timeout=45).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            break
        if attempt == 0:
            time.sleep(1.0)
    with _lock:
        if ok:
            _cuda_scale_good.add(codec)
        else:
            _cuda_scale_bad.add(codec)
            _bad_until[("cuda", codec)] = time.monotonic() + RECHECK_AFTER
    if not ok:
        log.warning(f"Scaling on the GPU does not work for {codec or 'this video'} right now: the processor scales it "
                    f"for the next {RECHECK_AFTER / 60:.0f} min")
    return ok


def cuda_scale_failed(source: Optional[str]) -> None:
    """Call when a run with frames on the GPU failed and the next way worked: no more GPU scaling for this codec."""
    codec = video_codec(source) if source else ""
    with _lock:
        _cuda_scale_good.discard(codec)
        _cuda_scale_bad.add(codec)
        _bad_until[("cuda", codec)] = time.monotonic() + RECHECK_AFTER
    log.warning(f"Scaling on the GPU failed for {codec or 'this video'}: the processor scales it for the next "
                f"{RECHECK_AFTER / 60:.0f} min")


def scale(dec: List[str], w: int, h: int, fmt: str) -> str:
    """Filter text that scales to exactly w x h (even numbers) and gives pixel format fmt: on the GPU when the
    decoder options keep frames there (dec has -hwaccel_output_format), else on the CPU."""
    if "-hwaccel_output_format" in dec:
        return f"scale_cuda={w}:{h}:interp_algo=bicubic,hwdownload,format=nv12,format={fmt}"
    return f"scale={w}:{h},format={fmt}"


def frames_to_cpu(dec: List[str], graph: str, size: Optional[Tuple[int, int]] = None) -> str:
    """filter_complex text for the decoder options dec (one of decode_tries(..., gpu_scale=True)) when the whole
    filter graph works on ordinary frames: with frames kept on the GPU they are copied to memory first. Decoding on
    the GPU and copying the frames out in one go is ~2.5x faster than ffmpeg's own copy (-hwaccel cuda alone) for a 4K
    source: 3 s instead of 7.5 s for 30 s of AV1. The graph must read the source only as [0:v].
    size=(w, h): the graph was built for a source scaled to that size (even numbers): the frames are scaled right
    where they enter, on the GPU when they are there (before the copy: the CPU never sees the 4K picture), else on the CPU."""
    on_gpu = "-hwaccel_output_format" in dec
    if not on_gpu and size is None:
        return graph
    # boxblur takes nv12 but blurs its interleaved colour plane as one (the colours shift): such a graph gets planar frames
    fmt = "nv12,format=yuv420p" if "boxblur" in graph else "nv12"
    if not on_gpu:
        return f"[0:v]scale={size[0]}:{size[1]}:flags=lanczos[hwd];" + graph.replace("[0:v]", "[hwd]")
    pre = f"scale_cuda={size[0]}:{size[1]}:interp_algo=lanczos:format=nv12," if size else ""
    return f"[0:v]{pre}hwdownload,format={fmt}[hwd];" + graph.replace("[0:v]", "[hwd]")


def decode_tries(source: Optional[str], gpu_scale: bool = False) -> List[List[str]]:
    """ffmpeg input options (before the source's -i), best first. With gpu_scale the first way keeps frames on the
    GPU (use scale() for the filter, which then must scale to a small size before any other filter)."""
    codec = video_codec(source) if source else ""
    cpu = ["-c:v", "libdav1d"] if codec == "av1" and "libdav1d" in available_decoders() else []
    tries = []
    if gpu_scale and HWDEC["on"] and source and _cuda_scale_works(source, codec):
        tries.append(_cuda_args(codec))
    if HWDEC["on"] and _gpu_decodes(source or "", codec):
        tries.append(_gpu_args(codec))
    tries.append(cpu)
    if cpu:
        tries.append([])  # whatever this ffmpeg picks by itself
    return tries


def run_decoding(build: Callable[[List[str]], List[str]], timeout: int, source: Optional[str] = None,
                 gpu_scale: bool = False, job: Any = None, **kw) -> subprocess.CompletedProcess:
    """Runs the ffmpeg command build(dec_args) (dec_args go right before the source's -i), with the best way to
    decode source first, then the next one if that run fails. Output is captured; kw goes to subprocess.run.
    job (backend.prepare.Job): a render made in advance, runs with a low priority and can be stopped."""
    proc = None
    gpu_failed_here = False
    cuda_failed_here = False
    for dec in decode_tries(source, gpu_scale):
        proc = job.run(build(dec), timeout=timeout, **kw) if job else subprocess.run(build(dec), capture_output=True, timeout=timeout, **kw)
        if proc.returncode == 0:
            if cuda_failed_here:  # a later way worked: it was keeping frames on the GPU
                cuda_scale_failed(source)
            if gpu_failed_here:  # the same command worked on the CPU: it was the GPU
                gpu_failed(source)
            return proc
        log.warning(f"ffmpeg run with decoder options {dec or 'default'} failed, trying the next way")
        if "-hwaccel_output_format" in dec:
            cuda_failed_here = True
        else:
            gpu_failed_here = gpu_failed_here or "-hwaccel" in dec
    return proc
