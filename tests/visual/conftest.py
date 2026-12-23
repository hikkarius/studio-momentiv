"""
tests/visual/conftest.py — visual regression tests («screenshots before/after»).

Reuses the isolated e2e studio (temporary database, generated test video, no real settings, no real
transcripts): see tests/e2e/conftest.py. Run them on purpose, the usual `pytest tests` skips them:

    .venv/Scripts/python.exe -m pytest tests/visual            # compare with the baselines
    .venv/Scripts/python.exe -m pytest tests/visual --update-snapshots   # accept the new look as baseline

Baselines are per platform (fonts differ between Windows and Linux): tests/visual/baselines/<platform>/.
"""
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from pathlib import Path

import pytest

from e2e.conftest import browser, isolate_test_database, project, studio  # noqa: F401  (fixtures reused)

BASELINES = Path(__file__).parent / "baselines" / sys.platform
FAILURES = Path(__file__).parent / "_failures"
VIEWPORT = {"width": 1440, "height": 900}
# A pixel counts as different when some colour channel moves by more than this (font smoothing is ~±20)
CHANNEL_TOLERANCE = 40
# ...and the screen fails when more than this share of its pixels differ
MAX_DIFF_SHARE = 0.002


def pytest_addoption(parser):
    parser.addoption("--update-snapshots", action="store_true", default=False,
                     help="write the current screenshots as the new visual baselines")


def pytest_configure(config):
    config.addinivalue_line("markers", "visual: screenshot comparison tests (run only on purpose: pytest tests/visual)")


def pytest_collection_modifyitems(config, items):
    """The usual `pytest tests` run leaves visual tests out, because pixels depend on the machine."""
    asked = "visual" in (config.getoption("markexpr") or "") or any("visual" in str(a) for a in config.args)
    if asked:
        return
    skip = pytest.mark.skip(reason="visual tests run only on purpose: pytest tests/visual")
    for item in items:
        if "visual" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def update_snapshots(request):
    return request.config.getoption("--update-snapshots")


@pytest.fixture(params=["dark", "light"])
def theme(request):
    return request.param


@pytest.fixture
def vpage(browser, studio, theme):  # noqa: F811
    """A page with one fixed window size, scale 1 and a chosen theme, so every run draws the same pixels."""
    ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, color_scheme=theme,
                              locale="uk-UA", timezone_id="Europe/Kyiv", reduced_motion="reduce")
    ctx.add_init_script(f"try {{ localStorage.setItem('studio-theme', '{theme}') }} catch (e) {{}}")
    ctx.add_init_script("try { localStorage.setItem('studio-news-seen', '999.0.0') } catch (e) {}")
    p = ctx.new_page()
    p.errors = []
    p.on("pageerror", lambda e: p.errors.append(str(e)))
    p.set_default_timeout(10000)
    yield p
    ctx.close()


# Parts that change between runs: video frames and thumbnails (the test video is a moving pattern),
# dates and times of the history list, running numbers.
MASK = ("video", "canvas", "img", ".history-date", "time", "[data-visual-mask]")


@pytest.fixture
def snap(vpage, update_snapshots, theme, request):
    """snap('name') compares the page with baselines/<platform>/<name>-<theme>.png."""
    from PIL import Image, ImageChops
    import io

    def check(name, *, scope="body", extra_mask=(), full_page=False, optional=False):
        vpage.wait_for_timeout(400)  # fonts and layout settle
        # masks live inside `scope`: a screen drawn over another (the editor over the home page) would otherwise
        # get the hidden screen's thumbnails masked too
        masks = [vpage.locator(", ".join(f"{sc.strip()} {m}:visible" for sc in scope.split(",") for m in MASK))] + [vpage.locator(s) for s in extra_mask]
        png = vpage.screenshot(animations="disabled", caret="hide", mask=masks, mask_color="#7f00ff", full_page=full_page)
        path = BASELINES / f"{name}-{theme}.png"
        if update_snapshots or not path.exists():
            if not update_snapshots:
                if optional:
                    pytest.skip(f"no baseline {path.name} yet (screen still being redesigned); accept one with --update-snapshots")
                pytest.fail(f"no baseline {path.name}: run `pytest tests/visual --update-snapshots` and look at it")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            return
        new = Image.open(io.BytesIO(png)).convert("RGB")
        old = Image.open(path).convert("RGB")
        if new.size != old.size:
            FAILURES.mkdir(exist_ok=True)
            (FAILURES / f"{path.stem}.actual.png").write_bytes(png)
            pytest.fail(f"{path.name}: size {new.size} instead of {old.size}")
        diff = ImageChops.difference(new, old).convert("L").point(lambda v: 255 if v > CHANNEL_TOLERANCE else 0)
        bad = diff.histogram()[255]
        share = bad / (new.width * new.height)
        if share > MAX_DIFF_SHARE:
            FAILURES.mkdir(exist_ok=True)
            (FAILURES / f"{path.stem}.actual.png").write_bytes(png)
            diff.save(FAILURES / f"{path.stem}.diff.png")
            pytest.fail(f"{path.name}: {share:.2%} of pixels differ (limit {MAX_DIFF_SHARE:.2%}); "
                        f"see tests/visual/_failures/{path.stem}.*.png")

    return check
