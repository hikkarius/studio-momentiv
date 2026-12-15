"""
Who talks, by Light-ASD (active speaker detection: the face's lips + the sound together).

Light-ASD by Junhua Liao et al. (CVPR 2023), MIT licence: https://github.com/Junhua-Liao/Light-ASD
The model (weights fine-tuned on TalkSet) is exported to ONNX in assets/models/light_asd.onnx (4 MB)
and runs with onnxruntime on the CPU, so no torch is needed.

score_faces() takes the face samples of vertical_render.detect_faces() and puts the chance that each of
the (at most two) people of a shot talks into the 6th value of each face, where the mouth movement used to be,
so the rest of «Авто» (vertical_render._speaker_labels) works as before.
"""
from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "assets" / "models" / "light_asd.onnx"
FPS = 25            # the model wants 25 face crops and 100 MFCC rows a second
CROP_SCALE = 0.40   # as in Light-ASD's own demo
CHUNKS = (2, 4)
FACE_PX = 120     # face height (px) the crops are cut from; more only costs decoding time     # seconds; scores of a few chunk lengths are averaged (the demo uses 1..6)

_session = None
_session_lock = threading.Lock()


def available() -> bool:
    if not MODEL.exists():
        return False
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _model():
    global _session
    with _session_lock:
        if _session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            _session = ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])
        return _session


# ─── MFCC, same numbers as python_speech_features.mfcc (13 coefficients, 25 ms windows every 10 ms) ───

