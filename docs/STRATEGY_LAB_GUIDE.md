# Strategy lab guide: testing a trading rule on past data

This guide explains the Strategy lab page and the code behind it
(`analysis/strategies.py`, `analysis/backtest.py`). Work through it in order;
each step has something to run or check by hand.

> A backtest describes the past. It does not predict the future, and nothing
> on this page places real orders.

---

## 1. What a backtest is

A backtest replays history bar by bar and asks: "if I had followed this rule,
with this much money, paying these costs, what would my account be worth now?"

Three pieces:

| Piece | File | What it does |
|---|---|---|
| Strategy | `analysis/strategies.py` | Turns prices into a **target position**: 1 = hold the stock, 0 = hold cash |
| Engine | `analysis/backtest.py` → `run_backtest` | Trades to reach that position, pays costs, tracks cash and shares |
| Metrics | `analysis/backtest.py` → `backtest_metrics` | Return, CAGR, drawdown, Sharpe, win rate, profit factor... |

Keeping them separate means you can write a new rule without touching the
engine, and test the engine with rules so simple you can check them by hand.

---

## 2. The most important rule: no look-ahead

On bar *t* the strategy can only use prices up to bar *t*'s **close**. But you
only see the close after the market shuts, so the earliest you can trade is
the **next bar's open**. The engine enforces this:

```python
want = target[i - 1]       # decided at the previous close
price = opens[i]           # filled at today's open
```

If you filled at the same close that produced the signal, the test would be
using information you couldn't have had in time. Results like that look great
and are fake. `test_future_prices_do_not_change_the_past` in
`tests/test_backtest.py` checks this: tripling the last 10 prices must not
change any earlier account value.

**Try it:** in a Python shell, build the tiny table from
`test_round_trip_by_hand` and walk through the comment line by line.

---

## 3. The strategies

All are long-only: Indian retail investors can't hold a short position in
cash-market shares overnight, so "sell" means "go to cash".

| Strategy | Type | Rule |
|---|---|---|
| SMA crossover | Trend | Hold while SMA fast > SMA slow |
| EMA crossover | Trend | Same with EMAs (reacts sooner, trades more) |
| MACD | Momentum | Hold while MACD line > signal line |
| RSI mean reversion | Reversion | Buy when RSI < buy level, sell when RSI > sell level |
| Bollinger bounce | Reversion | Buy a close below the lower band, sell at the middle band |
| Channel breakout | Trend | Buy above the N-bar high, sell below the M-bar low |

Two styles of rule:

- **Regime rules** are a yes/no condition each bar: `(fast > slow)` → 1/0.
- **Entry/exit rules** use one condition to enter and another to leave, and
  in between keep what you had. `_hold_between` does this with a forward fill:

```
enter : F T F F F F
leave : F F F T F F
marks : . 1 . 0 . .      (1 = enter, 0 = leave, . = no change)
result: 0 1 1 0 0 0      (ffill, then 0 before the first mark)
```

**Exercise:** add a strategy. Write a signal function that returns a DataFrame
with a `Position` column, add a `Strategy(...)` entry to `STRATEGIES`, and the
dashboard shows it with sliders automatically. Idea: "hold while the close is
above SMA 200".

---

## 4. Costs: why most rules lose to buy and hold

Every NSE delivery trade pays statutory charges, even at a "zero brokerage"
broker. On a ₹1,00,000 buy (see `CostModel` docstring):

| Charge | Rate | ₹ |
|---|---|---|
| STT | 0.1% | 100.00 |
| Stamp duty (buy only) | 0.015% | 15.00 |
| NSE transaction fee | 0.00297% | 2.97 |
| SEBI fee | ₹10 per crore | 0.10 |
| GST | 18% of brokerage + NSE + SEBI | 0.55 |
| **Total** | | **≈ 118.62** |

A sell costs about the same plus a DP charge (≈ ₹15.34) and no stamp duty. A
full round trip is about **0.24%**, plus slippage. A rule that trades 20 times
a year gives up roughly 5% a year before it earns anything. The page shows
"Return with no costs or slippage" so you can see exactly what costs took.

Rates change (budgets revise STT; NSE revises its fee). They live in
`NSE_DELIVERY_CHARGES` in `utils/config.py`: check your broker's charges page
and update them there.

**Slippage** is the gap between the price you expected and the price you got.
The engine buys a few basis points above the open and sells a few below
(default 5 bp = 0.05%). Large orders in small stocks slip far more.

---

## 5. Reading the results

| Metric | Meaning | Watch out for |
|---|---|---|
| Total return / CAGR | Growth of the account | Compare with buy & hold, not with zero |
| Max drawdown | Worst fall from a high | A rule that is often in cash will look "safer" partly because its money wasn't at risk |
| Sharpe ratio | Return per unit of volatility above T-bills | Few trades → unreliable |
| Win rate | Share of trades that made money | Meaningless alone: 30% winners can still profit if winners are big |
| Profit factor | Money won ÷ money lost | Above 1 = profitable; with 3 trades it is mostly luck |
| Time in market | Share of bars holding shares | Lower = less exposure, but also misses rallies |

Buy and hold in the comparison buys at the same first open and pays the same
costs, so the two columns are fair to compare.

---

## 6. Overfitting: the trap every beginner falls into

Move the sliders until the result looks great and you have found the settings
that fitted **this stock in this period**. That is curve fitting, and it rarely
carries over. Protect yourself:

1. **Decide the rule before looking.** Pick parameters from reasoning (e.g.
   "about one month vs one quarter" = 20/63), then test.
2. **Test elsewhere.** If SMA 20/50 works on RELIANCE, does it work on TCS,
   INFY and NIFTY 50? Over 2 years *and* 5 years? Daily *and* weekly?
3. **Out-of-sample check.** Tune on an older period, then run the same settings
   on a later period you didn't look at.
4. **Count the trades.** Five trades is an anecdote, not evidence.
5. **Small changes, small effects.** If 20/50 is great but 19/50 and 21/50 are
   poor, the result is noise.

---

## 7. What the simulation leaves out

- **Dividends.** Prices are split/bonus-adjusted but not dividend-adjusted; both
  sides miss dividends equally, so buy and hold is slightly understated.
- **Taxes** on short- and long-term gains (frequent traders pay STCG).
- **Circuit limits** and halts that can block a fill.
- **Rounding** on contract notes (STT and stamp duty are rounded to the rupee).
- An open trade on the last day is valued at the close without selling costs.

---

## 8. Checklist

- [ ] `pytest tests/test_backtest.py -v` passes (all offline)
- [ ] You can explain why orders fill at the next open
- [ ] You worked through `test_round_trip_by_hand` and `test_metrics_by_hand` on paper
- [ ] You checked the ₹118.62 cost example with a calculator
- [ ] You ran one rule on three stocks and two periods and compared with buy and hold
- [ ] You added your own strategy (section 3 exercise)
