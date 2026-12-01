"""Makes the built-in background tracks of «Музика» (assets/music/*.mp3 + tracks.json).

The tracks are synthesised here from scratch (sine and noise, no samples and no recordings), so they are original and
carry no third-party rights: free to use in TikTok, YouTube and anywhere else (CC0). Every track loops without a seam.
Run: python scripts/make_music.py   (needs numpy and ffmpeg)
"""
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 44100
OUT = Path(__file__).resolve().parent.parent / "assets" / "music"
rng = np.random.default_rng(7)


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def tone(freq: float, dur: float, kind: str = "sine", attack: float = 0.02, release: float = 0.3, decay: float = 0.0) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    if kind == "pad":  # detuned sines: a soft, slow chord voice
        y = sum(np.sin(2 * np.pi * freq * (1 + d) * t + p) for d, p in ((-0.004, 0), (0.0, 1.3), (0.004, 2.1)))
        y += 0.3 * np.sin(2 * np.pi * freq * 2 * t)
    elif kind == "keys":  # electric-piano-like: a bell on top of a sine
        y = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2 * t) * np.exp(-3 * t) + 0.12 * np.sin(2 * np.pi * freq * 4 * t) * np.exp(-8 * t)
    elif kind == "pluck":
        y = np.sin(2 * np.pi * freq * t) + 0.4 * np.sin(2 * np.pi * freq * 3 * t) * np.exp(-12 * t)
    else:
        y = np.sin(2 * np.pi * freq * t)
    env = np.minimum(1, t / max(attack, 1e-4)) * np.minimum(1, (dur - t) / max(release, 1e-4))
    if decay:
        env = env * np.exp(-decay * t)
    return y * env


