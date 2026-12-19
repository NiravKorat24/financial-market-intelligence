"""
Plotly chart builders for the dashboard.

Every function takes plain pandas data (the output of the analysis modules)
plus a Theme, and returns a `plotly.graph_objects.Figure`. Nothing here knows
about Streamlit or Yahoo, so the charts can be tested, saved to HTML
(`fig.write_html("chart.html")`) or used in a notebook.

Design choices, applied to every chart:

- **One y-axis per panel.** Price, volume, RSI and MACD have very different
  scales, so they get separate stacked panels that share the date axis. Two
  y-scales on one panel (a "dual axis") would let the chart invent a
  relationship that isn't in the data.
- **No weekend gaps.** Daily charts skip dates the market was closed, so
  candles sit next to each other like on a trading platform.
- **Quiet chrome.** Thin lines, hairline grid, transparent background (the
  dashboard's own background shows through in light and dark mode).
- **Hover for details.** Exact values live in the tooltip, not printed on every
  point.
"""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from utils.config import (
    BOLLINGER_NUM_STD,
    BOLLINGER_WINDOW,
    MACD_FAST,
    MACD_SIGNAL,
    MACD_SLOW,
    NORMALIZE_BASE,
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    RSI_PERIOD,
    SMA_WINDOWS,
)
from visualization.theme import FONT_FAMILY, LIGHT, Theme

PANELS = ("volume", "rsi", "macd")
_PANEL_TITLES = {
    "volume": "Volume",
    "rsi": f"RSI {RSI_PERIOD}",
    "macd": f"MACD ({MACD_FAST}, {MACD_SLOW}, {MACD_SIGNAL})",
}
_LINE = 1.8          # px, standard line width
_THIN = 1.0          # px, reference lines and band edges


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def trading_day_gaps(index: pd.DatetimeIndex) -> list[str]:
    """
    Weekdays inside the date range that have no bar (exchange holidays).

    Plotly's `rangebreaks` hides these plus weekends, so a daily chart has no
    empty gaps. Returned as "YYYY-MM-DD" strings.
    """
    if len(index) == 0:
        return []
    weekdays = pd.bdate_range(index.min(), index.max())
    missing = weekdays.difference(pd.DatetimeIndex(index).normalize())
    return [d.strftime("%Y-%m-%d") for d in missing]


def _date_breaks(index: pd.DatetimeIndex, interval: str) -> list[dict]:
    if interval != "1d":
        return []                     # weekly bars have no weekend gaps to hide
    breaks = [dict(bounds=["sat", "mon"])]
    holidays = trading_day_gaps(index)
    if holidays:
        breaks.append(dict(values=holidays))
    return breaks


def _style(fig: go.Figure, theme: Theme, title: str | None, height: int,
           hovermode: str = "x unified") -> go.Figure:
    """Apply the shared look: transparent background, hairline grid, legend on top."""
    fig.update_layout(
        title=dict(text=title, x=0, xanchor="left",
                   font=dict(size=15, color=theme.text, weight=600)) if title else None,
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT_FAMILY, color=theme.text, size=12),
        margin=dict(l=64, r=64, t=56 if title else 24, b=40),
        hovermode=hovermode,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1,
                    bgcolor="rgba(0,0,0,0)", font=dict(color=theme.text)),
        # Tooltips styled like the app's cards instead of Plotly's default.
        hoverlabel=dict(bgcolor=theme.surface, bordercolor=theme.border,
                        font=dict(family=FONT_FAMILY, size=12, color=theme.text)),
    )
    axis = dict(gridcolor=theme.grid, gridwidth=1, zeroline=False, showline=True,
                automargin=True,
                linecolor=theme.grid, tickfont=dict(color=theme.text_secondary),
                title_font=dict(color=theme.text_secondary))
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


def _end_label(fig: go.Figure, series: pd.Series, text: str, color: str,
               theme: Theme, row: int | None = None, col: int | None = None) -> None:
    """Write a short label just right of a line's last point (a direct label)."""
    series = series.dropna()
    if series.empty:
        return
    kwargs = dict(row=row, col=col) if row else {}
    fig.add_annotation(x=series.index[-1], y=float(series.iloc[-1]), text=text,
                       showarrow=False, xanchor="left", xshift=6,
                       font=dict(size=11, color=theme.text), **kwargs)


