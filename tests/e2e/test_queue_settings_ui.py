"""
tests/e2e/test_queue_settings_ui.py — the processing queue on the home page and the «Налаштування» sheet.
The queue worker is not running in e2e (lifespan off), so tests drive it with queue_runner.process_next().
"""
import shutil
import pytest
from playwright.sync_api import expect

import config_loader
from backend import db, job_runner, queue_runner, server

from .conftest import PROJECT_ID


@pytest.fixture(autouse=True)
def clean_queue_and_settings(tmp_path, monkeypatch):
    # process_next() warms the real Whisper model in the background; that must not happen in a UI test (it loaded the
    # model into the test process and left state that broke tests/test_transcription.py and test_video_languages.py)
    monkeypatch.setattr(queue_runner, "_warm_whisper", lambda *a, **k: None)
    saved_cfg = config_loader.app_config.model_copy(deep=True)
    paths = (config_loader.USER_SETTINGS_PATH, config_loader.ENV_PATH)
    config_loader.USER_SETTINGS_PATH = tmp_path / "user_settings.json"
    config_loader.ENV_PATH = tmp_path / ".env"
    for i in db.list_queue_items():
        db.delete_queue_item(i["id"])
    yield
    for i in db.list_queue_items():
        db.delete_queue_item(i["id"])
    config_loader.USER_SETTINGS_PATH, config_loader.ENV_PATH = paths
    config_loader._assign_in_place(config_loader.app_config, saved_cfg)


def confirm_add(page):
    """Adding a video first opens the window «Налаштування для цього відео»; it starts with the home page's choices."""
    page.click(".add-dialog [data-a='yes']")


def _fake_analyze(job_id, project_id, clips_count, filter_mode, engine="whisper_local", language=None, search_mode=None, stories=None):
    db.update_project_status(project_id, "ready")
    job_runner.broadcast_update(job_id, {"status": "completed", "progress": 1.0, "message": "Готово!"})


def test_paste_several_links_and_manage_queue(page, studio, project):
    page.goto(studio["url"] + "/")
    page.fill("#urlInput", "https://youtu.be/one\nhttps://youtu.be/twohttps://youtu.be/three")
    page.click("#homeOptsEdit")  # the search options open under «Шукаю: … Змінити»
    page.select_option("#heroClips", "20")
    assert "кліпів: 20" in page.locator("#heroHint").inner_text()
    page.click("#urlDownloadBtn")
    confirm_add(page)
    rows = page.locator("#queueList .q-item")
    rows.nth(2).wait_for()
    assert rows.count() == 3
    assert [i["clips_count"] for i in db.list_queue_items()] == [20, 20, 20]
    assert "youtu.be/one" in rows.nth(0).inner_text()

    # queue order lives in the card's «⋯» menu
    assert rows.nth(2).locator(".vc-menu").is_hidden()
    rows.nth(2).hover()
    rows.nth(2).locator(".vc-dots").click()
    rows.nth(2).locator("[data-move$=':-1']").click()
    page.wait_for_function("document.querySelectorAll('#queueList .q-item')[1].innerText.includes('three')")
    rows.nth(0).hover()
    rows.nth(0).locator(".vc-dots").click()
    rows.nth(0).locator("[data-remove]").click()
    page.click("[role='alertdialog'] [data-a='yes']")  # «Прибрати це відео з черги?»
    page.wait_for_function("document.querySelectorAll('#queueList .q-item').length === 2")
    assert not page.errors


def test_single_link_opens_clips_when_done(page, studio, project, monkeypatch):
    page.goto(studio["url"] + "/")
    page.fill("#urlInput", "https://youtu.be/podcast")
    page.keyboard.press("Enter")
    confirm_add(page)
    page.locator("#queueList .q-item").first.wait_for()

    monkeypatch.setattr(server, "ingest_url", lambda url, progress_cb=None, **kw: (db.get_project(PROJECT_ID), False))
    monkeypatch.setattr(job_runner, "_run_analyze_worker", _fake_analyze)
    assert queue_runner.process_next()["status"] == "done"
    page.locator("#editor").wait_for(state="visible", timeout=8000)
    assert not page.errors


def test_failed_item_shows_error_and_retry(page, studio, project, monkeypatch):
    db.add_queue_item("q_fail", source_url="https://youtu.be/x", title="https://youtu.be/x")
    db.update_queue_item("q_fail", status="failed", error="Не вдалося завантажити відео: private")
    page.goto(studio["url"] + "/")
    row = page.locator("#queueList .q-item.failed")
    row.wait_for()
    assert "private" in row.inner_text()
    row.locator("[data-retry]").click()
    page.locator("#queueList .q-item.waiting").wait_for()


