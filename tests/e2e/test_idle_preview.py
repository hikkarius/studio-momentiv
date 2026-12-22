"""
tests/e2e/test_idle_preview.py — a paused 9:16 preview rests: it is redrawn a few times a second, not on every frame of
the screen (with the effects on that kept the GPU busy all the time), and answers at once when the user touches something.
A playing one is redrawn once for each new picture of the video, however fast the screen is.
"""
from .test_step2_layout import open_step2

COUNT = """async (ms) => {
  const g = document.getElementById("vxCanvas").getContext("2d"), real = g.drawImage;
  let n = 0;
  g.drawImage = function (...a) { n++; return real.apply(this, a); };
  await new Promise((r) => setTimeout(r, ms));
  g.drawImage = real;
  return n;
}"""


def test_a_paused_preview_rests_and_wakes_up(page, studio, project):
    open_step2(page, studio)
    page.wait_for_timeout(1500)  # the last click is over a second old
    idle = page.evaluate(COUNT, 1000)
    assert 1 <= idle <= 16, idle  # up to 5 redraws, each one to three pictures
    page.evaluate("window.dispatchEvent(new Event('x')); document.dispatchEvent(new Event('input'))")
    awake = page.evaluate(COUNT, 800)
    assert awake > idle * 1.5, (idle, awake)
    assert not page.errors


PLAY = """async (ms) => {
  const v = document.getElementById("edVideo"), g = document.getElementById("vxCanvas").getContext("2d"), real = g.drawImage;
  let raf = 0, frames = 0, draws = 0, last = -1, on = true;
  const tick = () => { raf++; if (on) requestAnimationFrame(tick); };
  const seen = () => { frames++; if (on) v.requestVideoFrameCallback(seen); };
  const from = performance.now();
  g.drawImage = function (...a) { const n = raf; if (n !== last) { last = n; draws++; } return real.apply(this, a); };
  requestAnimationFrame(tick); v.requestVideoFrameCallback(seen);
  await new Promise((r) => setTimeout(r, ms));
  on = false; g.drawImage = real;
  return { raf, frames, draws, ms: performance.now() - from, paused: v.paused };
}"""


def test_a_playing_preview_is_drawn_once_per_video_frame(page, studio, project):
    open_step2(page, studio)
    # the test video has about 10 pictures a second, the screen 60
    page.evaluate("async () => { const v = document.getElementById('edVideo'); v.muted = true; await v.play(); }")
    page.wait_for_timeout(1500)
    n = page.evaluate(PLAY, 1500)
    assert not n["paused"] and n["frames"] >= 8, n
    assert n["frames"] - 2 <= n["draws"] <= n["frames"] + n["ms"] / 100 + 2, n
    assert n["draws"] < n["raf"] * 0.7, n
    page.evaluate("document.dispatchEvent(new Event('input'))")
    awake = page.evaluate(PLAY, 800)
    assert awake["draws"] > awake["raf"] * 0.8, awake  # a change shows on every screen frame
    assert not page.errors
