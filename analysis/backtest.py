"""
Backtesting: replay a strategy on past prices with a simulated account.

How one simulated day works (bar t):

    1. At the OPEN of bar t, trade to reach the position the strategy chose at
       the CLOSE of bar t-1. You can't act on a close until the market reopens,
       so this rule means the test never uses information from the future.
    2. Pay every cost an NSE delivery trade really has (see CostModel), plus
       slippage: buys fill a little above the open, sells a little below.
    3. At the CLOSE of bar t, value the account: cash + shares x close.

Shares are bought in whole numbers (you can't buy 0.37 of a share), using all
available cash. Profits are reinvested in the next trade (compounding).

What this simulation leaves out, so you know how far to trust it:

- Dividends. Prices are split/bonus-adjusted but not dividend-adjusted, so
  both the strategy and buy-and-hold miss dividend income equally.
- Taxes on gains (STCG/LTCG), and circuit limits that can stop a fill.
- Rounding: real contract notes round STT and stamp duty to the rupee.
- A trade still open on the last day is valued at the close; its selling
  costs are not deducted.

The result is a description of the past. A rule that worked on one stock over
one period can easily fail on the next. See docs/STRATEGY_LAB_GUIDE.md.
"""

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from analysis.returns import annualized_return, periods_per_year
from analysis.risk import annualized_volatility, max_drawdown, sharpe_ratio
from utils.config import (
    BACKTEST_DEFAULT_CAPITAL,
    BACKTEST_DEFAULT_SLIPPAGE_BPS,
    NSE_DELIVERY_CHARGES,
    RISK_FREE_RATE,
)


