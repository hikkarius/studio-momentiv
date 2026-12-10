"""
tests/e2e/test_source_crop_ui.py — «Обрізка джерела» on step 2: the card in «Кадр», the dialog with the trimming box,
the server plan and the preview working on the trimmed frame.
"""
import json

from .test_step2_layout import open_step2


def _drag(page, sel, dx, dy):
    r = page.locator(sel).bounding_box()
    x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)
    page.mouse.up()


def test_trim_the_bottom_then_reset(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='frame']")
    assert page.locator("#vxCrop").is_visible()
    full = page.evaluate("Vertical.state().opts.crop || null")
    assert full is None
    page.click("#vxCropOpen")
    assert page.locator("#vxCropModal").is_visible()
    page.screenshot(path="/tmp/shots/crop-dialog-0.png")
    # pull the bottom edge up by 20% of the frame height
    box = page.locator("#vxCropStage").bounding_box()
    _drag(page, "#vxCropBox i[data-h='s']", 0, -box["height"] * 0.2)
    page.screenshot(path="/tmp/shots/crop-dialog-1.png")
    page.click("#vxCropOk")
    page.wait_for_function("Vertical.state().opts.crop")
    crop = page.evaluate("Vertical.state().opts.crop")
    assert crop[0] == 0 and crop[1] == 0 and crop[2] == 1 and 0.75 < crop[3] < 0.85
    # the server planned on the trimmed frame: the source size in the plan is the kept part
    page.wait_for_function("document.getElementById('vxCropSt').textContent.includes('Обрізано')")
    idx = page.evaluate("Editor.state().clipIndex")
    src = page.request.get(f"{studio['url']}/api/projects/{project}/clips/{idx}/vertical-plan?crop=" + json.dumps(crop)).json()["src"]
    assert src["w"] == 320 and 130 < src["h"] < 150 and src["h"] % 2 == 0
    page.screenshot(path="/tmp/shots/crop-card.png")
    # the other modes keep it: the stream and «Весь кадр» still work on the trimmed frame
    for mode in ("blur", "auto"):
        page.click(f"#vxFrame button[data-v='{mode}']")
        page.wait_for_function(f"Vertical.state().opts.frame === '{mode}' && Vertical.state().layout")
        assert page.evaluate("Vertical.state().opts.crop") == crop
    page.click("#vxCropReset")
    page.wait_for_function("!Vertical.state().opts.crop")
    assert not page.errors


def test_fixed_shape_and_cancel(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='frame']")
    page.click("#vxCropOpen")
    page.click("#vxCropRatio button[data-r='1:1']")
    w = page.evaluate("(() => { const b = document.getElementById('vxCropBox').getBoundingClientRect(); return [b.width, b.height]; })()")
    assert abs(w[0] - w[1]) < 3  # a square on screen = a square in pixels
    page.click("#vxCropCancel")
    assert page.locator("#vxCropModal").is_hidden()
    assert page.evaluate("Vertical.state().opts.crop || null") is None
    assert not page.errors


def test_stream_plan_on_trimmed_frame_matches_server(page, studio, project, monkeypatch):
    import streamer
    from backend import server
    from tests.e2e.conftest import PROJECT_ID, drop_stream_file
    from tests.e2e.test_streamer_ui import CAM, _same_plan
    from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab

    drop_stream_file()
    monkeypatch.setattr(streamer, "detect_webcam",
                        lambda source, **k: {"cam": CAM, "face": [0.17, 0.78], "w": 320, "h": 180, "note": ""})
    server._stream_path(PROJECT_ID).unlink(missing_ok=True)
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.locator("#vxStreamModal").wait_for(state="visible")
    page.click("#vxSmOk")
    vx_tab(page, "frame")
    page.wait_for_function("Vertical.state().layout === 'stream' && !!Vertical.state().cam", timeout=20000)
    page.click("#vxCropOpen")
    box = page.locator("#vxCropStage").bounding_box()
    _drag(page, "#vxCropBox i[data-h='w']", box["width"] * 0.1, 0)   # 10% off the left
    _drag(page, "#vxCropBox i[data-h='n']", 0, box["height"] * 0.2)  # 20% off the top: the webcam (bottom left) stays
    page.click("#vxCropOk")
    page.wait_for_function("Vertical.state().opts.crop")
    page.wait_for_function("document.getElementById('vxCropSt').textContent.includes('Обрізано')")
    page.wait_for_function("Vertical.state().server && Vertical.state().stream")
    assert page.locator("#vxCropWarn").is_hidden()
    for _ in range(40):  # the plan of the trimmed frame arrives a moment after the card shows «Обрізано»
        try:
            _same_plan(page.evaluate("Vertical.state().stream"), page.evaluate("Vertical.state().server"))
            break
        except AssertionError:
            page.wait_for_timeout(150)
    else:
        _same_plan(page.evaluate("Vertical.state().stream"), page.evaluate("Vertical.state().server"))
    # now cut the webcam off: the card says so and the plan has no webcam part
    page.click("#vxCropOpen")
    box = page.locator("#vxCropStage").bounding_box()
    _drag(page, "#vxCropBox i[data-h='s']", 0, -box["height"] * 0.5)
    page.click("#vxCropOk")
    page.wait_for_function("!document.getElementById('vxCropWarn').hidden")
    assert not page.errors
    drop_stream_file()
