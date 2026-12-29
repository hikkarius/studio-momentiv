"""Step 1, the check of Dec 29: Ctrl+Z after a split or in another video, keys over a card's menu, the title, card lengths, small windows."""
import shutil
from pathlib import Path

import pytest

from backend import db

from .conftest import PROJECT_ID
from .test_stories_ui import story, story_project  # noqa: F401  (fixture)
from .test_ui import open_editor, wait_for

OTHER = "e2e_other"
BEST = 2  # «Найкращий момент», 30–50 s: the clip that opens first


def _clip(index=BEST, project=PROJECT_ID):
    return next(c for c in db.get_candidate_clips(project) if c["clip_index"] == index)


def _hide_toast(page):
    page.evaluate("document.getElementById('edToast').classList.remove('on', 'act')")


@pytest.fixture
def two_projects(studio, project):
    if db.get_project(OTHER):
        db.delete_project(OTHER)
    copy = Path(studio["video"]).with_name("other.mp4")
    shutil.copy(studio["video"], copy)
    db.create_project(OTHER, "Друге відео", str(copy), 120.0)
    db.save_candidate_clips(OTHER, [{"start": 10.0 * i, "end": 10.0 * i + 9, "score": 90 - i, "title": f"Чужий {i}"} for i in range(1, 5)])
    db.update_project_status(OTHER, "ready")
    yield
    db.delete_project(OTHER)


def test_ctrl_z_never_touches_a_clip_of_another_video(page, studio, two_projects):
    open_editor(page, studio)
    page.keyboard.press("y")
    assert wait_for(page, lambda: _clip()["review_status"] == "keep")
    page.click("#edBack")
    db.update_clip_fields(OTHER, BEST, review_status="done")
    page.locator(".history-item-left", has_text="Друге відео").click()
    page.wait_for_function("Editor.projectId() === 'e2e_other' && Editor.state().words > 0")
    page.keyboard.press("Control+z")
    page.locator("#edToast", has_text="Нема що скасовувати").wait_for()
    assert _clip(project=OTHER)["review_status"] == "done"
    assert not page.errors