# --------------------------------------------------------------------------- #
# Single stock: price and indicators
# --------------------------------------------------------------------------- #
def price_chart(table: pd.DataFrame, ticker: str, interval: str = "1d",
                theme: Theme = LIGHT,
                sma_windows: tuple[int, ...] = SMA_WINDOWS,
                bollinger: bool = False,
                panels: tuple[str, ...] = PANELS,
                incomplete_bar: pd.Timestamp | None = None,
                height: int | None = None) -> go.Figure:
    """
    Candlestick chart with moving averages, optional Bollinger Bands, and
    stacked panels for volume, RSI and MACD.

    Args:
        table: output of analysis.technical.add_indicators (OHLC + indicators).
        sma_windows: which SMA lines to draw (each must be in the table).
        bollinger: shade the Bollinger Bands behind the candles.
        panels: any of "volume", "rsi", "macd", drawn in that order below.
        incomplete_bar: date of a live, unfinished bar to mark on the chart.
    """
    unknown = [p for p in panels if p not in PANELS]
    if unknown:
        raise ValueError(f"Unknown panel(s) {unknown}. Choose from {PANELS}.")
    missing = [f"SMA {w}" for w in sma_windows if f"SMA {w}" not in table.columns]
    if missing:
        raise KeyError(f"Table is missing {missing}. Use add_indicators() first.")

    rows = 1 + len(panels)
    heights = [0.55] + [0.45 / len(panels)] * len(panels) if panels else [1.0]
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=heights,
                        subplot_titles=[None] + [_PANEL_TITLES[p] for p in panels])

    # Bollinger Bands first, so they sit behind the candles.
    if bollinger and {"BB Upper", "BB Lower"} <= set(table.columns):
        band = f"Bollinger ({BOLLINGER_WINDOW}, {BOLLINGER_NUM_STD:g})"
        fig.add_trace(go.Scatter(x=table.index, y=table["BB Upper"], name=band,
                                 legendgroup="bb", line=dict(color=theme.neutral, width=_THIN),
                                 hovertemplate="%{y:,.2f}"), row=1, col=1)
        fig.add_trace(go.Scatter(x=table.index, y=table["BB Lower"], name=band,
                                 legendgroup="bb", showlegend=False, fill="tonexty",
                                 fillcolor=theme.neutral_fill,
                                 line=dict(color=theme.neutral, width=_THIN),
                                 hovertemplate="%{y:,.2f}"), row=1, col=1)

    # Rising candles hollow, falling candles filled: direction is readable
    # without relying on colour alone.
    fig.add_trace(go.Candlestick(
        x=table.index, open=table["Open"], high=table["High"], low=table["Low"],
        close=table["Close"], name=ticker,
        increasing=dict(line=dict(color=theme.up, width=1), fillcolor="rgba(0,0,0,0)"),
        decreasing=dict(line=dict(color=theme.down, width=1), fillcolor=theme.down),
    ), row=1, col=1)

    for i, window in enumerate(sma_windows):
        color = theme.sma_colors[i % len(theme.sma_colors)]
        name = f"SMA {window}"
        fig.add_trace(go.Scatter(x=table.index, y=table[name], name=name,
                                 line=dict(color=color, width=_LINE),
                                 hovertemplate="%{y:,.2f}"), row=1, col=1)
        _end_label(fig, table[name], name, color, theme, row=1, col=1)

    for r, panel in enumerate(panels, start=2):
        if panel == "volume":
            _add_volume(fig, table, theme, r)
        elif panel == "rsi":
            _add_rsi(fig, table, theme, r)
        elif panel == "macd":
            _add_macd(fig, table, theme, r)

    if incomplete_bar is not None and incomplete_bar in table.index:
        fig.add_annotation(x=incomplete_bar, y=float(table.at[incomplete_bar, "High"]),
                           text="Live, not final", showarrow=True, arrowhead=0,
                           ax=0, ay=-28, font=dict(size=11, color=theme.text),
                           arrowcolor=theme.text_secondary, row=1, col=1)

    _style(fig, theme, None, height or (420 + 150 * len(panels)))
    fig.update_xaxes(rangebreaks=_date_breaks(table.index, interval))
    fig.update_xaxes(rangeslider_visible=False)
    fig.update_yaxes(title_text="Price (₹)", tickformat=",.0f", row=1, col=1)
    # Subplot titles are annotations too: make them left-aligned and quiet.
    for ann in fig.layout.annotations:
        if ann.text in _PANEL_TITLES.values():
            ann.update(x=0, xanchor="left", font=dict(size=12, color=theme.text_secondary))
    return fig


def _add_volume(fig: go.Figure, table: pd.DataFrame, theme: Theme, row: int) -> None:
    fig.add_trace(go.Bar(x=table.index, y=table["Volume"], name="Volume",
                         marker=dict(color=theme.neutral, line=dict(width=0)),
                         showlegend=False, hovertemplate="%{y:,.0f}"), row=row, col=1)
    fig.update_yaxes(tickformat="~s", row=row, col=1)


def _add_rsi(fig: go.Figure, table: pd.DataFrame, theme: Theme, row: int) -> None:
    column = f"RSI {RSI_PERIOD}"
    fig.add_hrect(y0=RSI_OVERSOLD, y1=RSI_OVERBOUGHT, fillcolor=theme.neutral_fill,
                  line_width=0, row=row, col=1)
    for level in (RSI_OVERSOLD, RSI_OVERBOUGHT):
        fig.add_hline(y=level, line=dict(color=theme.neutral, width=_THIN), row=row, col=1)
    fig.add_trace(go.Scatter(x=table.index, y=table[column], name=column, showlegend=False,
                             line=dict(color=theme.series[0], width=_LINE),
                             hovertemplate="%{y:.1f}"), row=row, col=1)
    fig.update_yaxes(range=[0, 100], tickvals=[RSI_OVERSOLD, 50, RSI_OVERBOUGHT],
                     row=row, col=1)


