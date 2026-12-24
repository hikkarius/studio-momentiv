"""Does the author keep the bounds chosen by «Точніші межі для інтерв'ю» (bounds_refine.py)? Only reads the database.

For every clip the strong model was asked about: did the author take it, and for each edge the model moved, is it still
where the model put it, back where it was, or somewhere else.

usage: python scripts/bounds_stats.py [studio_data.db]
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

NEAR_SEC = 0.5  # an edge this close was not really moved
TAKEN = ("keep", "done")


def collect(clips: list[dict]) -> dict:
    asked = [c for c in clips if c["refined"].get("now")]
    videos = {c["project_id"] for c in asked}
    r: dict = {"videos": len(videos), "asked": len(asked), "failed": sum(bool(c["refined"].get("failed")) for c in clips),
               "failed_videos": len({c["project_id"] for c in clips if c["refined"].get("failed")}),
               "taken": {}, "edges": {"accepted": 0, "back": 0, "elsewhere": 0}, "closer": {"now": 0, "was": 0, "same": 0}}
    marked = [c for c in clips if c["project_id"] in videos and c["review_status"] and not c["kind"]]
    for name, group in (("refined", [c for c in marked if c["refined"].get("now")]),
                        ("other", [c for c in marked if not c["refined"].get("now")])):
        r["taken"][name] = [sum(c["review_status"] in TAKEN for c in group), len(group)]
    for c in asked:
        if c["review_status"] not in TAKEN:
            continue
        for was, now, final in zip(c["refined"]["was"], c["refined"]["now"], (c["start_sec"], c["end_sec"])):
            if abs(was - now) <= NEAR_SEC:
                continue  # the model left this edge alone
            r["edges"]["accepted" if abs(final - now) <= NEAR_SEC else "back" if abs(final - was) <= NEAR_SEC else "elsewhere"] += 1
            a, b = abs(final - now), abs(final - was)
            r["closer"]["now" if a < b else "was" if b < a else "same"] += 1
    return r


def load(path: Path) -> list[dict]:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT project_id, start_sec, end_sec, review_status, refined, kind FROM candidate_clips").fetchall()
    finally:
        conn.close()
    return [{**dict(x), "refined": json.loads(x["refined"] or "{}")} for x in rows]


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "studio_data.db"
    r = collect(load(path))
    print(f"Відео з уточненням: {r['videos']}, кліпів: {r['asked']}; без відповіді моделі: {r['failed_videos']} відео, {r['failed']} кліпів")
    print("Взято з позначених: уточнені {}/{}, решта тих самих відео {}/{}".format(*r["taken"]["refined"], *r["taken"]["other"]))
    print("Межі, які пересунула модель, у взятих кліпах: лишив {accepted}, повернув {back}, поставив інакше {elsewhere}".format(**r["edges"]))
    print("Твоя межа ближча до: нової {now}, старої {was}, однаково {same}".format(**r["closer"]))


if __name__ == "__main__":
    main()
