"""«Без субтитрів» on step 2: «Скачати» stays alive and says what the file will have."""
import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from backend import db  # noqa: E402
from tests.e2e.conftest import PROJECT_ID, expect_saved  # noqa: E402
from tests.e2e.test_ui import keep_first_clip, open_editor  # noqa: E402


@pytest.mark.parametrize("hook, button, info, ending", [
    (True, "Скачати 9:16 із заголовком", "субтитри вимкнені, буде із заголовком", "9x16 із заголовком без субтитрів"),
    (False, "Скачати чисте 9:16", "субтитри вимкнені, буде без написів", "9x16 без субтитрів"),
])
def test_download_works_without_subtitles(page, studio, project, hook, button, info, ending):
    keep_first_clip()
    first = min(db.get_candidate_clips(PROJECT_ID), key=lambda c: c["start_sec"])
    db.update_clip_fields(PROJECT_ID, first["clip_index"], title="Яка ж ти сука", vertical_opts={"style": "none", "frame": "blur", "hook": hook})
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().layout", timeout=20000)
    btn = page.locator("#vxDlSubs")
    expect(btn).to_have_text(button)
    expect(btn).to_be_enabled()
    page.click("#vxMoreBtn")
    expect(page.locator("#vxDlFullInfo")).to_have_text(info)
    page.click("#vxDlFull")
    with expect_saved(page, timeout=120000) as dl:
        btn.click()
    assert dl.value.suggested_filename.startswith("01 Яка ж ти с__а " + ending)
    assert page.errors == []
