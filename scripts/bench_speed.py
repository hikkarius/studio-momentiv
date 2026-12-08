"""
Заміри швидкості на справжніх відео: пошук облич і збирання 9:16 для кліпу на 20 с, з відеокартою
(як у Артура: декодування на GPU + NVENC) і без неї (як у друга з GTX 1650: AV1 не декодується, NVENC вимкнено).
Нічого не пише в web_output і базу, вихідні файли лише читає.
  python scripts/bench_speed.py ВІДЕО [ВІДЕО ...] [--start 600] [--len 20] [--cpu-only] [--fx] [--style neon]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import hwdec  # noqa: E402
import utils  # noqa: E402
import vertical_render as vr  # noqa: E402


def codec(path: str) -> str:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                          "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30)
    return out.stdout.strip()


FX_ALL = {"hdr": {"on": True, "sharp": 50}, "vig": {"on": True, "power": 45, "size": 60}, "grain": {"on": True, "power": 25}}


def bench(video: str, start: float, length: float, gpu: bool, fx: bool = False, style: str = "hl") -> None:
    hwdec.HWDEC["on"] = gpu
    s, e = start, start + length
    w, h = vr.probe_size(video)
    label = "GPU" if gpu else "CPU"
    t = time.perf_counter()
    faces = vr.detect_faces(video, s, e)
    t_faces = time.perf_counter() - t
    layout = vr.plan_layout(faces, "auto", length)
    words = [{"word": x, "start": i * 0.4, "end": i * 0.4 + 0.35, "key": i % 4 == 0} for i, x in enumerate(("Привіт друзі це тест " * 15).split())]
    ass = vr.build_ass(words, length, style, None)
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "o.mp4"
        t = time.perf_counter()
        vr.render_vertical(video, s, e, str(out), layout, ass, has_nvenc=gpu, fx=FX_ALL if fx else None)
        t_render = time.perf_counter() - t
    print(f"{label} | {style:4s}{' +HDR+віньєтка+зерно' if fx else '':21s} | {codec(video):4s} {w}x{h} | обличчя {t_faces:6.1f} с | 9:16 {t_render:6.1f} с | "
          f"разом {t_faces + t_render:6.1f} с на {length:.0f} с кліпу | {Path(video).name[:40]}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--start", type=float, default=600.0)
    ap.add_argument("--len", type=float, default=20.0)
    ap.add_argument("--cpu-only", action="store_true", help="лише без відеокарти")
    ap.add_argument("--fx", action="store_true", help="з ефектами «Унікалізація»: HDR 50, віньєтка, зерно")
    ap.add_argument("--style", default="hl", help="стиль субтитрів (hl, neon, ...)")
    a = ap.parse_args()
    if hasattr(utils, "_ensure_ffmpeg_on_path"):
        utils._ensure_ffmpeg_on_path()
    for v in a.videos:
        for gpu in ([False] if a.cpu_only else [True, False]):
            bench(v, a.start, a.len, gpu, a.fx, a.style)


if __name__ == "__main__":
    main()