# --------------------------------------------------------------------------- #
# Costs
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CostModel:
    """
    Charges on one equity delivery order. Rates are fractions of the order value.

    Worked example, buying Rs 1,00,000 of shares with a Rs 0 brokerage broker:

        STT           0.1%      = Rs 100.00
        Stamp duty    0.015%    = Rs  15.00   (buy side only)
        NSE fee       0.00297%  = Rs   2.97
        SEBI fee      0.0001%   = Rs   0.10
        GST           18% of (0 + 2.97 + 0.10) = Rs 0.55
        Total                    ~ Rs 118.62  (about 0.12%)

    Selling the same value: STT 100 + NSE 2.97 + SEBI 0.10 + GST 0.55
    + DP charge 15.34 = Rs 118.96. A full round trip costs about 0.24%, so a
    strategy that trades 20 times a year gives up ~5% a year before it starts.
    """

    brokerage_rate: float = 0.0
    brokerage_cap: float | None = None      # max brokerage per order, Rs
    stt_rate: float = NSE_DELIVERY_CHARGES["stt_rate"]
    exchange_rate: float = NSE_DELIVERY_CHARGES["exchange_rate"]
    sebi_rate: float = NSE_DELIVERY_CHARGES["sebi_rate"]
    stamp_rate_buy: float = NSE_DELIVERY_CHARGES["stamp_rate_buy"]
    gst_rate: float = NSE_DELIVERY_CHARGES["gst_rate"]
    dp_charge_per_sell: float = NSE_DELIVERY_CHARGES["dp_charge_per_sell"]

    @classmethod
    def free(cls) -> "CostModel":
        """No costs at all: useful to see how much costs change a result."""
        return cls(0.0, None, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def breakdown(self, side: str, value: float) -> dict[str, float]:
        """Each charge in rupees for one order of `value` rupees. side: 'buy' or 'sell'."""
        if side not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'.")
        if value < 0:
            raise ValueError("value must not be negative.")
        if value == 0:
            return {"Total": 0.0}
        brokerage = value * self.brokerage_rate
        if self.brokerage_cap is not None:
            brokerage = min(brokerage, self.brokerage_cap)
        exchange = value * self.exchange_rate
        sebi = value * self.sebi_rate
        parts = {
            "Brokerage": brokerage,
            "STT": value * self.stt_rate,
            "Exchange fee": exchange,
            "SEBI fee": sebi,
            "Stamp duty": value * self.stamp_rate_buy if side == "buy" else 0.0,
            "GST": (brokerage + exchange + sebi) * self.gst_rate,
            "DP charge": self.dp_charge_per_sell if side == "sell" else 0.0,
        }
        parts["Total"] = sum(parts.values())
        return parts

    def cost(self, side: str, value: float) -> float:
        return self.breakdown(side, value)["Total"]


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #
TRADE_COLUMNS = ["Entry date", "Entry price", "Exit date", "Exit price", "Shares",
                 "Costs", "P&L", "Return", "Bars held", "Status"]


@dataclass
class BacktestResult:
    equity: pd.DataFrame          # per bar: Close, Position, Shares, Cash, Equity, Drawdown
    trades: pd.DataFrame          # one row per round trip (TRADE_COLUMNS)
    capital: float
    interval: str
    total_costs: float
    notes: list[str] = field(default_factory=list)

    @property
    def final_value(self) -> float:
        return float(self.equity["Equity"].iloc[-1])


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
def _shares_affordable(cash: float, price: float, costs: CostModel) -> int:
    """Most whole shares whose price plus buying costs fit in `cash`."""
    if price <= 0:
        return 0
    shares = math.floor(cash / price)
    while shares > 0 and shares * price + costs.cost("buy", shares * price) > cash:
        shares -= 1
    return shares


def run_backtest(ohlc: pd.DataFrame, positions: pd.Series,
                 capital: float = BACKTEST_DEFAULT_CAPITAL,
                 costs: CostModel | None = None,
                 slippage_bps: float = BACKTEST_DEFAULT_SLIPPAGE_BPS,
                 interval: str = "1d",
                 start: pd.Timestamp | None = None) -> BacktestResult:
    """
    Simulate trading `positions` (1 = hold, 0 = cash, decided at each close).

    Args:
        ohlc: price table with Open and Close columns (DatetimeIndex).
        positions: target position per bar, same index as ohlc. Usually the
            "Position" column from analysis.strategies.build_signals.
        capital: starting cash in rupees.
        costs: charges per order (default: NSE delivery, Rs 0 brokerage).
        slippage_bps: buys fill this many basis points above the open, sells below.
        interval: "1d" or "1wk" (for annualising volatility and Sharpe).
        start: first bar of the test. Indicators can be computed on earlier
            bars (warm-up) and the test still starts here.
    """
    if capital <= 0:
        raise ValueError("capital must be positive.")
    if slippage_bps < 0:
        raise ValueError("slippage_bps must not be negative.")
    missing = {"Open", "Close"} - set(ohlc.columns)
    if missing:
        raise ValueError(f"Price table is missing columns: {sorted(missing)}")
    if not positions.index.equals(ohlc.index):
        raise ValueError("positions must have the same index as the price table.")
    periods_per_year(interval)                       # validates the interval code

    costs = costs or CostModel()
    if start is not None:
        keep = ohlc.index >= start
        ohlc, positions = ohlc.loc[keep], positions.loc[keep]
    if len(ohlc) < 2:
        raise ValueError("Need at least two bars to run a backtest.")

    opens = ohlc["Open"].to_numpy(dtype=float)
    closes = ohlc["Close"].to_numpy(dtype=float)
    target = positions.fillna(0).astype(int).to_numpy()
    dates = ohlc.index
    slip = slippage_bps / 10_000

    cash, shares, total_costs = float(capital), 0, 0.0
    held, cash_col, shares_col = [], [], []
    trades: list[dict] = []
    entry: dict | None = None
    skipped_buys = 0

    for i in range(len(dates)):
        want = target[i - 1] if i > 0 else 0        # decided at the previous close
        if want == 1 and shares == 0:
            price = opens[i] * (1 + slip)
            n = _shares_affordable(cash, price, costs)
            if n > 0:
                fee = costs.cost("buy", n * price)
                cash -= n * price + fee
                total_costs += fee
                shares = n
                entry = {"Entry date": dates[i], "Entry price": price, "Shares": n,
                         "buy_fee": fee, "i": i}
            else:
                skipped_buys += 1
        elif want == 0 and shares > 0:
            price = opens[i] * (1 - slip)
            fee = costs.cost("sell", shares * price)
            cash += shares * price - fee
            total_costs += fee
            trades.append(_close_trade(entry, dates[i], price, fee, i, "Closed"))
            shares, entry = 0, None
        held.append(1 if shares > 0 else 0)
        cash_col.append(cash)
        shares_col.append(shares)

    if entry is not None:                           # still holding on the last bar
        trades.append(_close_trade(entry, dates[-1], closes[-1], 0.0, len(dates) - 1, "Open"))

    equity = pd.DataFrame({"Close": closes, "Position": held, "Shares": shares_col,
                           "Cash": cash_col}, index=dates)
    equity["Equity"] = equity["Cash"] + equity["Shares"] * equity["Close"]
    equity["Drawdown"] = equity["Equity"] / equity["Equity"].cummax() - 1

    notes = []
    if skipped_buys:
        notes.append(f"{skipped_buys} buy signal(s) skipped: not enough cash for even one "
                     "share. Raise the starting capital.")
    if entry is not None:
        notes.append("The last trade is still open; it is valued at the final close "
                     "without selling costs.")
    return BacktestResult(equity, pd.DataFrame(trades, columns=TRADE_COLUMNS), float(capital),
                          interval, total_costs, notes)


def _close_trade(entry: dict, date: pd.Timestamp, price: float, sell_fee: float,
                 i: int, status: str) -> dict:
    n = entry["Shares"]
    invested = n * entry["Entry price"] + entry["buy_fee"]
    proceeds = n * price - sell_fee
    pnl = proceeds - invested
    return {"Entry date": entry["Entry date"], "Entry price": entry["Entry price"],
            "Exit date": date, "Exit price": price, "Shares": n,
            "Costs": entry["buy_fee"] + sell_fee, "P&L": pnl, "Return": pnl / invested,
            "Bars held": i - entry["i"], "Status": status}


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
METRIC_LABELS = {
    "final_value": "Final value (Rs)",
    "total_return": "Total return",
    "cagr": "CAGR",
    "volatility": "Volatility (annual)",
    "sharpe": "Sharpe ratio",
    "max_drawdown": "Max drawdown",
    "trades": "Trades",
    "win_rate": "Win rate",
    "avg_win": "Average winning trade",
    "avg_loss": "Average losing trade",
    "profit_factor": "Profit factor",
    "exposure": "Time in market",
    "total_costs": "Costs paid (Rs)",
}


def backtest_metrics(result: BacktestResult,
                     risk_free_rate: float = RISK_FREE_RATE) -> dict[str, float]:
    """
    Summary statistics of a backtest.

    - total_return, cagr, volatility, sharpe, max_drawdown: computed on the
      account value (equity curve) with the Phase 2 functions.
    - trades: round trips, the open one included.
    - win_rate: share of trades with P&L > 0.
    - profit_factor: total won / total lost (above 1 = winners outweigh losers;
      inf when nothing was lost).
    - exposure: share of bars the account held shares. Lower exposure means
      less time at risk, which matters when comparing with buy-and-hold.
    """
    equity = result.equity["Equity"]
    ppy = periods_per_year(result.interval)
    returns = equity.pct_change().dropna()
    trades = result.trades
    wins = trades.loc[trades["P&L"] > 0, "P&L"]
    losses = trades.loc[trades["P&L"] <= 0, "P&L"]
    win_returns = trades.loc[trades["P&L"] > 0, "Return"]
    loss_returns = trades.loc[trades["P&L"] <= 0, "Return"]
    lost = -losses.sum()

    days = (equity.index[-1] - equity.index[0]).days
    return {
        "final_value": float(equity.iloc[-1]),
        "total_return": float(equity.iloc[-1] / result.capital - 1),
        "cagr": annualized_return(equity) if days > 0 else float("nan"),
        "volatility": annualized_volatility(returns, ppy) if len(returns) > 1 else float("nan"),
        "sharpe": sharpe_ratio(returns, ppy, risk_free_rate) if len(returns) > 1
                  else float("nan"),
        "max_drawdown": max_drawdown(equity).depth,
        "trades": int(len(trades)),
        "win_rate": float(len(wins) / len(trades)) if len(trades) else float("nan"),
        "avg_win": float(win_returns.mean()) if len(wins) else float("nan"),
        "avg_loss": float(loss_returns.mean()) if len(losses) else float("nan"),
        "profit_factor": (float(wins.sum() / lost) if lost > 0
                          else (float("inf") if len(wins) else float("nan"))),
        "exposure": float(result.equity["Position"].mean()),
        "total_costs": float(result.total_costs),
    }


def _fmt(key: str, value: float) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "n/a"
    if key in ("final_value", "total_costs"):
        return f"{value:,.0f}"
    if key == "trades":
        return f"{int(value)}"
    if key in ("sharpe", "profit_factor"):
        return "no losses" if math.isinf(value) else f"{value:.2f}"
    if key in ("volatility", "win_rate", "exposure"):
        return f"{value:.1%}"
    return f"{value:+.2%}"


def comparison_table(results: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Formatted side-by-side table: one column per backtest, one row per metric."""
    return pd.DataFrame({
        name: [_fmt(k, metrics[k]) for k in METRIC_LABELS] for name, metrics in results.items()
    }, index=list(METRIC_LABELS.values()))


def trades_for_display(trades: pd.DataFrame) -> pd.DataFrame:
    """Trade log with rounded numbers and dates, newest first."""
    out = trades.copy()
    for col in ("Entry date", "Exit date"):
        out[col] = pd.to_datetime(out[col]).dt.strftime("%d %b %Y")
    for col in ("Entry price", "Exit price", "Costs", "P&L"):
        out[col] = out[col].round(2)
    out["Return"] = (out["Return"] * 100).round(2)
    return out.rename(columns={"Return": "Return %"}).iloc[::-1].reset_index(drop=True)
