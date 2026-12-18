"""
Colours and shared styling for every chart.

Colour rules used here (they come from data-visualisation practice, and every
palette below was checked with a colour-blindness simulator):

- **Identity** (which stock is which) uses categorical colours in a fixed
  order. A stock keeps its colour for the whole session, even when you remove
  another stock: colour follows the stock, never its position in the list.
- **Direction** (up vs down) uses a pair that reads as opposite: teal for up,
  red for down. Colour is never the only clue: rising candles are hollow and
  falling ones filled, so the chart still works in greyscale or for someone
  who can't tell red from green.
- **Magnitude around zero** (correlation from -1 to +1) uses a diverging
  scale: blue for negative, red for positive, neutral grey at 0.
- The benchmark (NIFTY 50) is neutral grey, so the stocks stand out against it.

Light and dark mode each have their own tuned colours (a colour that looks good
on white is often too dark on black), so this is a choice, not an automatic flip.

**One source of truth.** The same Theme also holds the app's surface colours
(background, cards, borders, accent), so the charts and the page around them
always agree. `.streamlit/config.toml` repeats these hex codes for Streamlit's
own widgets (TOML can't import Python), and `tests/test_design.py` fails if
the two ever drift apart. Change a colour here AND in config.toml.

The accent (`primary`) is indigo on purpose: it is used for selected buttons,
pills and toggles, and must never look like "up" (teal) or "down" (red).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    # ---- App surfaces (mirrored in .streamlit/config.toml) ----
    background: str            # page background
    surface: str               # cards, sidebar, tooltips
    surface_alt: str           # inputs, table headers, hover states
    border: str                # card and input outlines
    primary: str               # accent: selected widgets, links, focus rings
    primary_soft: str          # tinted background behind accent elements
    # ---- Text and chart ink ----
    text: str                  # main text
    text_secondary: str        # axis labels, notes
    grid: str                  # hairline grid, one shade off the background
    neutral: str               # benchmark line, SMA 200, volume bars
    neutral_fill: str          # Bollinger band fill
    series: tuple[str, ...]    # categorical colours, in order
    up: str                    # rising candle / positive histogram bar
    down: str                  # falling candle / negative histogram bar
    sma_colors: tuple[str, str, str]   # SMA 20, SMA 50, SMA 200
    diverging: tuple[str, str, str]    # negative pole, midpoint, positive pole


FONT_FAMILY = "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"

LIGHT = Theme(
    name="light",
    background="#f6f7fb",
    surface="#ffffff",
    surface_alt="#eef0f6",
    border="#e2e5ee",
    primary="#4f46e5",
    primary_soft="rgba(79, 70, 229, 0.10)",
    text="#1b1f2a",
    text_secondary="#5b6475",
    grid="#e8eaf1",
    neutral="#8a8a8a",
    neutral_fill="rgba(138, 138, 138, 0.12)",
    series=("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"),
    up="#00b894",
    down="#ec4647",
    sma_colors=("#257de0", "#f2a600", "#1b1f2a"),
    diverging=("#1b64be", "#efefef", "#d03b3c"),
)

DARK = Theme(
    name="dark",
    background="#0b1020",
    surface="#121a2c",
    surface_alt="#1a2338",
    border="#263049",
    primary="#818cf8",
    primary_soft="rgba(129, 140, 248, 0.16)",
    text="#e6e9f2",
    text_secondary="#9aa3b5",
    grid="#1f2840",
    neutral="#8f8f8f",
    neutral_fill="rgba(143, 143, 143, 0.15)",
    series=("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23"),
    up="#00a888",
    down="#eb6263",
    sma_colors=("#338ced", "#c09400", "#e6e9f2"),
    diverging=("#338ced", "#2b3347", "#eb6263"),
)


def get_theme(dark: bool = False) -> Theme:
    return DARK if dark else LIGHT


def assign_colors(names: Iterable[str], theme: Theme,
                  existing: Mapping[str, int] | None = None
                  ) -> tuple[dict[str, str], dict[str, int]]:
    """
    Give every name a colour that stays the same while it is on screen.

    `existing` maps name -> slot number from earlier calls (the dashboard keeps
    it in the session). Names already there keep their slot; new names take the
    lowest free slot. So removing TCS from [RELIANCE, TCS, INFY] leaves INFY
    with the colour it already had instead of repainting it.

    Returns (name -> hex colour, updated name -> slot map). Names that no longer
    appear are dropped from the slot map, freeing their slots.

    Raises:
        ValueError: more names than colours (the dashboard caps the list first).
    """
    names = list(dict.fromkeys(names))           # unique, order kept
    if len(names) > len(theme.series):
        raise ValueError(f"At most {len(theme.series)} series can have distinct colours.")
    slots = {n: s for n, s in (existing or {}).items() if n in names}
    for name in names:
        if name not in slots:
            used = set(slots.values())
            slots[name] = next(i for i in range(len(theme.series)) if i not in used)
    return {n: theme.series[slots[n]] for n in names}, slots
