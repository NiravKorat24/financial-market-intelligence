"""
Design-system tests: colours stay in sync, components are safe, charts use the theme.

Streamlit's own widgets get their colours from .streamlit/config.toml, and our
charts and CSS get theirs from visualization/theme.py. Both must say the same
thing, or a button and a chart next to it would disagree. These tests catch
that drift the moment someone changes one file and forgets the other.
"""

import tomllib
from pathlib import Path

import pandas as pd
import pytest

from dashboard.style import TONES, stylesheet, tone_color
from dashboard.ui import score_tone
from visualization.charts import price_area_chart
from visualization.theme import DARK, LIGHT

ROOT = Path(__file__).resolve().parent.parent
CONFIG = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_streamlit_config_matches_python_theme(theme):
    section = CONFIG["theme"][theme.name]
    assert section["primaryColor"] == theme.primary
    assert section["backgroundColor"] == theme.background
    assert section["secondaryBackgroundColor"] == theme.surface_alt
    assert section["textColor"] == theme.text
    assert section["borderColor"] == theme.border
    # Metric deltas (Streamlit) and candles (Plotly) use the same up/down colours.
    assert section["greenColor"] == theme.up
    assert section["redColor"] == theme.down
    assert section["chartCategoricalColors"] == list(theme.series)
    assert section["sidebar"]["backgroundColor"] == theme.surface


def test_both_modes_are_defined_so_the_app_follows_the_computer():
    # Defining only [theme] would pin the app to one look (the Phase 5 problem).
    assert "light" in CONFIG["theme"] and "dark" in CONFIG["theme"]
    assert "base" not in CONFIG["theme"]


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_accent_never_looks_like_up_or_down(theme):
    assert theme.primary not in (theme.up, theme.down)


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_stylesheet_uses_theme_colours_and_respects_reduced_motion(theme):
    css = stylesheet(theme)
    assert theme.primary in css and theme.surface in css
    assert "prefers-reduced-motion: reduce" in css
    assert "st-emotion-cache" not in css, "random class names break on upgrades"
    assert css.count("{") == css.count("}"), "unbalanced braces in the CSS"


def test_tone_colours():
    assert tone_color(LIGHT, "up") == LIGHT.up
    assert tone_color(DARK, "down") == DARK.down
    assert set(TONES) == {"up", "down", "neutral", "accent"}
    with pytest.raises(ValueError, match="Unknown tone"):
        tone_color(LIGHT, "green")


@pytest.mark.parametrize(("score", "tone"), [
    (None, "neutral"), (0.0, "neutral"), (0.19, "neutral"), (0.2, "up"), (1.0, "up"),
    (-0.2, "down"), (-0.6, "down"),
])
def test_score_tone(score, tone):
    assert score_tone(score) == tone


def test_price_area_chart_colour_follows_direction():
    dates = pd.bdate_range("2026-01-01", periods=5)
    rising = price_area_chart(pd.Series([100, 101, 99, 103, 104.0], dates), "X", LIGHT)
    falling = price_area_chart(pd.Series([100, 98, 99, 97, 96.0], dates), "X", DARK)
    assert rising.data[0].line.color == LIGHT.up
    assert falling.data[0].line.color == DARK.down
    with pytest.raises(ValueError):
        price_area_chart(pd.Series([], dtype=float), "X")
