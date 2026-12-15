"""Right-button menu of a clip: «Розділити на 2/3 частини» and «Склеїти з наступним/попереднім»."""
from backend import db

from .conftest import PROJECT_ID
from .test_stories_ui import story, story_project  # noqa: F401  (fixture)
from .test_ui import open_editor, wait_for


def _clips():
    return db.get_candidate_clips(PROJECT_ID)


def test_split_story_in_three_and_glue_back_from_the_menu(page, studio, story_project):
    open_editor(page, studio)
    row = page.locator("#edList .ed-row", has_text="Історія з митницею")
    row.click(button="right")
    assert page.locator("#edSplit2").is_visible() and page.locator("#edSplit3").is_visible()
    assert page.locator("#edMergeNext").is_hidden() and page.locator("#edMergePrev").is_visible()  # the short clip is before it
    page.click("#edSplit3")
    assert wait_for(page, lambda: len(_clips()) == 4)
    parts = [c for c in _clips() if "Історія з митницею" in c["title"]]
    assert [c["title"].rsplit(" · ", 1)[1] for c in sorted(parts, key=lambda c: c["start_sec"])] == ["1/3", "2/3", "3/3"]
    assert (min(c["start_sec"] for c in parts), max(c["end_sec"] for c in parts)) == (20.0, 110.0)
    assert wait_for(page, lambda: page.locator("#edList .ed-row", has_text="Історія з митницею").count() == 3)

    # glue the middle part to the next one, then the result to the previous one
    mid = page.locator("#edList .ed-row", has_text="2/3")
    mid.click(button="right")
    page.click("#edMergeNext")
    assert wait_for(page, lambda: len(_clips()) == 3)
    page.locator("#edList .ed-row", has_text="1/3").click(button="right")
    page.click("#edMergeNext")
    assert wait_for(page, lambda: any(c["title"] == "Історія з митницею" and (c["start_sec"], c["end_sec"]) == (20.0, 110.0) for c in _clips()))
    assert not page.errors


def test_menu_hides_split_for_short_clips(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Короткий момент").click(button="right")
    assert page.locator("#edSplit2").is_hidden() and page.locator("#edSplit3").is_hidden()  # 17 s: no 15 + 15
    assert page.locator("#edMergeNext").is_visible()