def _set_range(page, key, value):
    page.evaluate(
        """([k, v]) => { const el = document.querySelector(`[data-key='${k}']`); el.value = v;
             el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); }""",
        [key, str(value)],
    )


def test_settings_change_applies_to_home(page, studio, project):
    page.goto(studio["url"] + "/")
    page.click("#homeMenuBtn")
    page.click("#btnOpenSettings")
    page.wait_for_function("document.getElementById('setLenBig').textContent.includes('15–60')")
    _set_range(page, "clips.default_max_len", 45)
    page.wait_for_function("document.getElementById('heroHint').textContent.includes('15–45')")
    assert config_loader.app_config.clips.default_max_len == 45
    assert "15–45 с" in page.locator("#setLenBig").inner_text()

    # presets set both ends at once
    page.click("#setLenPresets button[data-max='90']")
    page.wait_for_function("document.getElementById('heroHint').textContent.includes('30–90')")
    assert (config_loader.app_config.clips.default_min_len, config_loader.app_config.clips.default_max_len) == (30, 90)
    assert page.locator("#setLenPresets button[data-max='90']").get_attribute("aria-pressed") == "true"
    page.click("#setLenPresets button[data-max='60']")
    page.wait_for_function("document.getElementById('setLenBig').textContent.includes('15–60')")

    # a minimum that is not below the maximum is refused and the slider goes back
    page.evaluate("""fetch('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json'},
                     body: JSON.stringify({clips: {default_min_len: 70}})}).then(r => r.status)""")
    assert config_loader.app_config.clips.default_min_len == 15

    page.click("[data-key='studio.default_clips'] [data-v='20']")
    page.wait_for_function("document.getElementById('heroClips').value === '20'")
    assert page.locator("[data-key='studio.default_clips'] [data-v='20']").get_attribute("aria-pressed") == "true"
    page.click(".settings-tabs [data-tab=find]")
    page.click("[data-key='studio.default_filter'] [data-v='Storytelling']")
    page.wait_for_function("document.getElementById('heroFilter').value === 'Storytelling'")
    page.click(".settings-tabs [data-tab=clips]")
    page.click("[data-key='clips.max_overlap_sec'] [data-v='0']")
    page.wait_for_function("document.getElementById('setOverlapNote').textContent.includes('не перетинаються')")
    assert config_loader.app_config.clips.max_overlap_sec == 0
    page.keyboard.press("Escape")
    assert page.locator("#settingsScreen").is_hidden()
    assert not page.errors


def test_settings_key_status_and_sections(page, studio, project, monkeypatch):
    from backend import app_update
    calls = []
    monkeypatch.setattr(app_update, "check_gemini_key", lambda k: calls.append(k) or {"ok": True, "message": "Ключ працює."})
    page.goto(studio["url"] + "/")
    page.click("#homeMenuBtn")
    page.click("#btnOpenSettings")
    page.click(".settings-tabs [data-tab=ai]")
    assert page.locator("#settingsSection").inner_text() == "Ключ і розпізнавання"
    page.wait_for_function("document.getElementById('setKeyBox').dataset.state === 'ok'")
    assert "працює" in page.locator("#setKeyState").inner_text()
    assert len(calls) == 1
    assert page.locator("#setKeyDot").is_hidden()

    monkeypatch.setattr(app_update, "check_gemini_key", lambda k: {"ok": False, "message": "Google не прийняв цей ключ."})
    page.click("#setKeyCheck")
    page.wait_for_function("document.getElementById('setKeyBox').dataset.state === 'bad'")
    assert page.locator("#setKeyDot").is_visible()
    assert "не прийняв" in page.locator("#setKeyMsg").inner_text()

    # quality cards and the «Точніші оцінки» switch
    page.click("#setModel [data-v='medium']")
    page.wait_for_function("document.querySelector(\"#setModel [data-v='medium']\").getAttribute('aria-pressed') === 'true'")
    assert config_loader.app_config.whisper.model == "medium"
    page.click("#setModel [data-v='large-v3-turbo']")
    was = config_loader.app_config.gemini.rerank
    page.click("[data-key='gemini.rerank']")
    page.wait_for_function(f"Boolean({str(not was).lower()}) === document.querySelector(\"[data-key='gemini.rerank']\").checked")
    # the switch flips in the page before the save reaches the server: wait for the server, not the checkbox
    for _ in range(50):
        if config_loader.app_config.gemini.rerank is (not was):
            break
        page.wait_for_timeout(100)
    assert config_loader.app_config.gemini.rerank is (not was)
    page.click("[data-key='gemini.rerank']")

    page.click(".settings-tabs [data-tab=about]")
    assert page.locator("#btnReport").is_visible()
    page.wait_for_function("document.getElementById('setVersion').textContent.includes('Студія моментів ')")
    assert not page.errors


