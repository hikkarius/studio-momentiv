"""frontend/news/news.json, the «Що нового» window: every release is there, in order, with its pictures."""
import json
import re

from backend.app_update import ROOT, _parse, read_version

NEWS = ROOT / "frontend" / "news"
NOTES = json.loads((NEWS / "news.json").read_text(encoding="utf-8"))


def test_the_current_version_is_described():
    version = read_version()["version"]
    assert version in [v["version"] for v in NOTES], f"describe {version} in frontend/news/news.json: people read it in the studio"


def test_newest_first():
    numbers = [_parse(v["version"]) for v in NOTES]
    assert numbers == sorted(set(numbers), reverse=True)


def test_every_item_is_complete():
    for v in NOTES:
        assert v["title"] and v["items"] and re.fullmatch(r"\d{1,2} [а-яіїє]+ \d{4}", v["date"]), v["version"]
        for it in v["items"]:
            assert it["kind"] in ("new", "better", "fixed") and it["title"] and it["text"], (v["version"], it)
            assert set(it) <= {"kind", "title", "text", "steps", "note", "img", "guide"}, (v["version"], it)
            if "img" in it:
                assert (NEWS / it["img"]).is_file(), it["img"]
            for part in it.get("guide", []):
                assert part["title"] and part["text"] and set(part) <= {"title", "text", "img"}, part
                assert "img" not in part or (NEWS / part["img"]).is_file(), part


def test_no_license_words():
    assert not re.search(r"ліценз|licen[sc]e|CONTRIBUTING|COMMERCIAL", (NEWS / "news.json").read_text(encoding="utf-8"), re.I)


def test_the_server_gives_the_notes():
    from fastapi.testclient import TestClient
    from backend import server
    r = TestClient(server.app, base_url="http://127.0.0.1:8000").get("/news/news.json")
    assert r.status_code == 200 and r.json() == NOTES and r.headers["cache-control"] == "no-cache"
