"""tests/e2e/test_word_search.py — step 2, «Слова»: search box marks matches and jumps between them."""
from tests.e2e.test_ui import keep_first_clip, open_editor, vx_tab


def test_word_search_marks_and_jumps(page, studio, project):
    keep_first_clip()
    open_editor(page, studio)
    page.click("#edMode button[data-m='vx']")
    page.wait_for_function("Vertical.state().words > 0", timeout=20000)
    vx_tab(page, "text")
    # test words: «слово0…», capitalised «Слово8», «слово9» … matching is case-insensitive
    page.fill("#vxWq", "слово1")
    hits = page.locator("#vxWords button.hit")
    n = hits.count()
    assert n >= 2
    assert page.locator("#vxWords button.cur").count() == 1
    assert page.inner_text("#vxWcnt") == f"1 з {n}"
    page.press("#vxWq", "Enter")
    assert page.inner_text("#vxWcnt") == f"2 з {n}"
    page.press("#vxWq", "Shift+Enter")
    assert page.inner_text("#vxWcnt") == f"1 з {n}"
    page.press("#vxWq", "Shift+Enter")  # wraps to the last
    assert page.inner_text("#vxWcnt") == f"{n} з {n}"
    # no match
    page.fill("#vxWq", "яблуко")
    assert page.locator("#vxWords button.hit").count() == 0
    assert page.inner_text("#vxWcnt") == "немає"
    # Esc clears
    page.press("#vxWq", "Escape")
    assert page.input_value("#vxWq") == ""
    assert page.locator("#vxWords button.hit").count() == 0
    assert page.locator("#vxWcnt").is_hidden()
