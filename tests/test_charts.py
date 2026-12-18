"""
Tests for the Phase 5 chart builders and colour helpers (all offline).

The price tables are hand-written fixtures, not market data. We check the
structure of each figure (which traces, which panels, which settings) rather
than pixels.
"""

import numpy as np
import pandas as pd
import pytest

from analysis.technical import add_indicators
from visualization.charts import (
    correlation_heatmap,
    drawdown_chart,
    growth_chart,
    price_chart,
    returns_histogram,
    rolling_correlation_chart,
    rolling_volatility_chart,
    trading_day_gaps,
)
from visualization.theme import DARK, LIGHT, assign_colors


def ohlc_fixture(bars: int = 260) -> pd.DataFrame:
    """A smooth zig-zag price path on business days, enough for SMA 200."""
    dates = pd.bdate_range("2025-01-01", periods=bars)
    close = 100 + 10 * np.sin(np.arange(bars) / 15) + np.arange(bars) * 0.05
    return pd.DataFrame({
        "Open": close - 0.5, "High": close + 1, "Low": close - 1, "Close": close,
        "Adj Close": close, "Volume": np.full(bars, 1000.0),
    }, index=pd.DatetimeIndex(dates, name="Date"))


TABLE = add_indicators(ohlc_fixture())


# --------------------------------------------------------------------------- #
# Date gaps
# --------------------------------------------------------------------------- #
def test_trading_day_gaps_finds_missing_weekdays_only():
    # Fri 3rd, Mon 6th, Wed 8th: Tue 7th is a missing weekday; the weekend is not "missing".
    idx = pd.DatetimeIndex(["2025-01-03", "2025-01-06", "2025-01-08"])
    assert trading_day_gaps(idx) == ["2025-01-07"]
    assert trading_day_gaps(pd.DatetimeIndex([])) == []


# --------------------------------------------------------------------------- #
# Price chart
# --------------------------------------------------------------------------- #
def test_price_chart_has_one_panel_per_section():
    fig = price_chart(TABLE, "TEST", sma_windows=(20, 50), panels=("volume", "rsi", "macd"))
    types = [t.type for t in fig.data]
    assert types.count("candlestick") == 1
    names = [t.name for t in fig.data]
    assert {"SMA 20", "SMA 50", "Volume", "RSI 14", "MACD", "Signal"} <= set(names)
    # Four stacked panels -> four y-axes, each trace on exactly one of them.
    yaxes = {t.yaxis for t in fig.data}
    assert yaxes == {"y", "y2", "y3", "y4"}


def test_price_chart_never_uses_a_second_y_axis_on_one_panel():
    fig = price_chart(TABLE, "TEST")
    for axis in fig.layout:
        if axis.startswith("yaxis"):
            assert fig.layout[axis].overlaying is None


def test_price_chart_without_panels_or_smas():
    fig = price_chart(TABLE, "TEST", sma_windows=(), panels=())
    assert [t.type for t in fig.data] == ["candlestick"]


def test_price_chart_bollinger_adds_a_shaded_band():
    fig = price_chart(TABLE, "TEST", bollinger=True, panels=())
    band = [t for t in fig.data if t.legendgroup == "bb"]
    assert len(band) == 2 and band[1].fill == "tonexty"


def test_price_chart_hides_weekends_for_daily_bars_only():
    daily = price_chart(TABLE, "TEST", interval="1d", panels=())
    assert daily.layout.xaxis.rangebreaks[0].bounds == ("sat", "mon")
    weekly = price_chart(TABLE, "TEST", interval="1wk", panels=())
    assert not weekly.layout.xaxis.rangebreaks


def test_price_chart_marks_a_live_bar():
    last = TABLE.index[-1]
    fig = price_chart(TABLE, "TEST", panels=(), incomplete_bar=last)
    assert any(a.text == "Live, not final" for a in fig.layout.annotations)


def test_rising_candles_hollow_falling_filled():
    fig = price_chart(TABLE, "TEST", panels=(), theme=DARK)
    candle = fig.data[0]
    assert candle.increasing.fillcolor == "rgba(0,0,0,0)"
    assert candle.decreasing.fillcolor == DARK.down


@pytest.mark.parametrize("kwargs, error", [
    ({"panels": ("volume", "obv")}, ValueError),
    ({"sma_windows": (30,)}, KeyError),
])
def test_price_chart_rejects_bad_options(kwargs, error):
    with pytest.raises(error):
        price_chart(TABLE, "TEST", **kwargs)


# --------------------------------------------------------------------------- #
# Other charts
# --------------------------------------------------------------------------- #
def test_risk_charts_build_with_expected_traces():
    prices = TABLE["Adj Close"]
    dd = prices / prices.cummax() - 1
    fig = drawdown_chart(dd)
    assert fig.data[0].fill == "tozeroy"
    assert any("Worst" in a.text for a in fig.layout.annotations)

    returns = prices.pct_change().dropna()
    vol = returns.rolling(21).std() * np.sqrt(252)
    assert rolling_volatility_chart(vol, average=0.2).data[0].type == "scatter"
    assert returns_histogram(returns).data[0].type == "histogram"


def test_growth_chart_draws_benchmark_in_neutral_grey():
    prices = pd.DataFrame({"A": [100, 110, 120], "NIFTY 50": [100, 101, 102]},
                          index=pd.bdate_range("2025-01-01", periods=3))
    colors, _ = assign_colors(["A"], LIGHT)
    fig = growth_chart(prices, colors, LIGHT, benchmark="NIFTY 50")
    lines = {t.name: t.line.color for t in fig.data}
    assert lines["A"] == LIGHT.series[0]
    assert lines["NIFTY 50 (benchmark)"] == LIGHT.neutral


def test_correlation_heatmap_uses_fixed_diverging_scale():
    matrix = pd.DataFrame([[1.0, 0.3], [0.3, 1.0]], index=["A", "B"], columns=["A", "B"])
    heat = correlation_heatmap(matrix).data[0]
    assert (heat.zmin, heat.zmax, heat.zmid) == (-1, 1, 0)
    assert heat.colorscale[1][1] == LIGHT.diverging[1]       # grey in the middle


def test_rolling_correlation_chart_axis_is_fixed():
    series = pd.Series([0.2, 0.4, 0.5], index=pd.bdate_range("2025-01-01", periods=3))
    fig = rolling_correlation_chart(series, "A vs B")
    assert tuple(fig.layout.yaxis.range) == (-1, 1)


# --------------------------------------------------------------------------- #
# Colours
# --------------------------------------------------------------------------- #
def test_assign_colors_keeps_each_stock_colour_when_another_is_removed():
    colors, slots = assign_colors(["RELIANCE", "TCS", "INFY"], LIGHT)
    assert colors["INFY"] == LIGHT.series[2]
    colors2, slots2 = assign_colors(["RELIANCE", "INFY"], LIGHT, slots)
    assert colors2["INFY"] == LIGHT.series[2]           # not repainted
    colors3, _ = assign_colors(["RELIANCE", "INFY", "SBIN"], LIGHT, slots2)
    assert colors3["SBIN"] == LIGHT.series[1]           # takes the freed slot


def test_assign_colors_refuses_more_series_than_colours():
    with pytest.raises(ValueError):
        assign_colors([f"S{i}" for i in range(len(LIGHT.series) + 1)], LIGHT)


def test_light_and_dark_themes_have_matching_slots():
    assert len(LIGHT.series) == len(DARK.series)
    assert LIGHT.series != DARK.series                   # tuned, not reused
