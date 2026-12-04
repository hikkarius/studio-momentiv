"""
tests/e2e/test_safe_zone_ui.py — with a safe zone picked, subtitles can be dragged down until their bottom edge meets the
bottom panel of that app (and not further); without a zone the old limit stays.
"""
from tests.e2e.test_step2_layout import open_step2

BOTTOM = {"tiktok": 0.12, "reels": 0.15, "shorts": 0.145, "fb": 0.115}


def cap_edges(page):
    return page.evaluate("""() => {
      const ph = document.getElementById('vxPhone').getBoundingClientRect();
      const cap = document.getElementById('vxCap');
      const r = document.createRange(); r.selectNodeContents(cap);
      const b = r.getBoundingClientRect();
      return { bottom: (b.bottom - ph.top) / ph.height, top: (b.top - ph.top) / ph.height,
               x: b.left + b.width / 2, y: b.top + b.height / 2, pr: ph.height, left: ph.left, ptop: ph.top };
    }""")


def drag_max_down(page):
    e = cap_edges(page)
    page.mouse.move(e["x"], e["y"])
    page.mouse.down()
    page.mouse.move(e["x"], e["y"] + e["pr"] * 0.5, steps=8)
    page.mouse.up()
    return cap_edges(page)


def test_subtitles_stop_at_the_bottom_panel_of_each_app(page, studio, project):
    open_step2(page, studio)
    page.click("#vxTabs button[data-t='style']")
    base = None
    for net, bottom in BOTTOM.items():
        page.click(f"#vxSafeBar button[data-n='{net}']")
        page.wait_for_function(f"Vertical.state().opts.safe === '{net}'")
        page.evaluate("document.getElementById('vxPos').value = 60; document.getElementById('vxPos').dispatchEvent(new Event('input'));"
                      "document.getElementById('vxPos').dispatchEvent(new Event('change'))")
        e = drag_max_down(page)
        line = 1 - bottom
        # the text's bottom edge sits at the panel border (within one whole percent: the slider is in whole steps)
        assert line - 0.02 <= e["bottom"] <= line + 0.004, (net, e["bottom"], line)
        pos = page.evaluate("Vertical.state().opts.pos")
        assert pos <= 90
        if net == "tiktok":
            assert pos > 80  # lower than the old limit
    # no zone: the old limit
    page.click("#vxSafeBar button[data-n='fb']")  # pressed again = off
    page.wait_for_function("Vertical.state().opts.safe == null")
    page.evaluate("document.getElementById('vxPos').value = 60; document.getElementById('vxPos').dispatchEvent(new Event('change'))")
    drag_max_down(page)
    assert page.evaluate("Vertical.state().opts.pos") <= 80
    assert not page.errors
