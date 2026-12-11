"""
tests/e2e/test_ed_side_resize.py — step 1 («Монтажний стіл»): the grip between the clip card and the right panel
changes the panel's width, the width is remembered, double-click resets, and the panel's content still fits.
"""
from .test_ui import open_editor


def side_w(page):
    return page.evaluate("document.querySelector('#editor .ed-side').getBoundingClientRect().width")


def drag_to(page, dx):
    b = page.locator("#edResize").bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y, steps=8)
    page.mouse.up()


def test_drag_persist_reset_and_content_fits(page, studio, project):
    page.set_viewport_size({"width": 1600, "height": 900})
    open_editor(page, studio)
    w0 = side_w(page)
    assert abs(w0 - 372) < 2
    # the grip sits in the gap between the cards
    gap = page.evaluate("(() => { const s = document.querySelector('#editor .ed-stage').getBoundingClientRect(), p = document.querySelector('#editor .ed-side').getBoundingClientRect(), g = document.getElementById('edResize').getBoundingClientRect(); return [s.right, p.left, g.left + g.width / 2]; })()")
    assert gap[0] <= gap[2] <= gap[1] + 1

    drag_to(page, -150)
    assert abs(side_w(page) - (w0 + 150)) < 4
    page.reload()
    open_editor(page, studio)
    assert abs(side_w(page) - (w0 + 150)) < 4

    # the extremes: the content never spills out of the panel
    for dx in (-2000, 2000):
        drag_to(page, dx)
        w = side_w(page)
        assert 319 <= w <= 1600 * 0.5 + 2
        over = page.evaluate("(() => { const p = document.querySelector('#editor .ed-side').getBoundingClientRect(); return [...document.querySelectorAll('#editor .ed-side button, #editor .ed-side textarea')].filter(e => e.offsetParent && e.getBoundingClientRect().right > p.right + 1).map(e => (e.id || e.className) + ':' + Math.round(e.getBoundingClientRect().right - p.right)); })()")
        assert not over, (dx, w, over)

    page.locator("#edResize").dblclick()
    assert abs(side_w(page) - w0) < 2
    page.focus("#edResize")
    page.keyboard.press("ArrowLeft")
    assert abs(side_w(page) - (w0 + 24)) < 3
    assert not page.errors