def test_disk_tab_shows_sizes_and_cleans_clip_files(page, studio, project):
    d = server.OUTPUT_DIR / PROJECT_ID / "slices"
    shutil.rmtree(d.parent, ignore_errors=True)  # renders of earlier tests would add to the size
    d.mkdir(parents=True, exist_ok=True)
    (d / "c.mp4").write_bytes(b"\0" * 3_000_000)
    page.goto(studio["url"] + "/")
    page.click("#homeMenuBtn")
    page.click("#btnOpenSettings")
    page.click(".settings-tabs [data-tab=disk]")
    row = page.locator("#diskProjects li", has_text="Тестовий подкаст")
    row.wait_for()
    assert "3 МБ" in row.inner_text()
    row.locator("[data-clean]").click()
    row.locator("[data-clean]").wait_for(state="detached")  # this project's button only: other tests' projects may sit in the list
    assert not d.exists()
    assert not page.errors


def test_safe_cleanup_button_previews_asks_and_deletes(page, studio, project):
    import os, time
    d = server.OUTPUT_DIR / PROJECT_ID / "vertical"
    d.mkdir(parents=True, exist_ok=True)
    (d / "v.mp4").write_bytes(b"\0" * 2_000_000)
    old = time.time() - 40 * 86400
    for root, _dirs, files in os.walk(server.OUTPUT_DIR / PROJECT_ID):
        for f in files:
            os.utime(os.path.join(root, f), (old, old))
    os.utime(d, (old, old))
    os.utime(server.OUTPUT_DIR / PROJECT_ID, (old, old))
    page.goto(studio["url"] + "/")
    page.click("#homeMenuBtn")
    page.click("#btnOpenSettings")
    page.click(".settings-tabs [data-tab=disk]")
    page.click("#btnSafeClean")
    dialog = page.locator("text=Буде видалено")
    dialog.wait_for()
    assert "вертикальні кліпи" in dialog.inner_text()
    assert d.exists()                       # the preview deletes nothing
    page.get_by_role("button", name="Очистити", exact=True).last.click()
    for _ in range(50):
        if not d.exists():
            break
        page.wait_for_timeout(100)
    assert not d.exists()
    assert not page.errors


def test_first_run_asks_for_gemini_key(page, studio, monkeypatch, tmp_path):
    import os
    import config_loader
    from backend import app_update
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config_loader, "ENV_PATH", tmp_path / ".env")  # never touch the real .env
    monkeypatch.setattr(config_loader, "ensure_gemini_api_key", lambda: os.environ.get("GEMINI_API_KEY"))
    monkeypatch.setattr(app_update, "check_gemini_key", lambda k: {"ok": True, "message": "Ключ працює."})
    page.goto(studio["url"] + "/")
    page.locator("#welcomeScreen").wait_for(state="visible")
    page.fill("#welcomeKey", "AIza" + "k" * 35)
    page.click("#welcomeSave")
    page.locator("#welcomeMsg.ok").wait_for()
    page.locator("#welcomeScreen").wait_for(state="hidden")
    assert os.environ["GEMINI_API_KEY"] == "AIza" + "k" * 35
    assert (tmp_path / ".env").read_text(encoding="utf-8").strip().endswith("k" * 35)


def test_language_choice_on_home_goes_into_queue(page, studio, project):
    config_loader.save_user_settings({"whisper": {"language": "en"}})
    page.goto(studio["url"] + "/")
    page.wait_for_function("document.getElementById('heroLang').value === 'en'")   # default from settings
    labels = page.eval_on_selector_all("#heroLang option", "els => els.map(e => e.textContent)")
    assert "Автоматично" in labels and "Німецька" in labels

    page.click("#homeOptsEdit")
    page.select_option("#heroLang", "auto")
    assert "мова: автоматично" in page.locator("#heroHint").inner_text()
    page.fill("#urlInput", "https://youtu.be/english-talk")
    page.click("#urlDownloadBtn")
    confirm_add(page)
    page.locator("#queueList .q-item").first.wait_for()
    assert [i["language"] for i in db.list_queue_items()] == ["auto"]
    assert not page.errors


