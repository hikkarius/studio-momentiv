"""A new release of a library must not break every friend overnight: caps in requirements-*.txt, exact versions
in requirements-lock.txt. Only yt-dlp is free on purpose."""
import re
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent


def _requirements(name: str) -> list[Requirement]:
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    specs = [re.split(r"(?:^|\s)#", line)[0].strip() for line in lines]
    return [Requirement(s) for s in specs if s and not s.startswith("-")]


def _locked() -> dict[str, str]:
    pins = {}
    for req in _requirements("requirements-lock.txt"):
        spec = str(req.specifier)
        assert re.fullmatch(r"==[\w.!+]+", spec), f"not an exact version: {req}"
        pins[req.name.lower()] = spec[2:]
    return pins


def test_base_requirements_have_upper_caps():
    for req in _requirements("requirements-base.txt"):
        if req.name != "yt-dlp":
            assert "<" in str(req.specifier), f"no upper version cap: {req}"


def test_every_install_path_obeys_the_lock():
    """The «-c» line lives in the files themselves: a friend's old update.ps1 reads them and gets the lock too."""
    for name in ("requirements-base.txt", "requirements-gpu.txt"):
        assert re.search(r"^-c requirements-lock\.txt\b", (ROOT / name).read_text(encoding="utf-8"), re.M), name


def test_lock_covers_every_library_except_ytdlp():
    """Added a library or changed its limits? Run scripts/update_lock.py."""
    pins = _locked()
    assert "yt-dlp" not in pins
    for name in ("requirements-base.txt", "requirements-gpu.txt"):
        for req in _requirements(name):
            if req.name == "yt-dlp":
                continue
            assert req.name.lower() in pins, f"{req.name} is not in requirements-lock.txt"
            assert pins[req.name.lower()] in req.specifier, f"locked {req.name} is outside {req.specifier}"
