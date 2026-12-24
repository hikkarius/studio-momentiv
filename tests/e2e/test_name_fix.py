"""tests/e2e/test_name_fix.py — «Виправити імʼя в усьому відео» in the word menu: list with ticks, fix, Ctrl+Z, step 2."""
import pytest

import subtitles_generator
import transcription
from backend import db, server
from tests.e2e.test_ui import open_editor

HEARD = {70: "Підняков.", 80: "Пєдняков", 90: "Біднякову", 150: "Підняков", 72: "Бєдний"}


@pytest.fixture
def names_video(studio, project, tmp_path, monkeypatch):
    """The test video with a real transcript file (the shared fixture answers with fixed words)."""
    monkeypatch.setattr(transcription, "transcript_cache_dir", lambda: tmp_path / "cache")
    _, words, _ = server.load_transcript_cache("")
    source = db.get_project(project)["source_path"]
    words = [{**w, "word": HEARD.get(i, w["word"])} for i, w in enumerate(words)]
    transcription.save_transcript_cache(source, [], words, "uk")
    monkeypatch.setattr(server, "load_transcript_cache", transcription.load_transcript_cache)
    monkeypatch.setattr(subtitles_generator, "load_transcript_cache", transcription.load_transcript_cache)
    return source


def heard_now(source):
    words = transcription.load_transcript_cache(source)[1]
    return [words[i]["word"] for i in (70, 80, 90, 150)]


def test_fix_name_everywhere_and_undo(page, studio, names_video):
    open_editor(page, studio)
    page.locator("#edWords .ed-w", has_text="Підняков.").first.click()
    page.click("#edPop [data-p=name]")
    assert page.input_value("#edNameIn") == "Підняков"
    assert page.locator("#edPop [type=submit]").is_disabled()
    page.fill("#edNameIn", "Бєдняков")
    page.keyboard.press("Enter")  # right after typing: only shows the list
    page.wait_for_selector("#edNameList label")
    rows = [" ".join(x.split()) for x in page.locator("#edNameList label").all_inner_texts()]
    assert rows[0] == "Підняков → Бєдняков ×2" and set(rows[1:3]) == {"Пєдняков → Бєдняков", "Біднякову → Бєднякову"}
    assert heard_now(names_video)[0] == "Підняков."
    page.locator("#edNameList label", has_text="Пєдняков").locator("input").uncheck()
    assert page.inner_text("#edPop [type=submit]") == "Виправити всюди (3)"
    page.click("#edPop [type=submit]")
    page.locator("#edWords .ed-w", has_text="Бєдняков.").first.wait_for()
    assert page.locator("#edPop").count() == 0
    assert heard_now(names_video) == ["Бєдняков.", "Пєдняков", "Бєднякову", "Бєдняков"]

    page.locator("body").press("Control+z")
    page.locator("#edWords .ed-w", has_text="Підняков.").first.wait_for()
    assert heard_now(names_video)[0] == "Підняков."
    page.locator("body").press("Control+y")
    page.locator("#edWords .ed-w", has_text="Бєдняков.").first.wait_for()

    page.click('[data-m=vx]')
    page.locator("#vxWords", has_text="Бєдняков").wait_for(state="attached")


def test_escape_closes_and_changes_nothing(page, studio, names_video):
    open_editor(page, studio)
    page.locator("#edWords .ed-w", has_text="Підняков.").first.click()
    page.click("#edPop [data-p=name]")
    page.fill("#edNameIn", "Бєдняков")
    page.wait_for_selector("#edNameList label")
    page.keyboard.press("Escape")
    assert page.locator("#edPop").count() == 0
    assert heard_now(names_video)[0] == "Підняков."
