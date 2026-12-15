"""dropShift (frontend/js/vx/seconds.js): picking a person drops the old sideways shift of the hand-made frame."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
SRC = (Path(__file__).resolve().parent.parent / "frontend" / "js" / "vx" / "seconds.js").read_text(encoding="utf-8")


def drop_shift(frames, t0, t1, who):
    m = re.search(r"function dropShift\(t0, t1, who\) \{.*?\n  \}\n", SRC, re.S)
    assert m, "dropShift is gone from seconds.js"
    js = ("const FR = %s; const secFrames = () => JSON.parse(JSON.stringify(FR));\n%s\n"
          "console.log(JSON.stringify(dropShift(%s, %s, %s) ?? null));" % (json.dumps(frames), m.group(0), t0, t1, json.dumps(who)))
    out = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30, check=True).stdout
    return json.loads(out)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
FRAME = {"t0": 4.4, "t1": 30.21, "halves": {"one": [-0.306, 0.0769, 1]}}


def test_picking_a_person_zeroes_the_sideways_shift_only():
    assert drop_shift([FRAME], 4.4, 13.2, "p1") == [{"t0": 4.4, "t1": 30.21, "halves": {"one": [0, 0.0769, 1]}}]


def test_a_frame_with_nothing_left_is_removed():
    f = {"t0": 0, "t1": 5, "halves": {"one": [-0.3, 0, 1]}}
    assert drop_shift([f], 0, 5, "left") == []


def test_swap_and_other_stretches_change_nothing():
    assert drop_shift([FRAME], 4.4, 13.2, "swap") is None
    assert drop_shift([FRAME], 31, 40, "p1") is None
