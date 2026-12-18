"""
The dashboard's design system: extra CSS on top of Streamlit's theme.

Streamlit's theme (.streamlit/config.toml) sets colours, fonts and corners
for its own widgets. A few things it can't do, so we add a small stylesheet:

- **Cards.** Metrics and bordered containers get a white (or navy) card
  surface and a soft shadow, so numbers stand out from the page.
- **Transitions.** Content fades up gently when a page opens, cards lift on
  hover, and buttons change colour smoothly instead of snapping.
- **Small components** used by dashboard/ui.py: page header, section
  header, badges, navigation cards, the live-market dot.

How it works: `apply_style(theme)` builds one <style> block from the Theme's
colours and adds it to the page with `st.html`. app.py calls it once per run,
before any page, so every page (including new ones) gets the same look.

Selectors: we only target `data-testid` attributes and the `st-key-<key>`
classes that Streamlit adds for a widget or container `key`. Those are the
stable hooks; the random `st-emotion-cache-...` class names change between
Streamlit versions, so never use them.

Accessibility: everything that moves is switched off when the computer asks
for reduced motion (`prefers-reduced-motion`), and colour is never the only
signal (badges also carry an arrow or a word).
"""

import streamlit as st

from visualization.theme import FONT_FAMILY, Theme

# Motion tokens: one place to tune how fast and how far things move.
DURATION_FAST = "150ms"     # hover and colour changes
DURATION_ENTER = "420ms"    # content appearing
EASING = "cubic-bezier(0.2, 0.7, 0.2, 1)"   # quick start, soft landing

# Tones for badges: name -> which Theme colour to use.
TONES = ("up", "down", "neutral", "accent")


def tone_color(theme: Theme, tone: str) -> str:
    """The text colour for a badge tone ("up", "down", "neutral" or "accent")."""
    colors = {"up": theme.up, "down": theme.down, "neutral": theme.text_secondary,
              "accent": theme.primary}
    if tone not in colors:
        raise ValueError(f"Unknown tone {tone!r}. Choose from {TONES}.")
    return colors[tone]


