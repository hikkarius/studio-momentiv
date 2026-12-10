"""Real Gemini comparison of search variants on the author's published clips (the reference).

For every reference video (studio_cmp.json from the clip research + its transcript in --cache) runs the
search the way the studio does it (Gemini → sentence bounds → overlaps → optional merge → ranking) once
per variant and counts, against the author's own clips:

  found    — a studio clip covers at least half of the author's clip;
  top10    — that clip is among the 10 best by score (what the author looks at first);
  start/end ±2 s / ±5 s — how close the bounds of that clip are to the author's;
  adjacent — studio clips that follow the previous one with less than 2 s between them.

Needs GEMINI_API_KEY (.env). Writes nothing into the studio data; the report goes to --out.
--raw keeps Gemini's answers per video, so variants that differ only after Gemini compare the same clips.

usage: python scripts/search_compare.py --reference studio_cmp.json --cache <folder with transcripts>
                                        [--variants c25,c40,c40+merge] [--raw <folder>] [--out report.json]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clip_refiner import _clean_words, clip_text, refine_clips  # noqa: E402

MIN_LEN, MAX_LEN = 15, 60
# per: «Авто» = one clip per N seconds of video; merge: join clips of one thought (clips.merge_adjacent)
VARIANTS = {
    "c25": {"per": 25}, "c40": {"per": 40},
    "c25+merge": {"per": 25, "merge": True}, "c40+merge": {"per": 40, "merge": True},
    "c40+merge+rerank": {"per": 40, "merge": True, "rerank": True},
}
RAW_DIR: Path | None = None
RERANK_MODELS: list[str] = []


def load_transcripts(cache: Path) -> list[dict]:
    out = []
    for f in sorted(cache.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("segments") and d.get("words"):
            out.append(d)
    return out


def _norm(w: str) -> str:
    return re.sub(r"[^\w]+", "", w.lower().replace("ё", "е"))


def reference_transcript(r: dict, cleaned: list) -> tuple | None:
    """The transcript whose words at the author's start (u0) are the first words of his clip."""
    want = [w for w in (_norm(x) for x in (r.get("u_first") or "").split()[:10]) if w]
    if len(want) < 4:
        return None
    best, score = None, 0.0
    for d, words in cleaned:
        near = {_norm(w["word"]) for w in words if r["u0"] - 4 <= w["start"] <= r["u0"] + 10}
        hit = sum(w in near for w in want) / len(want)
        if hit > score:
            best, score = (d, words), hit
    return best if score >= 0.6 else None


def search(d: dict, v: dict) -> list[dict]:
    from ai_selector import analyze_and_find_clips, rerank_clips
    words = _clean_words(d["words"])
    dur = words[-1]["end"]
    segments = [{"start": float(s["start"]), "end": float(s["end"]), "text": s["text"]} for s in d["segments"]]
    count = max(5, min(100, round(dur / v["per"])))
    request = min(100, math.ceil(count * 1.5))
    target = max(MIN_LEN + 3, min(45.0, dur * 0.8 / max(1, count)))
    cache = RAW_DIR / f"{d['_name']}-per{v['per']}.json" if RAW_DIR else None
    if cache and cache.exists():
        raw = json.loads(cache.read_text(encoding="utf-8"))
    else:
        raw = analyze_and_find_clips(segments=segments, count=request, min_len=MIN_LEN, max_len=MAX_LEN,
                                     detected_lang="uk", target_len=target)
        if cache:
            cache.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    clips = refine_clips([dict(c) for c in raw], d["words"], dur, count, MIN_LEN, MAX_LEN, segments=d["segments"],
                         merge=bool(v.get("merge")))
    if v.get("rerank"):
        clips = [{**c, "full_text": clip_text(c, d["words"])} for c in clips]
        clips = rerank_clips(clips, detected_lang="uk", models=RERANK_MODELS or None)
    clips.sort(key=lambda c: c.get("score", 0), reverse=True)
    return clips


