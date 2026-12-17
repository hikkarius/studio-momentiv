"""
tests/test_constants.py — Unit tests for constants.py enums, mappings, and resolvers.
"""
from constants import (
    FILTER_INSTRUCTIONS,
    FILTER_MODES,
    FilterMode,
    resolve_filter_mode,
)


def test_filter_mode_instructions():
    assert len(FilterMode) == 6
    assert len(FILTER_MODES) == 6
    for mode in FilterMode:
        assert mode in FILTER_INSTRUCTIONS
        assert len(FILTER_INSTRUCTIONS[mode]) > 10


def test_resolve_filter_mode():
    assert resolve_filter_mode(None) == FilterMode.VIRAL_HOOKS
    assert resolve_filter_mode("") == FilterMode.VIRAL_HOOKS
    assert resolve_filter_mode(FilterMode.STORYTELLING.value) == FilterMode.STORYTELLING
    assert resolve_filter_mode("ACTIONABLE_ADVICE") == FilterMode.ACTIONABLE_ADVICE
    assert resolve_filter_mode("Actionable Advice") == FilterMode.ACTIONABLE_ADVICE
    assert resolve_filter_mode("advice") == FilterMode.ACTIONABLE_ADVICE
    assert resolve_filter_mode("експертні поради") == FilterMode.ACTIONABLE_ADVICE
    assert resolve_filter_mode("Storytelling") == FilterMode.STORYTELLING
    assert resolve_filter_mode("історія") == FilterMode.STORYTELLING
    assert resolve_filter_mode("Viral Hooks") == FilterMode.VIRAL_HOOKS
    for v in ("Comedy", "comedy", "Стендап", "stand-up", "гумор"):
        assert resolve_filter_mode(v) == FilterMode.COMEDY
    assert resolve_filter_mode("Show Round") == FilterMode.SHOW_ROUND
    assert resolve_filter_mode("Exposure") == FilterMode.EXPOSE
    assert resolve_filter_mode("викриття") == FilterMode.EXPOSE
    assert resolve_filter_mode("unknown_style") == FilterMode.VIRAL_HOOKS
