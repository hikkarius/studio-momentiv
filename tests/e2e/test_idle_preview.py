"""
tests/e2e/test_idle_preview.py — a paused 9:16 preview rests: it is redrawn a few times a second, not on every frame of
the screen (with the effects on that kept the GPU busy all the time), and answers at once when the user touches something.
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
