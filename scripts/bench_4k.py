"""
Заміри швидкості на одному відео: пошук облич, збирання 9:16 (з субтитрами / «Чисті відео»).
Нічого не пише в web_output і базу: усе в тимчасовій папці.

  python scripts/bench_4k.py ВІДЕО [--start 10] [--len 30] [--nvenc]
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import hwdec  # noqa: E402
except ImportError:  # an older studio, for the «before» numbers
    hwdec = None
import utils  # noqa: E402  (puts the bundled ffmpeg on PATH)
import vertical_render as vr  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--start", type=float, default=10.0)
    ap.add_argument("--len", type=float, default=30.0)
    ap.add_argument("--nvenc", action="store_true", help="кодувати на відеокарті NVIDIA")
    ap.add_argument("--hwdec", action="store_true", help="декодувати джерело на відеокарті (-hwaccel auto)")
    ap.add_argument("--only", default="", help="faces (лише пошук облич)")
    a = ap.parse_args()
    if hasattr(utils, "_ensure_ffmpeg_on_path"):
        utils._ensure_ffmpeg_on_path()
    if hwdec:
        hwdec.HWDEC["on"] = a.hwdec
    s, e = a.start, a.start + a.len
    print(f"відео: {Path(a.video).name}  {vr.probe_size(a.video)}  кліп {a.len:.0f} с  "
          f"кодування: {'NVENC' if a.nvenc else 'CPU'}, декодування: {'GPU' if a.hwdec else 'CPU'}")
    t = time.perf_counter()
    faces = vr.detect_faces(a.video, s, e)
    print(f"пошук облич: {time.perf_counter() - t:6.1f} с  (кадрів {len(faces['samples'])}, склейок {len(faces['cuts'])})")
    if a.only == "faces":
        return
    layout = vr.plan_layout(faces, "auto", a.len)
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, w in enumerate(("Привіт друзі це тест швидкості " * 20).split())]
    ass = vr.build_ass(words, a.len, vr.DEFAULT_STYLE, None, hook="Заголовок для тесту", hook_sec=3.0)
    with tempfile.TemporaryDirectory() as d:
        for name, sub in (("з субтитрами", ass), ("чисте", None)):
            t = time.perf_counter()
            vr.render_vertical(a.video, s, e, str(Path(d) / f"{name}.mp4"), layout, sub, has_nvenc=a.nvenc)
            print(f"9:16 {name} ({layout.kind}): {time.perf_counter() - t:6.1f} с")
        t = time.perf_counter()
        vr.render_vertical(a.video, s, e, str(Path(d) / "cuts.mp4"), layout, ass, has_nvenc=a.nvenc,
                           cuts_rel=[(5.0, 5.6), (12.0, 12.8), (20.0, 20.5)])
        print(f"9:16 з вирізаними паузами: {time.perf_counter() - t:6.1f} с")


if __name__ == "__main__":
    main()
