"""tests/e2e/test_mute_handles.py — the muted span of a word keeps its edges audible, and its handles on the track can be dragged."""
import re
import subprocess
import urllib.request

from backend import db

from .conftest import PROJECT_ID
from .test_ui import clip, open_editor, pop_click, wait_for


def _max_db(path, a, b):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", path,
                          "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True, timeout=60).stderr
    return float(re.search(r"max_volume: (-?[\d.]+|-inf) dB", out).group(1).replace("-inf", "-999"))


def test_mute_handles_drag_and_render(page, studio, project, tmp_path):
    open_editor(page, studio)
    pop_click(page, "#edMuteBar button[data-a='mown']")
    pos = page.evaluate("""() => { const t = document.getElementById('edTrack').getBoundingClientRect();
      for (const e of document.querySelectorAll('#edTrack .phr .w')) {
        const r = e.getBoundingClientRect(), n = parseInt(e.textContent.replace(/\D/g, ''), 10);
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        if (n >= 72 && n <= 84 && r.left > t.left + 40 && r.right < t.right - 40 && document.elementFromPoint(x, y) === e) return [x, y];
      }
      return null; }""")
    assert pos
    page.mouse.click(pos[0], pos[1])
    assert wait_for(page, lambda: len(clip(2)["mutes"]) == 1)
    a0, b0, kind = clip(2)["mutes"][0]
    assert kind == "own" and 0.1 <= b0 - a0 < 0.4 * 0.8  # only the middle of a 0.4 s word (not the whole word)
    page.click("#edOptsLive button[data-a='mown']")  # «✓ Готово»
    assert page.locator("#edTrack .mh").count() == 2
    # drag the left handle to the left by ~30 px
    box = page.locator("#edTrack .mh[data-s='0']").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 15, y, steps=4)
    page.mouse.move(x - 30, y, steps=4)
    page.mouse.up()
    assert wait_for(page, lambda: clip(2)["mutes"][0][0] < a0 - 0.01)
    a1, b1, _ = clip(2)["mutes"][0]
    assert abs(b1 - b0) < 1e-6 and a1 < a0
    assert not page.errors
    # render the 16:9 clip with the mute and check the audio around the span
    url = f"{studio['url']}/api/projects/{PROJECT_ID}/clips/2/download"
    dst = tmp_path / "c.mp4"
    with urllib.request.urlopen(url, timeout=120) as r, open(dst, "wb") as f:
        f.write(r.read())
    s = clip(2)["start_sec"]
    ra, rb = a1 - s, b1 - s
    assert _max_db(str(dst), ra + 0.03, rb - 0.03) < -60          # silent inside
    assert _max_db(str(dst), ra - 0.3, ra - 0.05) > -30          # audible just before
    assert _max_db(str(dst), rb + 0.05, rb + 0.3) > -30          # audible just after
