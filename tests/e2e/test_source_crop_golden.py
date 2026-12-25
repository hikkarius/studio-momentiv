"""
tests/e2e/test_source_crop_golden.py — «Обрізка джерела»: the phone preview and the rendered clip show the same part of the picture.

The video has a red and a blue box and a green strip along the bottom. The clip is trimmed (the strip and a bit of the sides go);
the test compares where the boxes sit on the preview and on the real 9:16 file, and that the strip is on neither.
"""
import io
import subprocess
from pathlib import Path

import pytest

from backend import db
from tests.e2e.conftest import VIDEO_SEC
from tests.e2e import test_preview_render_golden as golden
from tests.e2e.test_preview_render_golden import AT, CLIP_END, CLIP_START, _render_frame

Image = pytest.importorskip("PIL.Image")

PID = "e2e_crop_golden"
TITLE = "Обрізка золотий"
CROP = [0.1, 0.0, 0.8, 0.8]


@pytest.fixture(scope="module", params=["1280x720", "1080x1524"])  # a vertical source is trimmed the same way
def clip(studio, request):
    pid, title = f"{PID}_{request.param}", f"{TITLE} {request.param}"  # an own id: rendered files are kept per project
    video = Path(studio["video"]).with_name(f"boxes_{request.param}.mp4")
    if not video.exists():
        vf = ("drawbox=x=iw*0.15:y=ih*0.15:w=iw*0.2:h=ih*0.2:color=0xff0000:t=fill,"
              "drawbox=x=iw*0.65:y=ih*0.35:w=iw*0.2:h=ih*0.2:color=0x0000ff:t=fill,"
              "drawbox=x=0:y=ih*0.82:w=iw:h=ih*0.18:color=0x00ff00:t=fill")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x808080:size={request.param}:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=300", "-t", str(VIDEO_SEC), "-vf", vf,
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "32k", str(video)],
                       check=True, timeout=120)
    if db.get_project(pid):
        db.delete_project(pid)
    db.create_project(pid, title, str(video), VIDEO_SEC)
    db.save_candidate_clips(pid, [{"start": CLIP_START, "end": CLIP_END, "score": 90, "title": "Кадр", "reason": "", "caption": "",
                                   "hashtags": []}])
    db.update_project_status(pid, "ready")
    idx = db.get_candidate_clips(pid)[0]["clip_index"]
    db.update_clip_fields(pid, idx, review_status="keep",
                          vertical_opts={"style": "none", "frame": "blur", "crop": CROP})
    yield pid, title, idx
    db.delete_project(pid)


def _centroid(img, rgb_test):
    w, h = img.size
    px = img.load()
    xs = ys = n = 0
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            if rgb_test(px[x, y]):
                xs, ys, n = xs + x, ys + y, n + 1
    return (xs / n / w, ys / n / h, n) if n else None


RED = lambda p: p[0] > 170 and p[1] < 90 and p[2] < 90  # noqa: E731
BLUE = lambda p: p[2] > 170 and p[0] < 90 and p[1] < 90  # noqa: E731
GREEN = lambda p: p[1] > 170 and p[0] < 90 and p[2] < 90  # noqa: E731


def test_trimmed_preview_matches_the_render(page, studio, clip, monkeypatch):
    pid, title, idx = clip
    monkeypatch.setattr(golden, "PID", pid)  # the render helper of the text test works on its own project id
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text=title).click()
    page.locator("#editor").wait_for(state="visible")
    page.wait_for_function("Editor.state().words > 0")
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    page.keyboard.press("f")
    page.wait_for_function("document.querySelector('.vx-screen').classList.contains('fs')")
    page.add_style_tag(content="#vxSafe,#vxSafeNote,#vxGuides,#vxFsBtn,#vxBigPlay,#vxBusy,#vxTSel,#vxPart,#vxMusicBadge"
                               ",.vx-sel,#vxFitBox{display:none!important} #vxPhone{outline:none!important;box-shadow:none!important;border-radius:0!important}")
    page.evaluate(f"""async () => {{
        const v = document.getElementById('edVideo');
        v.pause();
        v.currentTime = {CLIP_START + AT};
        await new Promise((r) => v.addEventListener('seeked', r, {{ once: true }}));
    }}""")
    page.wait_for_timeout(600)
    shot = Image.open(io.BytesIO(page.locator("#vxPhone").screenshot())).convert("RGB")
    out = _render_frame(page, studio, idx, shot.size)
    for name, test in (("red", RED), ("blue", BLUE)):
        a, b = _centroid(shot, test), _centroid(out, test)
        assert a and b, f"{name} box missing: preview {a}, render {b}"
        assert abs(a[0] - b[0]) < 0.02 and abs(a[1] - b[1]) < 0.02, f"{name}: preview {a[:2]}, render {b[:2]}"
        assert abs(a[2] - b[2]) / b[2] < 0.12, f"{name} size: preview {a[2]}, render {b[2]}"
    assert _centroid(shot, GREEN) is None and _centroid(out, GREEN) is None  # the strip is trimmed everywhere