def _add_macd(fig: go.Figure, table: pd.DataFrame, theme: Theme, row: int) -> None:
    hist = table["MACD Histogram"]
    colors = np.where(hist >= 0, theme.up, theme.down)
    fig.add_trace(go.Bar(x=table.index, y=hist, name="Histogram", showlegend=False,
                         marker=dict(color=colors, line=dict(width=0)),
                         hovertemplate="%{y:+.2f}"), row=row, col=1)
    fig.add_trace(go.Scatter(x=table.index, y=table["MACD"], name="MACD", showlegend=False,
                             line=dict(color=theme.series[0], width=_LINE),
                             hovertemplate="%{y:.2f}"), row=row, col=1)
    fig.add_trace(go.Scatter(x=table.index, y=table["MACD Signal"], name="Signal",
                             showlegend=False, line=dict(color=theme.series[1], width=_LINE),
                             hovertemplate="%{y:.2f}"), row=row, col=1)
    _end_label(fig, table["MACD"], "MACD", theme.series[0], theme, row=row, col=1)
    _end_label(fig, table["MACD Signal"], "Signal", theme.series[1], theme, row=row, col=1)


# --------------------------------------------------------------------------- #
# Single stock: risk and returns
# --------------------------------------------------------------------------- #
def drawdown_chart(drawdown: pd.Series, theme: Theme = LIGHT, interval: str = "1d",
                   title: str | None = "Drawdown: distance below the previous high",
                   height: int = 320) -> go.Figure:
    """Area chart of drawdown (0 at a new high, negative below it)."""
    fig = go.Figure(go.Scatter(
        x=drawdown.index, y=drawdown, name="Drawdown", fill="tozeroy",
        line=dict(color=theme.down, width=_THIN), fillcolor=_alpha(theme.down, 0.25),
        hovertemplate="%{y:.1%}<extra></extra>"))
    worst = drawdown.idxmin()
    fig.add_annotation(x=worst, y=float(drawdown.min()), text=f"Worst {drawdown.min():.1%}",
                       showarrow=True, arrowhead=0, ax=0, ay=24,
                       font=dict(size=11, color=theme.text), arrowcolor=theme.text_secondary)
    _style(fig, theme, title, height)
    fig.update_xaxes(rangebreaks=_date_breaks(drawdown.index, interval))
    fig.update_yaxes(tickformat=".0%")
    return fig


def rolling_volatility_chart(volatility: pd.Series, theme: Theme = LIGHT,
                             average: float | None = None, interval: str = "1d",
                             title: str | None = "Rolling volatility (annualised)",
                             height: int = 320) -> go.Figure:
    """Line of rolling annualised volatility, with the full-period figure as a reference."""
    fig = go.Figure(go.Scatter(x=volatility.index, y=volatility, name="Rolling volatility",
                               line=dict(color=theme.series[0], width=_LINE),
                               hovertemplate="%{y:.1%}<extra></extra>"))
    if average is not None:
        fig.add_hline(y=average, line=dict(color=theme.neutral, width=_THIN, dash="dash"))
        # The label goes above the plot (top right, on the title line) rather
        # than on the line itself, where the volatility curve can run through it.
        fig.add_annotation(text=f"Dashed line: whole period {average:.1%}", xref="paper",
                           yref="paper", x=1, y=1, xanchor="right", yanchor="bottom",
                           showarrow=False,
                           font=dict(size=11, color=theme.text_secondary))
    _style(fig, theme, title, height)
    fig.update_xaxes(rangebreaks=_date_breaks(volatility.index, interval))
    fig.update_yaxes(tickformat=".0%", rangemode="tozero")
    return fig