def stylesheet(theme: Theme) -> str:
    """The full CSS for one theme (a plain string, so it can be tested)."""
    shadow = ("0 1px 2px rgba(16, 24, 40, 0.04), 0 1px 3px rgba(16, 24, 40, 0.06)"
              if theme.name == "light" else "0 1px 2px rgba(0, 0, 0, 0.35)")
    shadow_hover = ("0 6px 16px rgba(16, 24, 40, 0.08)"
                    if theme.name == "light" else "0 8px 20px rgba(0, 0, 0, 0.45)")
    return f"""
:root {{
  --fmi-bg: {theme.background};
  --fmi-surface: {theme.surface};
  --fmi-surface-alt: {theme.surface_alt};
  --fmi-border: {theme.border};
  --fmi-text: {theme.text};
  --fmi-muted: {theme.text_secondary};
  --fmi-primary: {theme.primary};
  --fmi-primary-soft: {theme.primary_soft};
  --fmi-up: {theme.up};
  --fmi-down: {theme.down};
  --fmi-shadow: {shadow};
  --fmi-shadow-hover: {shadow_hover};
  --fmi-fast: {DURATION_FAST};
  --fmi-enter: {DURATION_ENTER};
  --fmi-ease: {EASING};
}}

/* ---- Page entrance: each block fades up, one after another ------------- */
@keyframes fmi-fade-up {{
  from {{ opacity: 0; transform: translateY(10px); }}
  to   {{ opacity: 1; transform: none; }}
}}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > * {{
  animation: fmi-fade-up var(--fmi-enter) var(--fmi-ease) both;
}}
{_stagger(8)}

/* ---- Layout ----------------------------------------------------------- */
[data-testid="stMainBlockContainer"] {{ max-width: 1320px; padding-top: 4.5rem; }}
/* Frosted top bar: content scrolls softly underneath it. */
[data-testid="stHeader"] {{
  background: color-mix(in srgb, var(--fmi-bg) 78%, transparent);
  backdrop-filter: blur(10px);
}}

/* ---- Cards: metrics and bordered containers ---------------------------- */
[data-testid="stMetric"],
[class*="st-key-fmi-card"] {{
  background: var(--fmi-surface);
  border-color: var(--fmi-border) !important;
  box-shadow: var(--fmi-shadow);
  transition: transform var(--fmi-fast) var(--fmi-ease),
              box-shadow var(--fmi-fast) var(--fmi-ease),
              border-color var(--fmi-fast) var(--fmi-ease);
}}
[data-testid="stMetric"]:hover,
[class*="st-key-fmi-card"]:hover {{
  transform: translateY(-2px);
  box-shadow: var(--fmi-shadow-hover);
}}
[data-testid="stMetricLabel"] p {{
  color: var(--fmi-muted); font-size: 0.8rem; font-weight: 500;
  letter-spacing: 0.02em; text-transform: uppercase;
}}

/* ---- Charts sit on a card too, and fade in when drawn ------------------ */
[data-testid="stPlotlyChart"] {{
  background: var(--fmi-surface);
  border: 1px solid var(--fmi-border);
  border-radius: 0.75rem;
  padding: 0.9rem 0.9rem 0.4rem;
  box-shadow: var(--fmi-shadow);
  animation: fmi-fade-up var(--fmi-enter) var(--fmi-ease) both;
}}

/* ---- Smooth colour changes on everything you can click ----------------- */
button, [data-baseweb="select"] > div, [data-baseweb="input"],
[data-testid="stSidebarNavLink"], [data-testid="stPageLink-NavLink"],
[data-baseweb="tab"] {{
  transition: background-color var(--fmi-fast) var(--fmi-ease),
              border-color var(--fmi-fast) var(--fmi-ease),
              color var(--fmi-fast) var(--fmi-ease),
              box-shadow var(--fmi-fast) var(--fmi-ease);
}}
[data-baseweb="select"] > div:hover, [data-baseweb="input"]:hover {{
  border-color: var(--fmi-primary) !important;
}}
[data-testid="stSidebarNavLink"]:hover {{ background: var(--fmi-primary-soft); }}
[data-testid="stSidebarNavLink"][aria-current="page"] {{
  background: var(--fmi-primary-soft);
}}
[data-testid="stSidebarNavLink"][aria-current="page"] span {{
  color: var(--fmi-primary); font-weight: 600;
}}

/* ---- Tabs: accent underline slides between tabs ------------------------ */
[data-baseweb="tab-highlight"] {{
  background-color: var(--fmi-primary) !important;
  transition: left 250ms var(--fmi-ease), width 250ms var(--fmi-ease) !important;
}}

/* ---- Components (see dashboard/ui.py) ---------------------------------- */
.fmi-eyebrow {{
  display: inline-flex; align-items: center; gap: 0.4rem;
  color: var(--fmi-primary); font-size: 0.78rem; font-weight: 600;
  letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: -1rem;
}}
.fmi-subtitle {{ color: var(--fmi-muted); font-size: 1.02rem; max-width: 62rem;
  margin-top: -0.4rem; }}
.fmi-section {{ margin: 1.4rem 0 0.2rem; }}
.fmi-section h3 {{ margin: 0; padding: 0; font-size: 1.2rem; font-weight: 650; }}
.fmi-section p {{ margin: 0.15rem 0 0; color: var(--fmi-muted); font-size: 0.9rem; }}

.fmi-badge {{
  display: inline-flex; align-items: center; gap: 0.3rem;
  padding: 0.18rem 0.65rem; border-radius: 999px;
  font-size: 0.82rem; font-weight: 600; line-height: 1.4; white-space: nowrap;
  border: 1px solid color-mix(in srgb, currentColor 35%, transparent);
  background: color-mix(in srgb, currentColor 12%, transparent);
}}

.fmi-status {{ display: flex; align-items: baseline; gap: 0.5rem; font-size: 0.9rem; }}
.fmi-status small {{ display: block; color: var(--fmi-muted); }}
/* Data freshness: a kind badge plus 'last bar ... fetched ... source'. */
.fmi-freshness {{ display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem;
  margin: 0.25rem 0; }}
.fmi-freshness small {{ color: var(--fmi-muted); font-variant-numeric: tabular-nums; }}
.fmi-dot {{ width: 0.55rem; height: 0.55rem; border-radius: 50%; flex: none;
  background: var(--fmi-muted); }}
.fmi-dot.live {{ background: var(--fmi-up); animation: fmi-pulse 2s ease-out infinite; }}
@keyframes fmi-pulse {{
  0%   {{ box-shadow: 0 0 0 0 color-mix(in srgb, var(--fmi-up) 55%, transparent); }}
  70%  {{ box-shadow: 0 0 0 0.45rem transparent; }}
  100% {{ box-shadow: 0 0 0 0 transparent; }}
}}

/* Navigation cards: the page link fills the card, the card lifts on hover. */
[class*="st-key-fmi-card-nav"] [data-testid="stPageLink-NavLink"] {{
  font-weight: 600; padding-left: 0;
}}
[class*="st-key-fmi-card-nav"]:hover {{ border-color: var(--fmi-primary) !important; }}

/* ---- Respect "reduce motion" ------------------------------------------- */
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    animation: none !important; transition: none !important;
  }}
}}

/* ---- Fonts for Plotly text ---------------------------------------------- */
.js-plotly-plot .plotly text {{ font-family: {FONT_FAMILY} !important; }}
"""


def _stagger(count: int, step_ms: int = 45) -> str:
    """CSS that delays the n-th block a little more than the one before it."""
    base = '[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > '
    return "\n".join(f"{base}*:nth-child({i}) {{ animation-delay: {(i - 1) * step_ms}ms; }}"
                     for i in range(2, count + 1))


def apply_style(theme: Theme) -> None:
    """Add the stylesheet to the page (call once per run, in app.py)."""
    st.html(f"<style>{stylesheet(theme)}</style>")
