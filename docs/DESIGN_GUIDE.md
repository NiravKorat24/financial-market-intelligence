# Design Guide: Colours, Components and Transitions

The dashboard worked after Phase 5, but it looked like every other Streamlit
app: default red buttons, flat white page, plain headings. This update gives
it a **design system**: one set of colours, fonts, shapes and motions that
every page shares, including pages that don't exist yet (backtesting, broker
data).

Read this alongside `.streamlit/config.toml`, `visualization/theme.py`,
`dashboard/style.py` and the components section of `dashboard/ui.py`.

| Before | After (light) | After (dark) |
|---|---|---|
| ![before](images/design-before-home.png) | ![after light](images/design-after-home-light.png) | ![after dark](images/design-after-stock-dark.png) |

---

## 1. What was added or changed

| File | Job |
|---|---|
| `.streamlit/config.toml` | Streamlit's theme: font, corners, and colours for light **and** dark mode |
| `visualization/theme.py` | `Theme` now also holds surface colours (background, card, border, accent) |
| `dashboard/style.py` | **New.** The extra CSS: cards, hover lift, page fade-in, badges, live dot |
| `dashboard/ui.py` | **New components:** `page_header`, `section`, `badge`, `card`, `nav_card`, `brand_logo`; redesigned market status |
| `app.py` | Applies the style and logo once, before any page runs |
| `assets/logo_*.svg` | Logo for light mode, dark mode and the collapsed sidebar |
| `visualization/charts.py` | Charts use the app font and card-style tooltips; new `price_area_chart` |
| `pages/*.py` | Use the components: header, sections, trend badge, navigation cards |
| `tests/test_design.py` | **New.** 16 tests: config and Python colours agree, CSS is safe, badges, area chart |

---

## 2. Design tokens: name the decision, not the colour

A **token** is a named design decision, such as `primary` (the accent colour)
or `DURATION_FAST` (how quickly a hover reacts). Code uses the name, never the
raw value. Change the token once and every page follows.

Our tokens live in two places:

1. `visualization/theme.py`: `LIGHT` and `DARK`, used by the charts and by
   our CSS.
2. `.streamlit/config.toml`: the same hex codes, used by Streamlit's own
   buttons, inputs and tables.

TOML can't import Python, so the two files repeat each other. That's a classic
source of bugs ("I changed the accent but the buttons stayed purple"), so
`tests/test_design.py` reads the TOML and fails if any colour differs. **If you
change a colour, change it in both files and run the tests.**

### The palette

| Token | Light | Dark | Used for |
|---|---|---|---|
| `background` | `#f6f7fb` cool off-white | `#0b1020` deep navy | the page |
| `surface` | `#ffffff` | `#121a2c` | cards, charts, sidebar, tooltips |
| `surface_alt` | `#eef0f6` | `#1a2338` | inputs, table headers |
| `border` | `#e2e5ee` | `#263049` | card and input outlines |
| `primary` | `#4f46e5` indigo | `#818cf8` light indigo | selected pills, toggles, links, active page |
| `up` | `#00b894` teal | `#00a888` | rising candles, positive deltas |
| `down` | `#ec4647` red | `#eb6263` | falling candles, negative deltas |

Three rules behind these choices:

- **The accent must not mean anything.** Streamlit's default accent is red,
  so a *selected* "SMA 20" pill looked like a *falling* price. Indigo is
  neither teal (up) nor red (down), so it only ever says "this is selected".
  A test checks `primary` is never equal to `up` or `down`.
- **One meaning, one colour, everywhere.** The metric delta "-0.42%" uses the
  same red as a falling candle (`redColor` in the config is set to
  `theme.down`).
- **Dark mode is designed, not inverted.** Pure black with pure white text is
  harsh; a navy background with slightly softer text (`#e6e9f2`) is easier on
  the eyes, and the chart colours are re-tuned so they keep enough contrast.

---

## 3. Light and dark mode without losing either

In Phase 5 we learned that a `[theme]` section in `config.toml` pinned the app
to one look. Streamlit now supports **two** sections, `[theme.light]` and
`[theme.dark]`. With both defined:

- the app still follows your computer's setting on first visit;
- the user can switch in the menu (⋮ → Settings → Theme);
- `st.context.theme.type` still says `"light"` or `"dark"`, so
  `current_theme()` hands the charts the matching palette.