def returns_histogram(returns: pd.Series, theme: Theme = LIGHT, interval: str = "1d",
                      bins: int = 50, height: int = 320) -> go.Figure:
    """How often each size of daily (or weekly) return happened."""
    unit = "daily" if interval == "1d" else "weekly"
    fig = go.Figure(go.Histogram(
        x=returns, nbinsx=bins, name=f"{unit.title()} returns",
        marker=dict(color=theme.series[0], line=dict(width=0)),
        hovertemplate="%{x}<br>%{y} " + ("days" if interval == "1d" else "weeks")
                      + "<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=theme.neutral, width=_THIN))
    _style(fig, theme, f"Distribution of {unit} returns", height, hovermode="closest")
    fig.update_layout(bargap=0.08)
    fig.update_xaxes(tickformat=".0%", title_text=f"{unit.title()} return")
    fig.update_yaxes(title_text="Count")
    return fig


# --------------------------------------------------------------------------- #
# Several stocks
# --------------------------------------------------------------------------- #
def price_area_chart(prices: pd.Series, name: str, theme: Theme = LIGHT,
                     interval: str = "1d", height: int = 300) -> go.Figure:
    """
    A compact price line with a soft fill, for overview cards (the Home page).

    The colour says the direction over the whole period: teal if the last
    price is at or above the first, red if below. The dotted grey line marks
    the starting price, so "above the line" means "up since the start".
    """
    prices = prices.dropna()
    if prices.empty:
        raise ValueError("No prices to draw.")
    rising = prices.iloc[-1] >= prices.iloc[0]
    color = theme.up if rising else theme.down
    fig = go.Figure(go.Scatter(
        x=prices.index, y=prices.values, name=name, mode="lines",
        line=dict(color=color, width=_LINE), fill="tozeroy",
        fillcolor=_alpha(color, 0.10), hovertemplate="%{y:,.2f}<extra></extra>"))
    fig.add_hline(y=float(prices.iloc[0]),
                  line=dict(color=theme.neutral, width=_THIN, dash="dot"))
    _style(fig, theme, None, height, hovermode="x")
    pad = (prices.max() - prices.min()) * 0.08 or prices.max() * 0.01
    fig.update_yaxes(range=[prices.min() - pad, prices.max() + pad], tickformat=",.0f")
    fig.update_xaxes(rangebreaks=_date_breaks(prices.index, interval), showline=False)
    fig.update_layout(showlegend=False, margin=dict(l=56, r=24, t=16, b=32))
    return fig


def growth_chart(normalized: pd.DataFrame, colors: dict[str, str], theme: Theme = LIGHT,
                 benchmark: str | None = None, interval: str = "1d",
                 title: str | None = None, height: int = 440) -> go.Figure:
    """
    Every stock rebased to 100 on the first shared date (output of
    analysis.comparison.normalize_prices). The benchmark is drawn in grey.
    """
    fig = go.Figure()
    fig.add_hline(y=NORMALIZE_BASE, line=dict(color=theme.grid, width=_THIN))
    for name in normalized.columns:
        is_bench = name == benchmark
        color = theme.neutral if is_bench else colors[name]
        label = f"{name} (benchmark)" if is_bench else name
        fig.add_trace(go.Scatter(
            x=normalized.index, y=normalized[name], name=label,
            line=dict(color=color, width=_LINE + (0.6 if is_bench else 0)),
            hovertemplate="%{y:.1f}"))
        if len(normalized.columns) <= 4:
            _end_label(fig, normalized[name], name, color, theme)
    _style(fig, theme, title or f"Growth of {NORMALIZE_BASE:g} (rebased on the first shared date)",
           height)
    fig.update_xaxes(rangebreaks=_date_breaks(normalized.index, interval))
    fig.update_yaxes(tickformat=".0f")
    return fig


def relative_performance_chart(relative: pd.DataFrame, colors: dict[str, str],
                               benchmark: str, theme: Theme = LIGHT, interval: str = "1d",
                               height: int = 360) -> go.Figure:
    """Each stock's lead (+) or lag (-) versus the benchmark over time."""
    fig = go.Figure()
    fig.add_hline(y=0, line=dict(color=theme.neutral, width=_THIN))
    for name in relative.columns:
        fig.add_trace(go.Scatter(x=relative.index, y=relative[name], name=name,
                                 line=dict(color=colors[name], width=_LINE),
                                 hovertemplate="%{y:+.1%}"))
    _style(fig, theme, f"Ahead of (+) or behind (-) {benchmark}", height)
    fig.update_xaxes(rangebreaks=_date_breaks(relative.index, interval))
    fig.update_yaxes(tickformat="+.0%")
    return fig


def correlation_heatmap(matrix: pd.DataFrame, theme: Theme = LIGHT,
                        title: str | None = "Correlation of returns",
                        height: int | None = None) -> go.Figure:
    """
    Correlation matrix as a heatmap on a fixed -1 to +1 diverging scale, so
    grey always means "no relationship" whatever the data.
    """
    neg, mid, pos = theme.diverging
    n = len(matrix)
    fig = go.Figure(go.Heatmap(
        z=matrix.values, x=list(matrix.columns), y=list(matrix.index),
        zmin=-1, zmax=1, zmid=0,
        colorscale=[[0.0, neg], [0.5, mid], [1.0, pos]],
        text=np.round(matrix.values, 2), texttemplate="%{text:.2f}",
        textfont=dict(size=12),
        xgap=2, ygap=2,
        colorbar=dict(title=dict(text="r"), tickvals=[-1, -0.5, 0, 0.5, 1],
                      tickfont=dict(color=theme.text_secondary), outlinewidth=0),
        hovertemplate="%{y} vs %{x}: %{z:.2f}<extra></extra>"))
    _style(fig, theme, title, height or max(320, 90 + 56 * n), hovermode="closest")
    fig.update_xaxes(showgrid=False, showline=False, ticks="", side="bottom")
    fig.update_yaxes(showgrid=False, showline=False, ticks="", autorange="reversed")
    return fig


def rolling_correlation_chart(correlation: pd.Series, label: str, theme: Theme = LIGHT,
                              interval: str = "1d", height: int = 320) -> go.Figure:
    """Rolling correlation of one pair, on a fixed -1 to +1 scale."""
    fig = go.Figure(go.Scatter(x=correlation.index, y=correlation, name=label,
                               line=dict(color=theme.series[0], width=_LINE),
                               hovertemplate="%{y:.2f}<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=theme.neutral, width=_THIN))
    _style(fig, theme, f"Rolling correlation: {label}", height)
    fig.update_xaxes(rangebreaks=_date_breaks(correlation.index, interval))
    fig.update_yaxes(range=[-1, 1], tickvals=[-1, -0.5, 0, 0.5, 1])
    return fig


def _alpha(hex_color: str, alpha: float) -> str:
    """'#rrggbb' -> 'rgba(r, g, b, alpha)' for translucent fills."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha})"


# --------------------------------------------------------------------------- #
# Strategy lab (backtests)
# --------------------------------------------------------------------------- #
_OSCILLATORS = ("RSI", "MACD")          # indicator names that are not on the price scale


def equity_chart(curves: dict[str, pd.Series], capital: float, theme: Theme = LIGHT,
                 interval: str = "1d", height: int = 400) -> go.Figure:
    """
    Account value over time for each backtest (first = strategy, others grey).

    The starting capital is drawn as a reference line, so "above the line"
    means the account made money.
    """
    fig = go.Figure()
    fig.add_hline(y=capital, line=dict(color=theme.grid, width=_THIN))
    for i, (name, curve) in enumerate(curves.items()):
        color = theme.series[0] if i == 0 else theme.neutral
        fig.add_trace(go.Scatter(x=curve.index, y=curve, name=name,
                                 line=dict(color=color, width=_LINE + (0.4 if i == 0 else 0)),
                                 hovertemplate="₹%{y:,.0f}"))
        _end_label(fig, curve, name, color, theme)
    _style(fig, theme, f"Value of ₹{capital:,.0f} invested", height)
    first = next(iter(curves.values()))
    fig.update_xaxes(rangebreaks=_date_breaks(first.index, interval))
    fig.update_yaxes(tickprefix="₹", tickformat=",.0f")
    return fig


def drawdown_comparison_chart(drawdowns: dict[str, pd.Series], theme: Theme = LIGHT,
                              interval: str = "1d", height: int = 300) -> go.Figure:
    """Drawdown of each account: how far below its previous high it was."""
    fig = go.Figure()
    for i, (name, dd) in enumerate(drawdowns.items()):
        color = theme.series[0] if i == 0 else theme.neutral
        fig.add_trace(go.Scatter(
            x=dd.index, y=dd, name=name,
            line=dict(color=color, width=_LINE if i == 0 else _THIN + 0.4),
            hovertemplate="%{y:.1%}"))
    fig.add_hline(y=0, line=dict(color=theme.neutral, width=_THIN))
    _style(fig, theme, "Drawdown: distance below the account's previous high", height)
    fig.update_xaxes(rangebreaks=_date_breaks(next(iter(drawdowns.values())).index, interval))
    fig.update_yaxes(tickformat=".0%")
    return fig


def trades_chart(ohlc: pd.DataFrame, trades: pd.DataFrame, indicators: pd.DataFrame,
                 ticker: str, theme: Theme = LIGHT, interval: str = "1d",
                 height: int | None = None) -> go.Figure:
    """
    Close price with the strategy's indicator lines and every buy and sell.

    Buys are upward triangles below the price, sells downward triangles above:
    shape and position tell them apart, colour only helps. Oscillators (RSI,
    MACD) get their own panel because they are not measured in rupees.
    """
    price_cols = [c for c in indicators.columns if not c.startswith(_OSCILLATORS)]
    osc_cols = [c for c in indicators.columns if c.startswith(_OSCILLATORS)]
    rows = 2 if osc_cols else 1
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.04,
                        row_heights=[0.7, 0.3] if osc_cols else [1.0])

    fig.add_trace(go.Scatter(x=ohlc.index, y=ohlc["Close"], name=ticker,
                             line=dict(color=theme.text_secondary, width=_THIN + 0.2),
                             hovertemplate="₹%{y:,.2f}"), row=1, col=1)
    for i, col in enumerate(price_cols):
        color = theme.series[(i + 1) % len(theme.series)]
        fig.add_trace(go.Scatter(x=indicators.index, y=indicators[col], name=col,
                                 line=dict(color=color, width=_THIN + 0.4),
                                 hovertemplate="%{y:,.2f}"), row=1, col=1)
    for i, col in enumerate(osc_cols):
        fig.add_trace(go.Scatter(x=indicators.index, y=indicators[col], name=col,
                                 line=dict(color=theme.series[i % len(theme.series)],
                                           width=_LINE),
                                 hovertemplate="%{y:.2f}"), row=2, col=1)

    span = float(ohlc["Close"].max() - ohlc["Close"].min()) or 1.0
    offset = span * 0.03
    if len(trades):
        buys = trades.set_index("Entry date")
        fig.add_trace(go.Scatter(
            x=buys.index, y=ohlc["Close"].reindex(buys.index) - offset, mode="markers",
            name="Buy", marker=dict(symbol="triangle-up", size=11, color=theme.up,
                                    line=dict(width=1, color=theme.text)),
            customdata=buys["Entry price"], hovertemplate="Buy ₹%{customdata:,.2f}"),
            row=1, col=1)
        sells = trades[trades["Status"] == "Closed"].set_index("Exit date")
        if len(sells):
            fig.add_trace(go.Scatter(
                x=sells.index, y=ohlc["Close"].reindex(sells.index) + offset, mode="markers",
                name="Sell", marker=dict(symbol="triangle-down", size=11, color=theme.down,
                                         line=dict(width=1, color=theme.text)),
                customdata=sells["Exit price"], hovertemplate="Sell ₹%{customdata:,.2f}"),
                row=1, col=1)

    _style(fig, theme, None, height or (520 if osc_cols else 420))
    fig.update_xaxes(rangebreaks=_date_breaks(ohlc.index, interval))
    fig.update_yaxes(title_text="Price (₹)", tickformat=",.0f", row=1, col=1)
    return fig


# --------------------------------------------------------------------------- #
# Fundamentals (Stage 2)
# --------------------------------------------------------------------------- #
CRORE = 1e7       # 1 crore = 1,00,00,000 rupees, the unit Indian results use


def financials_bar_chart(table: pd.DataFrame, theme: Theme = LIGHT, title: str | None = None,
                         in_crore: bool = True, height: int = 340) -> go.Figure:
    """
    Line items over fiscal periods as grouped bars (output of
    analysis.fundamentals.statement_trend; one column per item).

    Bars start at zero, so their heights compare honestly. With one item,
    loss periods are drawn in the "down" colour and labelled "loss" in the
    tooltip, so colour is never the only sign. A missing period is a gap,
    never a zero bar.
    """
    if table.empty:
        raise ValueError("No financial data to draw.")
    fig = go.Figure()
    scale = CRORE if in_crore else 1.0
    unit = "Rs cr" if in_crore else "Rs"
    single = len(table.columns) == 1
    for i, column in enumerate(table.columns):
        values = table[column] / scale
        if single:
            colors = [theme.down if v < 0 else theme.primary for v in values.fillna(0)]
            sign = ["loss" if v < 0 else "" for v in values.fillna(0)]
        else:
            colors, sign = theme.series[i % len(theme.series)], [""] * len(values)
        fig.add_trace(go.Bar(
            x=list(table.index), y=values, name=column, marker_color=colors,
            customdata=sign,
            hovertemplate=f"{column}: %{{y:,.2f}} {unit} %{{customdata}}<extra></extra>"))
    _style(fig, theme, title, height, hovermode="x unified")
    fig.update_layout(barmode="group", bargap=0.25, showlegend=not single)
    fig.update_yaxes(title_text=unit, tickformat=",.0f" if in_crore else ",.2f",
                     zeroline=True, zerolinecolor=theme.neutral)
    fig.update_xaxes(type="category", showgrid=False)
    return fig


def margin_chart(margins: pd.DataFrame, theme: Theme = LIGHT,
                 title: str = "Profit margins", height: int = 320) -> go.Figure:
    """Margins (fractions) per fiscal period as lines with markers."""
    if margins.empty:
        raise ValueError("No margins to draw.")
    fig = go.Figure()
    for i, column in enumerate(margins.columns):
        fig.add_trace(go.Scatter(x=list(margins.index), y=margins[column], name=column,
                                 mode="lines+markers",
                                 line=dict(color=theme.series[i % len(theme.series)],
                                           width=_LINE),
                                 hovertemplate=f"{column}: %{{y:.1%}}<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=theme.neutral, width=_THIN))
    _style(fig, theme, title, height)
    fig.update_yaxes(tickformat=".0%", rangemode="tozero")
    fig.update_xaxes(type="category", showgrid=False)
    return fig


# --------------------------------------------------------------------------- #
# Market overview
# --------------------------------------------------------------------------- #
def returns_bar_chart(returns: pd.Series, theme: Theme = LIGHT, title: str | None = None,
                      height: int | None = None) -> go.Figure:
    """
    Horizontal bars of returns (fractions), one per name, best at the top.

    Rises use the up colour and falls the down colour, and every bar carries
    its signed value as text, so colour is never the only sign.
    """
    returns = returns.dropna()
    if returns.empty:
        raise ValueError("No returns to draw.")
    ordered = returns.sort_values()          # Plotly draws the first bar at the bottom
    colors = [theme.up if v >= 0 else theme.down for v in ordered]
    fig = go.Figure(go.Bar(
        x=ordered.values, y=list(ordered.index), orientation="h", marker_color=colors,
        text=[f"{v:+.1%}" for v in ordered], textposition="outside", cliponaxis=False,
        textfont=dict(color=theme.text, size=11),
        hovertemplate="%{y}: %{x:+.2%}<extra></extra>"))
    _style(fig, theme, title, height or max(220, 28 * len(ordered) + 60), hovermode="closest")
    # Leave room past the longest bar on each side, so the value labels
    # never run into the axis labels or off the chart.
    low, high = min(float(ordered.min()), 0.0), max(float(ordered.max()), 0.0)
    pad = 0.22 * ((high - low) or 0.01)
    fig.update_xaxes(tickformat="+.0%", zeroline=True, zerolinecolor=theme.neutral,
                     showgrid=True, range=[low - (pad if low < 0 else 0),
                                           high + (pad if high > 0 else 0)])
    fig.update_yaxes(showgrid=False)
    fig.update_layout(margin=dict(l=8, r=48, t=48 if title else 16, b=32), bargap=0.3)
    return fig


def breadth_chart(advancing: int, declining: int, unchanged: int,
                  theme: Theme = LIGHT, height: int = 90) -> go.Figure:
    """One stacked bar: how many stocks rose, stayed flat and fell."""
    total = advancing + declining + unchanged
    if total == 0:
        raise ValueError("No stocks to draw.")
    fig = go.Figure()
    for label, count, color in (("Rising", advancing, theme.up),
                                ("Unchanged", unchanged, theme.neutral),
                                ("Falling", declining, theme.down)):
        fig.add_trace(go.Bar(
            x=[count], y=[""], orientation="h", name=f"{label} {count:,}",
            marker_color=color, text=[f"{label} {count:,}" if count / total > 0.08 else ""],
            textposition="inside", insidetextanchor="middle",
            textfont=dict(color="#ffffff", size=12),
            hovertemplate=f"{label}: {count:,} ({count / total:.0%})<extra></extra>"))
    _style(fig, theme, None, height, hovermode="closest")
    # No legend: the bars carry their own labels, and the page prints all three counts.
    fig.update_layout(barmode="stack", showlegend=False, margin=dict(l=8, r=8, t=8, b=8),
                      bargap=0.1)
    fig.update_xaxes(visible=False, range=[0, total])
    fig.update_yaxes(visible=False)
    return fig


# --------------------------------------------------------------------------- #
# Portfolio
# --------------------------------------------------------------------------- #
def portfolio_value_chart(history: pd.DataFrame, theme: Theme = LIGHT,
                          title: str | None = "Portfolio value", height: int = 360
                          ) -> go.Figure:
    """Market value (filled line) against net money invested (step line), in rupees."""
    if history.empty:
        raise ValueError("No portfolio history to draw.")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=history.index, y=history["value"], name="Market value",
                             mode="lines", line=dict(color=theme.primary, width=2),
                             fill="tozeroy", fillcolor=_alpha(theme.primary, 0.12),
                             hovertemplate="Value: ₹%{y:,.0f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=history.index, y=history["invested"], name="Net invested",
                             mode="lines", line=dict(color=theme.neutral, width=1.5,
                                                     dash="dot", shape="hv"),
                             hovertemplate="Invested: ₹%{y:,.0f}<extra></extra>"))
    _style(fig, theme, title, height)
    fig.update_yaxes(tickprefix="₹", tickformat=",.0f")
    return fig


def allocation_chart(weights: pd.Series, theme: Theme = LIGHT, title: str | None = None,
                     height: int | None = None) -> go.Figure:
    """Horizontal bars of portfolio weights (fractions), largest at the top, labelled in %."""
    weights = weights.dropna()
    if weights.empty:
        raise ValueError("No weights to draw.")
    ordered = weights.sort_values()
    fig = go.Figure(go.Bar(
        x=ordered.values, y=list(ordered.index), orientation="h",
        marker_color=theme.primary, text=[f"{w:.1%}" for w in ordered],
        textposition="outside", cliponaxis=False, textfont=dict(color=theme.text, size=11),
        hovertemplate="%{y}: %{x:.1%}<extra></extra>"))
    _style(fig, theme, title, height or max(200, 30 * len(ordered) + 60), hovermode="closest")
    fig.update_xaxes(tickformat=".0%", range=[0, float(ordered.max()) * 1.25], showgrid=True)
    fig.update_yaxes(showgrid=False)
    fig.update_layout(margin=dict(l=8, r=40, t=48 if title else 16, b=32), bargap=0.3)
    return fig


# --------------------------------------------------------------------------- #
# Strategy validation (Stage 6)
# --------------------------------------------------------------------------- #
def _gain_loss_scale(theme: Theme) -> list[list]:
    """Red for losses, neutral at 0, teal for gains (the up/down colours)."""
    return [[0.0, theme.down], [0.5, theme.diverging[1]], [1.0, theme.up]]


def _symmetric_limit(values: np.ndarray) -> float:
    finite = np.abs(values[np.isfinite(values)])
    return float(finite.max()) if finite.size and finite.max() > 0 else 1.0


def monthly_returns_heatmap(table: pd.DataFrame, theme: Theme = LIGHT,
                            title: str | None = "Monthly returns",
                            height: int | None = None) -> go.Figure:
    """
    Year x month return table (analysis.validation.monthly_returns) as a heatmap.

    The colour scale is symmetric around 0 so a -5% month is exactly as red as
    a +5% month is teal. The Year column is left out of the colours (it would
    dwarf the months) and shown as text on the right instead.
    """
    months = table.drop(columns="Year", errors="ignore")
    z = months.to_numpy(dtype=float)
    limit = _symmetric_limit(z)
    text = np.where(np.isfinite(z), np.char.mod("%+.1f%%", np.nan_to_num(z) * 100), "")
    years = [str(y) for y in table.index]
    fig = go.Figure(go.Heatmap(
        z=z, x=list(months.columns), y=years, zmin=-limit, zmax=limit, zmid=0,
        colorscale=_gain_loss_scale(theme), text=text, texttemplate="%{text}",
        textfont=dict(size=11), xgap=2, ygap=2, showscale=False,
        hovertemplate="%{x} %{y}: %{z:+.2%}<extra></extra>"))
    if "Year" in table.columns:
        # y is the row's position: on a category axis a string like "2024"
        # would be read as the number 2024 and stretch the axis.
        for row, value in enumerate(table["Year"]):
            if np.isfinite(value):
                fig.add_annotation(x=1.0, xref="paper", xanchor="left", y=row, yref="y",
                                   text=f"<b>{value:+.1%}</b>", showarrow=False,
                                   xshift=8, font=dict(color=theme.up if value >= 0
                                                       else theme.down))
    _style(fig, theme, title, height or max(220, 90 + 40 * len(years)), hovermode="closest")
    fig.update_layout(margin=dict(r=100))
    fig.update_xaxes(showgrid=False, showline=False, ticks="", side="top")
    fig.update_yaxes(showgrid=False, showline=False, ticks="", autorange="reversed",
                     type="category")
    return fig


def sensitivity_heatmap(table: pd.DataFrame, metric_label: str, percent: bool,
                        current: tuple[float, float] | None = None,
                        theme: Theme = LIGHT, title: str | None = None,
                        height: int | None = None) -> go.Figure:
    """
    Metric for every pair of parameter values (analysis.validation.sensitivity_grid).

    Blank cells are combinations the strategy does not allow (e.g. fast >= slow).
    The user's own setting gets an outline so they can see where it sits: alone
    on a bright island (fragile) or inside a broad patch of similar colour
    (robust).
    """
    z = table.to_numpy(dtype=float)
    limit = _symmetric_limit(z)
    x = [f"{v:g}" for v in table.columns]
    y = [f"{v:g}" for v in table.index]
    fmt = "%+.1f%%" if percent else "%.2f"
    scale = 100 if percent else 1
    text = np.where(np.isfinite(z), np.char.mod(fmt, np.nan_to_num(z) * scale), "")
    hover_value = "%{z:+.2%}" if percent else "%{z:.2f}"
    fig = go.Figure(go.Heatmap(
        z=z, x=x, y=y, zmin=-limit, zmax=limit, zmid=0,
        colorscale=_gain_loss_scale(theme), text=text, texttemplate="%{text}",
        textfont=dict(size=11), xgap=2, ygap=2, hoverongaps=False,
        colorbar=dict(outlinewidth=0,
                      tickformat="+.0%" if percent else ".1f",
                      tickfont=dict(color=theme.text_secondary)),
        hovertemplate=(f"{table.columns.name}: %{{x}}<br>{table.index.name}: %{{y}}<br>"
                       f"{metric_label}: {hover_value}<extra></extra>")))
    if current is not None:
        cx, cy = f"{current[0]:g}", f"{current[1]:g}"
        if cx in x and cy in y:
            i, j = x.index(cx), y.index(cy)
            fig.add_shape(type="rect", x0=i - 0.5, x1=i + 0.5, y0=j - 0.5, y1=j + 0.5,
                          line=dict(color=theme.text, width=2.5))
    _style(fig, theme, title, height or max(320, 110 + 34 * len(y)), hovermode="closest")
    fig.update_xaxes(title_text=table.columns.name, showgrid=False, showline=False, ticks="",
                     type="category")
    fig.update_yaxes(title_text=table.index.name, showgrid=False, showline=False, ticks="",
                     type="category")
    return fig
