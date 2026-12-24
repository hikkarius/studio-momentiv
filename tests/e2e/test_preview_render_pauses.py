"""
tests/e2e/test_preview_render_pauses.py — a clip with cut-out pauses: the phone shows the same part of the picture as the file.

The video is a grey ramp from left to right, so the brightness in the middle of the 9:16 picture says where the crop stands.
"""
import subprocess
from pathlib import Path

import pytest

import vertical_render as vr
from backend import db
from tests.e2e.conftest import VIDEO_SEC

Image = pytest.importorskip("PIL.Image")

PID, TITLE = "e2e_frame_pauses", "Кадр без пауз"
START, END = 10.0, 22.0
CUTS = [[13.0, 14.5], [17.0, 18.2]]


def _faces(*_a, **_k):
    """Three shots of the talk; in the pauses the camera looks at somebody else."""
    x = lambda t: 0.75 if 3 <= t < 4.5 or 7 <= t < 8.2 else 0.3 if t < 6 else 0.6
    return {"w": 1280, "h": 720, "cuts": [], "samples": [[k / 4, [[x(k / 4), 0.4, 0.07, 0.18, 0.9, 0.5]]] for k in range(int((END - START) * 4))]}


def test_the_crop_is_the_same_on_the_phone_and_in_the_file(page, studio, monkeypatch, tmp_path):
    video = Path(studio["video"]).with_name("ramp.mp4")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:size=1280x720:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=300", "-vf", "format=gray,geq=lum='20+X/W*200',loop=-1:1,format=yuv420p", "-t", "30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "32k", str(video)], check=True, timeout=120)
    monkeypatch.setattr(vr, "detect_faces", _faces)
    db.create_project(PID, TITLE, str(video), VIDEO_SEC)
    try:
        db.save_candidate_clips(PID, [{"start": START, "end": END, "score": 90, "title": "Кадр", "reason": "", "caption": "", "hashtags": []}])
        db.update_project_status(PID, "ready")
        idx = db.get_candidate_clips(PID)[0]["clip_index"]
        db.update_clip_fields(PID, idx, review_status="keep", cuts=CUTS, vertical_opts={"frame": "auto", "style": "none"})

        page.goto(studio["url"] + "/")
        page.locator(".history-item-left", has_text=TITLE).click()
        page.click("#edMode button[data-m='vx']")
        page.wait_for_function("Vertical.state().layout", timeout=20000)

        base = f"{studio['url']}/api/projects/{PID}/clips/{idx}/vertical?subs=false"
        assert page.request.post(base, timeout=180000).ok
        made = tmp_path / "made.mp4"
        made.write_bytes(page.request.get(base, timeout=180000).body())

        phone, file = [], []
        for t in (1.0, 2.8, 4.8, 5.5, 6.7, 8.5, 11.0):  # seconds of the clip with its pauses; all of them are kept
            phone.append(page.evaluate("""async (at) => {
                const v = document.getElementById('edVideo');
                v.pause();
                v.currentTime = at;
                await new Promise((r) => v.addEventListener('seeked', r, { once: true }));
                await new Promise((r) => setTimeout(r, 300));
                const c = document.getElementById('vxCanvas');
                return c.getContext('2d').getImageData(c.width / 2, c.height / 2, 1, 1).data[1];
            }""", START + t))
            cut = t - sum(b - a for a, b in CUTS if b - START <= t)
            png = tmp_path / "f.png"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(made), "-ss", f"{cut:.3f}", "-frames:v", "1", str(png)], check=True, timeout=60)
            im = Image.open(png).convert("RGB")
            file.append(im.getpixel((im.width // 2, im.height // 2))[1])
        assert max(phone) - min(phone) > 40, phone  # the camera did move
        assert all(abs(a - b) <= 8 for a, b in zip(phone, file)), (phone, file)  # 8 of 200 levels = 4 % of the width
    finally:
        db.delete_project(PID)