def test_ctrl_z_after_a_split_does_not_bring_the_old_edges_back(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Історія з митницею").click()
    page.click("#edActs")
    page.click("#edSplit2")
    page.locator("#edClipTitle", has_text="1/2").wait_for()
    first = min((c for c in db.get_candidate_clips(PROJECT_ID) if "1/2" in c["title"]), key=lambda c: c["start_sec"])
    end = first["end_sec"]
    page.evaluate("document.getElementById('edVideo').currentTime = 26")
    page.wait_for_timeout(200)
    page.keyboard.press("[")
    assert wait_for(page, lambda: _clip(first["clip_index"])["start_sec"] > 24)
    page.keyboard.press("Control+z")
    assert wait_for(page, lambda: _clip(first["clip_index"])["start_sec"] == 20.0)
    assert _clip(first["clip_index"])["end_sec"] == end  # not the end of the whole story
    page.keyboard.press("Control+z")  # now the split itself
    assert wait_for(page, lambda: len(db.get_candidate_clips(PROJECT_ID)) == 2 and story()["end_sec"] == 110.0)
    assert not page.errors


def test_edges_moved_just_before_a_split_are_split(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Історія з митницею").click()
    page.wait_for_function("Editor.state().words > 0 && Editor.state().start === 20")
    page.evaluate("document.getElementById('edVideo').currentTime = 30")
    page.wait_for_timeout(200)
    page.keyboard.press("[")
    page.click("#edActs")
    page.click("#edSplit2")
    assert wait_for(page, lambda: len(db.get_candidate_clips(PROJECT_ID)) == 3)
    page.wait_for_timeout(700)  # the moved edge used to be sent half a second later, over the new part
    parts = sorted((c for c in db.get_candidate_clips(PROJECT_ID) if "митницею" in c["title"]), key=lambda c: c["start_sec"])
    assert parts[0]["start_sec"] > 28 and parts[0]["end_sec"] <= parts[1]["start_sec"] + 0.01


def test_status_undo_is_seen_after_the_clips_were_reloaded(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Короткий момент").click()
    page.keyboard.press("y")
    short = next(c["clip_index"] for c in db.get_candidate_clips(PROJECT_ID) if c["title"] == "Короткий момент")
    assert wait_for(page, lambda: _clip(short)["review_status"] == "keep")
    page.locator("#edClipTitle", has_text="Історія").wait_for()
    page.click("#edActs")
    page.click("#edSplit2")
    page.locator("#edClipTitle", has_text="1/2").wait_for()
    page.keyboard.press("Control+z")
    page.wait_for_function("document.querySelector('#edCnt_new').textContent === '1'")
    page.keyboard.press("Control+z")
    page.wait_for_function("document.querySelector('#edCnt_new').textContent === '2'")
    assert page.locator("#edCnt_keep").inner_text() == "0"


def test_ctrl_z_undoes_the_story_view(page, studio, story_project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Історія з митницею").click()
    page.click('#edStoryView [data-v="parts"]')
    assert wait_for(page, lambda: story()["story_view"] == "parts")
    page.locator("#edMp4Parts").wait_for(state="visible")
    page.wait_for_timeout(200)
    page.keyboard.press("Control+z")
    assert wait_for(page, lambda: story()["story_view"] == "whole")
    page.keyboard.press("Control+y")
    assert wait_for(page, lambda: story()["story_view"] == "parts")
    assert not page.errors


def test_keys_over_the_menu_of_another_card_mark_that_card(page, studio, project):
    open_editor(page, studio)
    row = page.locator("#edList .ed-row", has_text="Третій момент")
    row.click(button="right")
    page.keyboard.press("y")
    page.locator("#edStatusMenu").wait_for(state="hidden")
    third = next(c["clip_index"] for c in db.get_candidate_clips(PROJECT_ID) if c["title"] == "Третій момент")
    assert wait_for(page, lambda: _clip(third)["review_status"] == "keep")
    assert not _clip()["review_status"]  # the open clip is as it was


def test_glue_list_stays_open_with_all_the_clips(page, studio, project):
    db.update_clip_fields(PROJECT_ID, 1, review_status="keep")
    open_editor(page, studio)
    page.click("#edActs")
    page.click("#edMergeAny")
    page.click("#edMergePick button[data-all]")
    page.wait_for_timeout(200)
    assert page.locator("#edMergePick").is_visible()
    assert page.locator("#edMergePick button[data-i]").count() == 3


def test_title_goes_to_its_own_clip_and_the_track_takes_the_keys(page, studio, project):
    open_editor(page, studio)
    page.click("#edClipTitle")
    page.keyboard.press("End")
    page.keyboard.type(" дня")
    box = page.locator("#edTrack").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.8)
    assert page.evaluate("document.activeElement.id") != "edClipTitle"
    assert wait_for(page, lambda: _clip()["title"] == "Найкращий момент дня")
    page.keyboard.press("s")
    page.locator("#edToast", has_text="Розрізано").wait_for()
    assert page.locator("#edClipTitle").inner_text() == "Найкращий момент дня"


def test_card_shows_the_length_without_the_pauses(page, studio, project):
    db.update_clip_fields(PROJECT_ID, BEST, cuts=[[35.0, 40.0]])
    open_editor(page, studio)
    dur = page.locator("#edList .ed-row", has_text="Найкращий момент").locator(".ed-dur")
    assert dur.inner_text() == "15 с"
    page.click("#edChipTempo")
    page.click("#edPopTempo button[data-a='all']")
    assert wait_for(page, lambda: dur.inner_text() == "20 с")


def test_pauses_of_another_card_leave_the_button_of_the_open_clip_alone(page, studio, project):
    open_editor(page, studio)
    page.locator("#edList .ed-row", has_text="Третій момент").click(button="right")
    page.click("#edMenuMore")
    page.click("#edMenuPauses")
    page.locator("#edToast.on").wait_for()
    assert page.locator("#edPauses").inner_text() != "Шукаю паузи…"
    assert page.locator("#edPauses").is_enabled()


def test_edges_go_back_when_they_were_not_saved(page, studio, project):
    open_editor(page, studio)
    page.route("**/trim", lambda r: r.fulfill(status=500, json={"detail": "збій"}))
    page.evaluate("document.getElementById('edVideo').currentTime = 34")
    page.wait_for_timeout(200)
    page.keyboard.press("[")
    assert page.evaluate("Editor.state().start") > 32
    page.wait_for_function("Editor.state().start === 30")
    _hide_toast(page)
    page.keyboard.press("Control+z")
    page.locator("#edToast", has_text="Нема що скасовувати").wait_for()


def test_a_video_that_does_not_open_says_so(page, studio, project):
    page.route("**/api/media**", lambda r: r.fulfill(status=404, body=""))
    page.goto(studio["url"] + "/")
    page.locator(".history-item-left", has_text="Тестовий подкаст").click()
    page.locator("#edChip", has_text="Відео не відкривається").wait_for()


@pytest.mark.parametrize("n,word", [(1, "1 кліп"), (3, "3 кліпи"), (5, "5 кліпів"), (21, "21 кліп")])
def test_the_number_of_clips_is_in_good_ukrainian(page, studio, project, n, word):
    db.save_candidate_clips(PROJECT_ID, [{"start": 5.0 * i, "end": 5.0 * i + 5, "score": 50, "title": f"К{i}"} for i in range(n)])
    open_editor(page, studio)
    assert page.locator("#edProjMeta").inner_text().endswith(f"· {word}")


@pytest.mark.parametrize("size", [(1366, 690), (1280, 600), (1093, 614), (1536, 730)])
def test_short_window_cuts_nothing_off(page, studio, project, size):
    open_editor(page, studio)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.wait_for_timeout(300)
    bad = page.evaluate("""() => {
      const rail = document.querySelector('.ed-rail').getBoundingClientRect(), out = [];
      document.querySelectorAll('.ed-rail button').forEach((b) => { const r = b.getBoundingClientRect(); if (b.offsetWidth && r.bottom > Math.min(rail.bottom, innerHeight) + 1) out.push(b.id || b.className); });
      const s = document.querySelector('.ed-stage').getBoundingClientRect(), t = document.querySelector('.ed-trim').getBoundingClientRect();
      if (t.bottom > s.bottom + 1) out.push('track');
      if (innerWidth <= 1100 && document.querySelector('.ed-controls').getBoundingClientRect().bottom > innerHeight) out.push('player');
      return out;
    }""")
    assert bad == []


def test_card_click_on_a_small_window_shows_the_video(page, studio, project):
    open_editor(page, studio)
    page.set_viewport_size({"width": 1093, "height": 614})
    page.wait_for_timeout(300)
    page.locator("#edList .ed-row", has_text="Третій момент").click()
    page.wait_for_timeout(200)
    assert page.evaluate("document.querySelector('#edScreen').getBoundingClientRect().top") >= 0


def test_tools_stay_in_one_row_before_the_pauses_are_cut(page, studio, project):
    """With «Прибрати паузи −N с» the zoom used to go to a second row on a 1280 window and took the height of the video."""
    open_editor(page, studio)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.evaluate("document.getElementById('edPauses').innerHTML += ' <small class=\"ed-silence-s\">−6,4 с</small>'")
    page.wait_for_timeout(200)
    top = lambda sel: page.locator(sel).bounding_box()["y"]  # noqa: E731
    assert abs(top("#edZoomIn") - top("#edPauses")) < 5


def test_the_wave_changes_with_the_theme(page, studio, project):
    page.add_init_script("localStorage.setItem('studio-theme', 'dark')")
    open_editor(page, studio)
    ink = "() => document.querySelector('#edTrack canvas.wave').toDataURL()"
    page.wait_for_function("(() => { const c = document.querySelector('#edTrack canvas.wave'); return c && c.getContext('2d').getImageData(0, 0, c.width, c.height).data.some(Boolean); })()")
    dark = page.evaluate(ink)
    page.click("#editor .theme-menu-btn")
    page.click("#editor .theme-switch button[data-theme='light']")
    page.wait_for_timeout(200)
    assert page.evaluate(ink) != dark


def test_the_theme_changes_on_the_home_screen_without_an_error(page, studio, project):
    """The wave is redrawn with the theme; with no clip open there is nothing to draw."""
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(studio["url"])
    page.wait_for_timeout(500)
    page.evaluate("['light', 'dark'].forEach((t) => document.documentElement.setAttribute('data-theme', t))")
    page.wait_for_timeout(200)
    assert not errors