def test_add_window_picks_what_to_search_for(page, studio, project):
    page.goto(studio["url"] + "/")
    page.click("#homeOptsEdit")
    page.select_option("#heroFilter", "Actionable Advice")
    page.fill("#urlInput", "https://youtu.be/advice-talk")
    page.click("#urlDownloadBtn")
    # the window starts with what is picked on the home page, and the pick made there goes into the queue
    page.wait_for_selector(".add-dialog #addFilter")
    assert page.input_value("#addFilter") == "Actionable Advice"
    page.select_option("#addFilter", "Storytelling")
    page.click(".add-dialog [data-a='yes']")
    page.locator("#queueList .q-item").first.wait_for()
    assert [i["filter_mode"] for i in db.list_queue_items()] == ["Емоційні / Історії (Storytelling)"]
    assert not page.errors


# ─── Free disk space ─────────────────────────────────────────────────────────

GB = 1024 ** 3


def test_disk_notice_shows_only_when_space_runs_low(page, studio, project, monkeypatch):
    from backend import storage
    monkeypatch.setattr(storage, "free_bytes", lambda p: 200 * GB)
    page.goto(studio["url"] + "/")
    page.locator("#queueList").wait_for(state="attached")
    page.wait_for_timeout(300)
    assert page.locator("#diskNotice").is_hidden()

    monkeypatch.setattr(storage, "free_bytes", lambda p: int(9.4 * GB))
    page.reload()
    notice = page.locator("#diskNotice")
    notice.wait_for()
    assert "лишилось 9,4 ГБ" in notice.inner_text() and "приблизно на 5 годин" in notice.inner_text()
    assert "full" not in notice.get_attribute("class")

    monkeypatch.setattr(storage, "free_bytes", lambda p: int(0.8 * GB))
    page.reload()
    notice.wait_for()
    assert "Нові відео не влізуть" in notice.inner_text() and "full" in notice.get_attribute("class")
    page.click("#diskNoticeBtn")  # «Звільнити місце» opens Settings on the disk tab
    page.locator("#settingsScreen [data-panel='disk']").wait_for()
    assert not page.errors


def test_no_space_queue_item_offers_to_free_space(page, studio, project):
    db.add_queue_item("q_full", source_url="https://youtu.be/big", title="https://youtu.be/big")
    db.update_queue_item("q_full", status="failed",
                         error="Не вистачає місця на диску. Треба близько 10,0 ГБ, а вільно лише 2,0 ГБ.")
    page.goto(studio["url"] + "/")
    row = page.locator("#queueList .q-item.failed")
    row.wait_for()
    assert row.locator(".vc-badge").inner_text() == "Немає місця"
    assert "Треба близько 10,0 ГБ, а вільно лише 2,0 ГБ." in row.inner_text()
    row.locator("[data-free-space]").click()
    page.locator("#settingsScreen [data-panel='disk']").wait_for()
    assert not page.errors


def test_file_that_does_not_fit_is_not_sent(page, studio, project, monkeypatch, tmp_path):
    from backend import storage
    monkeypatch.setattr(storage, "free_bytes", lambda p: storage.SPACE_RESERVE_BYTES + 1000)
    big = tmp_path / "big.mp4"
    big.write_bytes(b"\0" * 5000)
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.url.endswith("/api/upload") else None)
    page.goto(studio["url"] + "/")
    page.set_input_files("#fileInput", str(big))
    confirm_add(page)
    row = page.locator("#queueList .q-item.failed")
    row.wait_for()
    assert row.locator(".vc-badge").inner_text() == "Немає місця"
    assert row.locator("[data-free-space]").count() == 1
    assert sent == []
    assert not page.errors


def test_interview_bounds_switch_is_off_at_first_and_saves(page, studio):
    page.goto(studio["url"] + "/")
    page.click("#homeMenuBtn")
    page.click("#btnOpenSettings")
    page.click(".settings-tabs [data-tab=ai]")
    page.wait_for_selector("[data-key='gemini.refine_bounds']", state="attached")
    assert not page.is_checked("[data-key='gemini.refine_bounds']")
    with page.expect_response(lambda r: "/api/settings" in r.url and r.request.method != "GET" and r.ok):
        page.click("[data-key='gemini.refine_bounds']")
    assert config_loader.app_config.gemini.refine_bounds is True


@pytest.mark.parametrize("status", ["limit", "failed"])
def test_old_clips_open_while_a_new_search_waits(page, studio, project, status):
    db.add_queue_item("q_again", project_id=project, title="Подкаст")
    if status == "limit":
        db.pause_queue_item("q_again", 4e9, True, "Безкоштовний ліміт Gemini на сьогодні закінчився.")
    else:
        db.update_queue_item("q_again", status="failed", error="Ліміт безкоштовного ключа Gemini на зараз вичерпано.")
    page.goto(studio["url"])
    button = page.locator(f"#queueList .q-item.{status} .q-open")
    expect(button).to_have_text("Відкрити наявні кліпи (4)")
    button.click()
    expect(page.locator("#editor")).to_be_visible()
    assert page.errors == []
