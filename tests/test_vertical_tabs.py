"""Step 2 tabs: every saved vertical setting belongs to exactly one tab (TAB_KEYS in frontend/js/vertical.js)."""
import json
import re
from pathlib import Path

import vertical_render as vr

ROOT = Path(vr.__file__).parent


def _tab_keys():
    js = (ROOT / "frontend" / "js" / "vertical.js").read_text(encoding="utf-8")
    block = js.split("const TAB_KEYS = {")[1].split("};")[0]
    out = {}
    for tab, keys in re.findall(r"(\w+): \[([^\]]*)\]", block):
        out[tab] = re.findall(r'"(\w+)"', keys)
    return out


def _saved_keys():
    """Every key the server keeps in vertical_opts (normalize_opts) or in a template."""
    src = (ROOT / "vertical_render.py").read_text(encoding="utf-8")
    norm = src.split("def normalize_opts")[1].split("\ndef ")[0]
    keys = set(re.findall(r'o\["(\w+)"\]', norm))
    tpl = src.split("def template_of")[1].split("\ndef ")[0]
    keys |= set(re.findall(r'"(\w+)"', tpl.split("for k in (")[1].split(")")[0]))
    return keys


def test_every_setting_has_exactly_one_tab():
    tabs = _tab_keys()
    assert set(tabs) == {"frame", "style", "hook", "fx", "music", "stage"}
    owners = {}
    for tab, keys in tabs.items():
        for k in keys:
            assert k not in owners, f"{k} belongs to both {owners.get(k)} and {tab}"
            owners[k] = tab
    missing = _saved_keys() - set(owners)
    assert not missing, f"saved settings with no tab: {sorted(missing)}"


def test_title_and_subtitle_keys_do_not_mix():
    tabs = _tab_keys()
    assert all(k.startswith("hook") for k in tabs["hook"]), json.dumps(tabs["hook"])
    assert not any(k.startswith("hook") for k in tabs["style"])
