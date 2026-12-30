"""«Скасувати» beside «Скачати»: a render started by accident ends at once and can be started again."""
import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

import hwdec  # noqa: E402
from backend import activity, db, server  # noqa: E402
from tests.e2e.conftest import PROJECT_ID  # noqa: E402
from tests.e2e.test_ui import keep_first_clip, open_editor  # noqa: E402


@pytest.fixture(autouse=True)
def no_files_yet(project):
    for f in _files():
        f.unlink()


@pytest.fixture
def slow(monkeypatch):
    """slow(True): ffmpeg reads the video at the speed of watching it, slow(False): as usual. Turn it on only when
    step 2 is open: its face search reads the clip too, and 17 of the 20 s the test waits for it would go on that."""
    real = hwdec.decode_tries
    return lambda on: monkeypatch.setattr(hwdec, "decode_tries", (lambda *a, **k: [["-re"]]) if on else real)


def _files():
    out = server._safe_project_output_dir(PROJECT_ID)
    return [*out.glob("vertical/*.mp4"), *out.glob("slices/*_cut*.mp4"), *out.glob("*.zip")]


def _step2(page, studio):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)


@pytest.mark.parametrize("item, name", [("#vxDlFull", "Скачати 9:16 із субтитрами"), ("#vxZip", "Скачати ZIP · 9:16 · 1 кліп")])
def test_a_render_is_stopped_and_started_again(page, studio, project, slow, item, name):
    _step2(page, studio)
    slow(True)
    btn, stop = page.locator("#vxDlSubs"), page.locator("#vxDlStop")
    page.click("#vxMoreBtn")
    page.click(item)
    expect(stop).to_be_hidden()
    btn.click()
    expect(btn).to_contain_text(re.compile(r"· [1-9]\d?%"), timeout=30000)
    stop.click()
    expect(btn).to_have_text(name)
    expect(stop).to_be_hidden()
    expect(page.locator("#edToast")).to_have_text("Збірку скасовано")
    page.wait_for_timeout(1500)
    assert not activity.snapshot() and not _files()
    expect(btn).to_have_text(name)  # no late «не вдалося»
    slow(False)
    btn.click()
    expect(btn).to_have_text("✓ Скачано", timeout=40000)
    assert page.errors == []


def test_stopped_at_once_nothing_starts(page, studio, project, slow):
    _step2(page, studio)
    slow(True)
    page.click("#vxDlSubs")
    page.click("#vxDlStop")
    expect(page.locator("#edToast")).to_have_text("Збірку скасовано")
    page.wait_for_timeout(1500)
    assert not activity.snapshot() and not _files()
    assert page.errors == []


def test_step_1_can_stop_the_cutting_of_pauses(page, studio, project, slow):
    for c in db.get_candidate_clips(PROJECT_ID):
        db.update_clip_fields(PROJECT_ID, c["clip_index"], cuts=[[c["start_sec"] + 5, c["start_sec"] + 6]])
    open_editor(page, studio)
    slow(True)
    toast = page.locator("#edToast")
    page.evaluate("document.getElementById('edMp4').click()")
    expect(toast).to_contain_text("Готуємо відео…")
    page.wait_for_timeout(2500)  # longer than a usual note lives
    assert any(i["kind"] == "cut" for i in activity.snapshot())
    toast.get_by_role("button", name="Скасувати").click()
    expect(toast).to_have_text("Збірку скасовано")
    page.wait_for_timeout(1500)
    assert not activity.snapshot() and not _files()
    expect(page.locator("#dlToast.show")).to_have_count(0)
    slow(False)
    page.evaluate("document.getElementById('edMp4').click()")
    expect(page.locator("#dlToast")).to_contain_text("Збережено", timeout=40000)
    expect(toast).not_to_have_class(re.compile(r"\bon\b"))
    assert page.errors == []
