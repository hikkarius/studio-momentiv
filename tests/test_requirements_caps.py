"""A new major release of a library must not break every friend overnight; only yt-dlp is free on purpose."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_base_requirements_have_upper_caps():
    for line in (ROOT / "requirements-base.txt").read_text(encoding="utf-8").splitlines():
        spec = line.split("#")[0].split(";")[0].strip()
        if not spec or spec.startswith("yt-dlp"):
            continue
        assert "<" in spec, f"no upper version cap: {spec}"