def put(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(at * SR)
    n = min(len(sig), len(buf) - i)
    if n > 0:
        buf[i:i + n] += sig[:n] * gain
    if len(sig) > n > 0:  # the tail wraps to the start: a seamless loop
        m = len(sig) - n
        buf[:m] += sig[n:n + m] * gain


def kick(dur: float = 0.25) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    return np.sin(2 * np.pi * (45 * t + 60 * (1 - np.exp(-30 * t)) / 30)) * np.exp(-14 * t)


def hat(dur: float = 0.06) -> np.ndarray:
    n = int(dur * SR)
    x = rng.standard_normal(n)
    x = np.diff(x, prepend=0)
    return x * np.exp(-60 * np.arange(n) / SR)


def reverb(x: np.ndarray, seconds: float = 1.6, wet: float = 0.3) -> np.ndarray:
    """Circular convolution with decaying noise: adds room and keeps the loop seamless."""
    n = len(x)
    ir = np.zeros(n)
    k = int(seconds * SR)
    ir[:k] = rng.standard_normal(k) * np.exp(-4.5 * np.arange(k) / k)
    ir /= np.sqrt(np.sum(ir ** 2))
    y = np.fft.irfft(np.fft.rfft(x) * np.fft.rfft(ir), n)
    return x * (1 - wet) + y * wet


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    a = np.exp(-2 * np.pi * cutoff / SR)
    out = np.zeros_like(x)
    acc = 0.0
    for i, v in enumerate(x):  # one-pole; the second pass starts where the first ended: no click at the seam
        acc = (1 - a) * v + a * acc
        out[i] = acc
    return out


def finish(x: np.ndarray, peak: float = 0.89) -> np.ndarray:
    x = x - np.mean(x)
    return x / (np.max(np.abs(x)) + 1e-9) * peak


def chords(prog, bpm, bars_each, voice, octave=0, gain=0.25, spread=0.0):
    beat = 60 / bpm
    bar = 4 * beat
    total = bar * bars_each * len(prog)
    buf = np.zeros(int(total * SR))
    for i, ch in enumerate(prog):
        t0 = i * bars_each * bar
        for j, note in enumerate(ch):
            sig = tone(hz(note + 12 * octave), bar * bars_each + 0.5, voice, attack=0.8, release=1.2)
            put(buf, sig, t0 + j * spread, gain)
    return buf, bar * bars_each * len(prog)


def warm_wave():
    prog = [[48, 55, 64, 67], [45, 52, 60, 64], [41, 48, 57, 60], [43, 50, 59, 62]]
    buf, total = chords(prog * 2, 60, 2, "pad", gain=0.22, spread=0.15)
    return reverb(buf, 2.4, 0.35), total


def night_city():
    bpm = 78
    beat = 60 / bpm
    prog = [[50, 57, 60, 65], [46, 53, 57, 62], [43, 50, 53, 58], [45, 52, 55, 60]]  # Dm9, Bbmaj7, Gm7, A7-ish
    bar = 4 * beat
    total = bar * 2 * len(prog) * 2
    buf = np.zeros(int(total * SR))
    for rep in range(2):
        for i, ch in enumerate(prog):
            t0 = (rep * len(prog) + i) * 2 * bar
            for b in range(8):  # soft comping
                if b % 2 == 0:
                    for note in ch:
                        put(buf, tone(hz(note + 12), 1.6 * beat, "keys", decay=1.2, release=0.5), t0 + b * beat, 0.07)
            put(buf, tone(hz(ch[0] - 12), 2 * bar, "sine", attack=0.1, release=0.4), t0, 0.28)
    for b in range(int(total / beat)):
        if b % 4 in (0,):
            put(buf, kick(), b * beat, 0.5)
        if b % 4 == 2:
            put(buf, kick(), b * beat + beat * 0.5, 0.3)
        put(buf, hat(), b * beat + beat / 2, 0.06)
    buf = lowpass(lowpass(buf, 4200), 4200)
    return reverb(buf, 1.2, 0.2), total


def morning_coffee():
    bpm = 100
    beat = 60 / bpm
    prog = [[60, 64, 67, 72], [57, 60, 64, 69], [53, 57, 60, 65], [55, 59, 62, 67]]
    bar = 4 * beat
    total = bar * 2 * len(prog)
    buf = np.zeros(int(total * SR))
    for i, ch in enumerate(prog):
        t0 = i * 2 * bar
        for b in range(16):  # steady plucked arpeggio
            put(buf, tone(hz(ch[b % 4] + (12 if b % 8 > 3 else 0)), 0.9, "pluck", decay=3, release=0.2), t0 + b * beat / 2, 0.16)
        put(buf, tone(hz(ch[0] - 12), 2 * bar, "pad", attack=0.3, release=0.6), t0, 0.1)
    return reverb(buf, 1.4, 0.28), total


def tension():
    bpm = 90
    beat = 60 / bpm
    bar = 4 * beat
    total = bar * 8
    buf = np.zeros(int(total * SR))
    t = np.arange(len(buf)) / SR
    for f, g in ((hz(33), 0.35), (hz(40), 0.18), (hz(45), 0.12)):
        buf += g * np.sin(2 * np.pi * f * t + 0.3 * np.sin(2 * np.pi * (1 / total) * 2 * t))  # slow wobble, closes in a loop
    swell = 0.5 + 0.5 * np.sin(2 * np.pi * t / (bar * 2) - np.pi / 2)
    buf += 0.1 * swell * (np.sin(2 * np.pi * hz(57) * t) + np.sin(2 * np.pi * hz(58.2) * t))  # a dissonant pair
    for b in range(int(total / beat)):
        if b % 2 == 0:
            put(buf, kick(0.3), b * beat, 0.45)
            put(buf, kick(0.3), b * beat + 0.28, 0.25)
    return reverb(lowpass(buf, 3000), 1.8, 0.25), total


def open_space():
    prog = [[52, 59, 62, 69], [48, 55, 59, 64], [50, 57, 62, 66], [47, 54, 59, 63]]
    buf, total = chords(prog * 2, 56, 2, "pad", octave=0, gain=0.18, spread=0.3)
    t = np.arange(len(buf)) / SR
    shimmer = np.zeros_like(buf)
    for k, note in enumerate((76, 79, 83, 86, 81)):
        put(shimmer, tone(hz(note), 3.0, "sine", attack=1.0, release=1.5), (k * 9.7) % (total - 3), 0.05)
    return reverb(buf + shimmer, 3.0, 0.45), total


TRACKS = [
    ("warm-wave", "Тепла хвиля", "спокійний", warm_wave),
    ("night-city", "Нічне місто", "lo-fi", night_city),
    ("morning-coffee", "Ранкова кава", "легкий", morning_coffee),
    ("tension", "Напруга", "драматичний", tension),
    ("open-space", "Простір", "ембіент", open_space),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    meta = []
    for stem, name, mood, fn in TRACKS:
        x, total = fn()
        x = finish(x)
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "t.wav"
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes((x * 32767).astype("<i2").tobytes())
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ac", "2", "-b:a", "112k", "-metadata", f"title={name}",
                            "-metadata", "comment=CC0, generated by scripts/make_music.py", str(OUT / f"{stem}.mp3")], check=True, timeout=120)
        meta.append({"file": f"{stem}.mp3", "name": name, "mood": mood, "seconds": round(total), "license": "CC0"})
        print(stem, round(total, 1), "s")
    (OUT / "tracks.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
