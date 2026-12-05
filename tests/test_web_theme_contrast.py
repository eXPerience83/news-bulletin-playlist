"""Check the opaque palette pairs used by text, controls and status badges."""

from __future__ import annotations

import re

import pytest

from news_bulletin_playlist.web_ui import web_preferences, web_ui_styles


def _luminance(color: str) -> float:
    channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(first: str, second: str) -> float:
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["dark", "light", "green"])
def test_palette_contrast(theme: str) -> None:
    with web_preferences(f"news_playlist_theme={theme}"):
        tokens = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", web_ui_styles()))
    for surface in ("bg", "bg-soft", "surface", "surface-raised", "surface-hover"):
        for foreground in ("text", "text-muted", "accent-strong"):
            assert _contrast(tokens[foreground], tokens[surface]) >= 4.5
        assert _contrast(tokens["border-strong"], tokens[surface]) >= 3
    for foreground, background in (
        ("primary-text", "accent"),
        ("primary-text", "accent-strong"),
        ("accent-strong", "accent-soft"),
        ("success", "success-soft"),
        ("warning", "warning-soft"),
        ("danger", "danger-soft"),
        ("text-muted", "muted-soft"),
    ):
        assert _contrast(tokens[foreground], tokens[background]) >= 4.5
