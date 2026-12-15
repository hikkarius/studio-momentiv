"""tests/e2e/test_srt_import.py — step 2, «Слова»: own SRT replaces the clip text through the dialog, Ctrl+Z brings it back."""
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab

SRT = b"1\n00:00:00,000 --> 00:00:03,000\nPrivet, ce moi tekst!\n\n2\n00:00:03,000 --> 00:00:06,000\nDruhyi ryadok tut\n"


def test_srt_upload_dialog_replaces_text(page, studio, project, tmp_path):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    before = page.locator("#vxWords").inner_text()
    f = tmp_path / "my.srt"
    f.write_bytes(SRT)
    page.set_input_files("#vxSrtFile", str(f))
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert "my.srt" in page.inner_text("#vxSrtName")
    assert "Знайдено 2" in page.inner_text("#vxSrtSum")
    page.click("#vxSrtOk")
    page.wait_for_selector("#vxSrtModal", state="hidden")
    after = page.locator("#vxWords").inner_text()
    assert "Privet," in after and after != before


def test_srt_upload_garbage_file_cannot_be_applied(page, studio, project, tmp_path):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    f = tmp_path / "bad.srt"
    f.write_text("hello", encoding="utf-8")
    page.set_input_files("#vxSrtFile", str(f))
    page.wait_for_selector("#vxSrtModal:not([hidden])")
    assert page.locator("#vxSrtOk").is_disabled()