Shared settings (font, corner radius) stay in plain `[theme]`.

---

## 4. Components: build pages from blocks

A component is a small function that draws one recognisable piece of UI.
Pages call it instead of repeating markup, so a new page gets the look for
free. All live in `dashboard/ui.py`:

```python
from dashboard.ui import badge, card, nav_card, page_header, section

page_header("Backtest a strategy",
            "Test a trading rule on past prices before trusting it.",
            eyebrow="Algo trading")

section("Results", "How the strategy did against simply holding the stock.")
c1, c2 = st.columns(2)
c1.metric("Strategy return", "+18.2%", border=True)   # metrics are cards already
c2.metric("Buy and hold", "+11.4%", border=True)

badge("Beat buy-and-hold", "up")          # tones: up, down, neutral, accent

with card("trades"):                     # a bordered card with hover lift
    st.dataframe(trades)
```

| Component | What it draws |
|---|---|
| `page_header(title, subtitle, eyebrow)` | Small accent label, big title, one-line summary |
| `section(title, caption)` | A heading that starts a new part of the page |
| `badge(text, tone)` / `badge_html` | Rounded label; `up`/`down` add ▲/▼ so colour isn't the only clue |
| `score_tone(score)` | Turns a -1..+1 score into `up`, `down` or `neutral` |
| `card(key)` | `st.container` with card styling; `key` must be unique on the page |
| `nav_card(page, label, icon, text)` | A card that links to another page (Home uses three) |
| `market_status()` | NSE open/closed with a pulsing green dot while live |

Why `st.html` and `html.escape`? `st.html` lets us add our own markup. Any text
we insert goes through `escape()` first, so a symbol like `M&M` can't break the
page (or inject HTML).

---

## 5. Transitions: motion that explains, not decorates

All motion is in `dashboard/style.py`, with three tokens at the top:

```python
DURATION_FAST = "150ms"     # hover and colour changes
DURATION_ENTER = "420ms"    # content appearing
EASING = "cubic-bezier(0.2, 0.7, 0.2, 1)"   # quick start, soft landing
```

| Motion | Where | Why |
|---|---|---|
| Fade up, staggered | Each block when a page opens | Your eye follows the page top to bottom instead of everything popping in at once |
| Lift + shadow | Metric cards, `card()`s, nav cards on hover | Shows what you're pointing at; nav cards also get an accent border |
| Colour fade | Buttons, inputs, sidebar links, tabs | Hover and selection feel smooth instead of flickering |
| Sliding underline | Tabs | Shows where you came from and where you went |
| Pulsing dot | Sidebar, only while NSE is open | "Live" at a glance; it stops when the market closes |

Two rules:

- **Fast.** Hover reactions are 150 ms. Anything slower than ~300 ms for a
  hover feels laggy.
- **Optional.** Some people get dizzy from motion. When the computer has
  "reduce motion" turned on, a `@media (prefers-reduced-motion: reduce)`
  block switches every animation and transition off. A test checks it's there.

Why doesn't the whole page fade again on every click? Streamlit re-runs the
script on every click but keeps elements that didn't change on screen, so only
elements that are new or redrawn (for example the chart after you pick another
moving average) play the fade. The rest of the page stays still.

---

## 6. CSS in Streamlit: use stable hooks only

Streamlit gives its elements two kinds of class names:

- random ones like `st-emotion-cache-hd3s2r`, which **change between
  versions**: never target these;
- stable ones: `data-testid="stMetric"`, and `st-key-<key>` for any widget or
  container you give a `key`.

`card("trend")` creates a container with `key="fmi-card-trend"`, so the CSS
targets `[class*="st-key-fmi-card"]` and catches every card. A test fails if
anyone adds an `st-emotion-cache` selector.

The stylesheet is generated by `stylesheet(theme)`, a plain function that
returns a string: easy to test, and the colours come from the same `Theme`
the charts use.

---

## 7. Try it

```bash
FMI_DATA_SOURCE=sample streamlit run app.py     # macOS / Linux, no internet needed
```

- Switch light/dark: ⋮ menu → Settings → Theme.
- Hover a metric or a Home page card to see the lift.
- Turn on "reduce motion" in your OS accessibility settings and reload: no
  animations.
- Exercise: change `primary` to teal in `theme.py` only and run
  `pytest tests/test_design.py`. The drift test tells you the config wasn't
  updated, and the accent test tells you teal already means "up".
