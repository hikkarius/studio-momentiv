"""«Слова» → свої SRT: parsing, matching cues to words, edits (pure part of frontend/js/vx/srt.js, run in Node)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


def _run(expr: str):
    script = (
        "const fs=require('fs'),vm=require('vm');const sb={Math,Number,Object,String,Array,Map,Set,JSON};"
        "sb.window=sb;vm.createContext(sb);vm.runInContext(fs.readFileSync(%s,'utf8'),sb);const S=sb.SrtImport;"
        "process.stdout.write(JSON.stringify(%s));" % (json.dumps(str(ROOT / "frontend" / "js" / "vx" / "srt.js")), expr)
    )
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", timeout=30, check=True).stdout)


SRT = "﻿1\r\n00:00:00,000 --> 00:00:02,000\r\n<i>Це воно!</i>\r\n\r\n2\r\n00:00:02.500 --> 00:00:04,000\r\nдруга\nстрока\r\n"


def test_parse_handles_bom_crlf_tags_and_dot():
    cues = _run(f"S.parseSrt({json.dumps(SRT)})")
    assert [c["text"] for c in cues] == ["Це воно!", "друга строка"]
    assert cues[1]["start"] == 2.5 and cues[1]["end"] == 4


def test_parse_garbage_gives_nothing():
    assert _run("S.parseSrt('hello world')") == []


def test_offset_detects_video_time():
    assert _run("S.detectOffset([{start:100,end:103,text:'a'}], 100, 20)") == 100
    assert _run("S.detectOffset([{start:1,end:3,text:'a'}], 100, 20)") == 0


def test_spread_more_tokens_fewer_tokens():
    assert _run("S.spread(['a','b','c','d'], 2)") == ["a b", "c d"]
    assert _run("S.spread(['a','b'], 4)") == ["", "a", "", "b"]
    assert _run("S.spread(['a'], 3)") == ["", "a", ""]


def test_plan_and_apply_replace_text_by_time():
    words = [{"id": f"w{i}", "start": i * 0.5, "end": i * 0.5 + 0.4, "word": w, "orig": w} for i, w in enumerate(["це", "воно", "ну", "взагалі", "то"])]
    cues = [{"start": 0, "end": 1.0, "text": "Це воно!"}, {"start": 1.0, "end": 2.5, "text": "Ну, взагалі-то"}]
    res = _run(f"(()=>{{const w={json.dumps(words)},c={json.dumps(cues)};const p=S.plan(w,c,0);return {{p,e:S.applyTo({{}},w,p.next)}};}})()")
    assert res["p"]["next"] == {"w0": "Це", "w1": "воно!", "w2": "Ну,", "w3": "", "w4": "взагалі-то"}
    assert res["e"]["w3"]["w"] == "" and res["e"]["w0"]["w"] == "Це"


def test_apply_same_text_makes_no_edit_and_keeps_key():
    words = [{"id": "a", "start": 0, "end": 0.4, "word": "x", "orig": "x"}]
    res = _run(f"S.applyTo({{a:{{w:'y'}}}},{json.dumps(words)},{{a:'x'}})")
    assert res == {}