def mfcc(signal, rate: int = 16000):
    import numpy as np
    sig = np.asarray(signal, dtype=np.float64)
    if len(sig) == 0:
        return np.zeros((0, 13))
    sig = np.append(sig[0], sig[1:] - 0.97 * sig[:-1])
    flen, step, nfft = int(round(0.025 * rate)), int(round(0.01 * rate)), 512
    n = 1 if len(sig) <= flen else 1 + int(np.ceil((len(sig) - flen) / step))
    sig = np.concatenate([sig, np.zeros((n - 1) * step + flen - len(sig))])
    idx = np.arange(flen)[None, :] + (np.arange(n) * step)[:, None]
    pspec = np.square(np.abs(np.fft.rfft(sig[idx], nfft))) / nfft
    energy = pspec.sum(1)
    energy = np.where(energy == 0, np.finfo(float).eps, energy)
    hz2mel = lambda hz: 2595 * np.log10(1 + hz / 700.0)
    mel2hz = lambda mel: 700 * (10 ** (mel / 2595.0) - 1)
    nfilt = 26
    bins = np.floor((nfft + 1) * mel2hz(np.linspace(hz2mel(0), hz2mel(rate / 2), nfilt + 2)) / rate)
    fb = np.zeros((nfilt, nfft // 2 + 1))
    for j in range(nfilt):
        for i in range(int(bins[j]), int(bins[j + 1])):
            fb[j, i] = (i - bins[j]) / (bins[j + 1] - bins[j])
        for i in range(int(bins[j + 1]), int(bins[j + 2])):
            fb[j, i] = (bins[j + 2] - i) / (bins[j + 2] - bins[j + 1])
    feat = pspec @ fb.T
    feat = np.log(np.where(feat == 0, np.finfo(float).eps, feat))
    k = np.arange(nfilt)
    dct = np.cos(np.pi * (2 * k[None, :] + 1) * np.arange(13)[:, None] / (2 * nfilt)) * np.sqrt(2.0 / nfilt)
    dct[0] /= np.sqrt(2.0)
    out = feat @ dct.T
    out *= 1 + 11 * np.sin(np.pi * np.arange(13) / 22)
    out[:, 0] = np.log(energy)
    return out


def _audio(source: str, start: float, dur: float):
    import numpy as np
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", source, "-t", f"{dur:.3f}", "-vn",
           "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg не зміг прочитати звук: " + proc.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.int16)


def _box_at(hits: Dict[int, List[float]], times: Sequence[float], t: float) -> List[float]:
    """The face box at time t, linearly between the samples where the face was found."""
    ks = sorted(hits)
    prev = max((k for k in ks if times[k] <= t), default=ks[0])
    nxt = min((k for k in ks if times[k] >= t), default=ks[-1])
    a, b = hits[prev], hits[nxt]
    if prev == nxt or times[nxt] == times[prev]:
        return list(a[:4])
    w = (t - times[prev]) / (times[nxt] - times[prev])
    return [a[i] + (b[i] - a[i]) * w for i in range(4)]


def _crop(gray, box: Sequence[float], W: int, H: int):
    """The face crop Light-ASD was trained on: a square around the face (more below it), 112×112 gray."""
    import cv2
    import numpy as np
    cx, cy, fw, fh = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    s = max(fw, fh) / 2
    x0, x1 = cx - s * (1 + CROP_SCALE), cx + s * (1 + CROP_SCALE)
    y0, y1 = cy - s, cy + s * (1 + 2 * CROP_SCALE)
    m = cv2.getAffineTransform(np.float32([[x0, y0], [x1, y0], [x0, y1]]), np.float32([[0, 0], [224, 0], [0, 224]]))
    face = cv2.warpAffine(gray, m, (224, 224), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=110)
    return face[56:168, 56:168]


def _run(audio_feat, faces) -> List[float]:
    """Per video frame: the model's 'this face talks' score (a logit; > 0 means talking)."""
    import numpy as np
    n = min(len(faces), len(audio_feat) // 4)
    if n < FPS // 2:
        return [0.0] * len(faces)
    sess = _model()
    runs = []
    for d in CHUNKS:
        out: List[float] = []
        for i in range(0, n, d * FPS):
            j = min(n, i + d * FPS)
            if j - i < 5 and out:
                out.extend([out[-1]] * (j - i))
                continue
            a = audio_feat[i * 4:j * 4][None].astype(np.float32)
            v = np.asarray(faces[i:j], dtype=np.float32)[None]
            out.extend(sess.run(None, {"audio": a, "video": v})[0].tolist()[: j - i])
        runs.append(out[:n])
    score = np.mean(np.array(runs), axis=0).tolist()
    return score + [score[-1]] * (len(faces) - n)


def _median(xs):
    s = sorted(xs)
    return s[len(s) // 2]


def _read_crops(source, t0: float, dur: float, f0: int, group, times, sw: int, sh: int, tries) -> None:
    """Face crops at 25 fps for the tracks of one stretch [t0, t0 + dur) (frame f0 is its first)."""
    import time
    import numpy as np
    gpu_failed = False
    cuda_failed = False
    for dec in tries:
        for tr in group:
            tr["crops"] = []
        from hwdec import scale as hw_scale
        cmd = ["ffmpeg", "-v", "error", *dec, "-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", source, "-an",
               "-vf", f"fps={FPS}," + hw_scale(dec, sw, sh, "gray"), "-f", "rawvideo", "-"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        fsize = sw * sh
        k = f0
        deadline = time.time() + max(120, dur * 10)
        try:
            while time.time() < deadline:
                buf = proc.stdout.read(fsize)
                if len(buf) < fsize:
                    break
                active = [tr for tr in group if tr["f0"] <= k < tr["f1"]]
                if active:
                    gray = np.frombuffer(buf, dtype=np.uint8).reshape(sh, sw)
                    for tr in active:
                        tr["crops"].append(_crop(gray, _box_at(tr["hits"], times, k / FPS), sw, sh))
                k += 1
        finally:
            proc.stdout.close()
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        if k > f0 and proc.returncode == 0:
            import hwdec
            if cuda_failed:
                hwdec.cuda_scale_failed(source)
            if gpu_failed:
                hwdec.gpu_failed(source)
            return
        log.warning(f"Light-ASD: ffmpeg with decoder options {dec or 'default'} failed, trying the next way")
        if "-hwaccel_output_format" in dec:
            cuda_failed = True
        else:
            gpu_failed = gpu_failed or "-hwaccel" in dec
    raise RuntimeError("ffmpeg не зміг прочитати кадри для визначення мовця")


def score_faces(source: str, start: float, end: float, faces: Dict[str, Any], people_of=None,
                width: int = 1920, timings: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """
    faces: from vertical_render.detect_faces (clip-relative times, fractions of the frame).
    Returns a copy where each face of the people Light-ASD scored carries, as its 6th value, the chance (0..1)
    that this person talks during that sample; other faces get -1 (unknown).
    people_of(shot_samples) -> people as vertical_render._people returns them.
    """
    import time
    import numpy as np
    import vertical_render as vr
    people_of = people_of or vr._people
    tm = timings if timings is not None else {}
    t_all = time.time()
    samples = [[float(t), [list(f) for f in fs]] for t, fs in faces.get("samples") or []]
    for _, fs in samples:
        for f in fs:
            while len(f) < 6:
                f.append(-1)
            f[5] = -1
    if not samples:
        return {**faces, "samples": samples, "speaker": "light-asd"}
    times = [t for t, _ in samples]
    dur = max(0.5, end - start)
    clean = []
    for t, fs in samples:
        good = [f for f in fs if f[4] >= 0.6]
        if good:
            big = max(f[2] * f[3] for f in good)
            good = [f for f in good if f[2] * f[3] >= 0.3 * big]
        clean.append((t, good))
    cuts = sorted(float(c) for c in faces.get("cuts") or [])
    bounds = [0.0] + [c for c in cuts if 0 < c < dur] + [dur + 1]

    # tracks: (first frame, last frame, hits with clip-sample indexes, list of sample indexes)
    tracks = []
    for s0, s1 in zip(bounds, bounds[1:]):
        idx = [i for i, t in enumerate(times) if s0 <= t < s1]
        if not idx:
            continue
        shot = [clean[i] for i in idx]
        people = people_of(shot)
        if len(people) < 2:  # only a shot with two or more people needs to know which one talks
            continue
        for p in people:
            hits = {idx[j]: f for j, f in p["hits"].items()}
            f0 = int(np.ceil(max(s0, times[min(hits)] - 0.2) * FPS))
            f1 = int(np.floor(min(s1, times[max(hits)] + 0.45, dur) * FPS))
            if f1 - f0 >= FPS // 2:
                tracks.append({"f0": f0, "f1": f1, "hits": hits, "idx": idx, "crops": []})
    if not tracks:
        return {**faces, "samples": samples, "speaker": "light-asd"}

    t0 = time.time()
    src_w, src_h = int(faces["w"]), int(faces["h"])
    try:
        from hwdec import decode_tries
        tries = decode_tries(source, gpu_scale=True)
    except ImportError:
        tries = [[]]
    # Only the stretches with two or more people are decoded, each just big enough for the faces in it
    # (the model sees 112 px crops: a face of ~120 px is plenty).
    spans: List[List[Any]] = []
    for tr in sorted(tracks, key=lambda tr: tr["f0"]):
        if spans and tr["f0"] <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], tr["f1"])
            spans[-1][2].append(tr)
        else:
            spans.append([tr["f0"], tr["f1"], [tr]])
    for f0, f1, group in spans:
        face_h = min(_median([f[3] for f in tr["hits"].values()]) for tr in group)
        need = int(FACE_PX * src_w / max(1e-3, face_h * src_h))
        sw = max(320, min(width, src_w, (need + 31) // 32 * 32))
        sh = int(round(src_h * sw / src_w / 2)) * 2
        _read_crops(source, start + f0 / FPS, (f1 - f0) / FPS, f0, group, times, sw, sh, tries)
    tm["frames"] = time.time() - t0

    t0 = time.time()
    feat = mfcc(_audio(source, start, dur))
    tm["audio"] = time.time() - t0

    t0 = time.time()
    for tr in tracks:
        if not tr["crops"]:
            continue
        f0 = tr["f0"]
        a = feat[f0 * 4:(f0 + len(tr["crops"])) * 4]
        score = _run(a, tr["crops"])
        prob = 1 / (1 + np.exp(-np.array(score)))
        tr["prob"] = prob
        for i in tr["idx"]:
            if i not in tr["hits"]:
                continue
            lo = int(round(times[i] * FPS)) - f0
            window = prob[max(0, lo):max(0, lo) + max(1, FPS // 4)]
            if len(window):
                tr["hits"][i][5] = round(float(window.mean()), 3)
    tm["model"] = time.time() - t0
    tm["total"] = time.time() - t_all
    return {**faces, "samples": samples, "speaker": "light-asd"}