def score(rows: list[dict], clips: list[dict]) -> dict:
    by_time = sorted(clips, key=lambda c: c["start"])
    out = {"n": len(rows), "found": 0, "top10": 0, "s2": 0, "e2": 0, "s5": 0, "e5": 0, "clips": len(clips),
           "len_med": round(st.median([c["end"] - c["start"] for c in clips]), 1) if clips else 0,
           "adjacent": sum(1 for a, b in zip(by_time, by_time[1:]) if b["start"] - a["end"] < 2)}
    for r in rows:
        u0, u1 = r["u0"], r["u1"]
        best, cover = None, 0.0
        for i, c in enumerate(clips):
            ov = max(0.0, min(u1, c["end"]) - max(u0, c["start"])) / max(1.0, u1 - u0)
            if ov > cover:
                best, cover = (i, c), ov
        if not best or cover < 0.5:
            continue
        i, c = best
        out["found"] += 1
        out["top10"] += i < 10
        out["s2"] += abs(c["start"] - u0) <= 2
        out["e2"] += abs(c["end"] - u1) <= 2
        out["s5"] += abs(c["start"] - u0) <= 5
        out["e5"] += abs(c["end"] - u1) <= 5
    return out


def main() -> None:
    global RAW_DIR, RERANK_MODELS
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--variants", default="c25,c40,c40+merge")
    ap.add_argument("--out", default="search_compare.json")
    ap.add_argument("--raw", help="folder for Gemini answers (reused by the next variants and runs)")
    ap.add_argument("--rerank-models", help="comma list of Gemini models for the re-rank call")
    a = ap.parse_args()
    RERANK_MODELS = [m for m in (a.rerank_models or "").split(",") if m]
    if a.raw:
        RAW_DIR = Path(a.raw)
        RAW_DIR.mkdir(parents=True, exist_ok=True)

    ref = [r for r in json.loads(Path(a.reference).read_text(encoding="utf-8")) if r.get("u_first")]
    projs = sorted({r["proj"] for r in ref})
    cleaned = [(d, _clean_words(d["words"])) for d in load_transcripts(Path(a.cache))]
    by_video: dict[str, tuple[dict, list[dict]]] = {}
    for r in ref:
        found = reference_transcript(r, cleaned)
        if found:
            found[0]["_name"] = f"v{projs.index(r['proj'])}"
            by_video.setdefault(r["proj"], (found[0], []))[1].append(r)
    print(f"Відео з еталону з транскрипцією: {len(by_video)}, роликів автора: {sum(len(v[1]) for v in by_video.values())}")

    report: dict = {}
    for name in a.variants.split(","):
        for proj, (d, rows) in by_video.items():
            t0 = time.time()
            try:
                res = score(rows, search(d, VARIANTS[name]))
            except Exception as e:  # one failed video must not lose the others
                res = {"error": f"{type(e).__name__}: {e}"}
            res["sec"] = round(time.time() - t0)
            report.setdefault(name, {})[proj] = res
            print(f"{name:18} {proj[:30]:30} {res}", flush=True)
            Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n== Разом")
    for name, per in report.items():
        ok = [x for x in per.values() if "error" not in x]
        tot = {k: sum(x.get(k, 0) for x in ok) for k in ("n", "found", "top10", "s2", "e2", "s5", "e5", "clips", "adjacent")}
        lens = [x["len_med"] for x in ok]
        errs = len(per) - len(ok)
        print(f"{name:18} знайдено {tot['found']}/{tot['n']} | у топ-10 {tot['top10']} | старт ±2 {tot['s2']} ±5 {tot['s5']} | "
              f"кінець ±2 {tot['e2']} ±5 {tot['e5']} | кліпів {tot['clips']} | впритул {tot['adjacent']} | "
              f"медіана довжини {lens}" + (f" | помилок {errs}" if errs else ""))


if __name__ == "__main__":
    main()
