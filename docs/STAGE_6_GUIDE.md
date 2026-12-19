# Stage 6 guide: strategy validation

The Strategy lab could already tell you what a rule *would have* done. Stage 6
adds the checks that tell you whether to believe it. They appear under
**"Is this result real?"**, below the trade log:

| Tab | Question it answers |
| --- | --- |
| Monthly returns | Did the profit come steadily, or from one or two lucky months? |
| In-sample vs out-of-sample | Do the same settings still work on later data? |
| Parameter sensitivity | Do nearby settings work too, or only this exact one? |
| Walk-forward | If I had chosen settings from the past and traded them forward, what would I have earned? |
| Limitations | What none of these checks can tell you |

The comparison tables also gain two ratios, **Sortino** and **Calmar**.

Nothing here predicts the future. A rule that passes every check can still
fail next year. The checks are good at one thing: catching rules that only
*look* good because they were tuned to the past.

## Where things live

```
analysis/risk.py         downside_deviation, sortino_ratio, calmar_ratio (new)
analysis/backtest.py     backtest_metrics now returns sortino and calmar;
                         comparison_table(results, keys) can pick rows
analysis/validation.py   monthly_returns, split_sample, sensitivity_grid,
                         walk_forward, walk_forward_windows, parameter_changes
visualization/charts.py  monthly_returns_heatmap, sensitivity_heatmap
pages/strategy_lab.py    the five tabs
utils/config.py          VALIDATION_* and WALK_FORWARD_* defaults
tests/test_validation.py 35 tests
```

`analysis/validation.py` has no Streamlit in it. It reuses the existing
backtest engine (`run_backtest`) and costs, so a validation result is computed
exactly like the main result, with the same charges and slippage.

## Sortino ratio

Sharpe divides excess return by **all** volatility. A stock that jumps *up*
a lot is punished as much as one that falls a lot. Sortino only counts the
bad part:

```
excess_t        = r_t - rf / periods_per_year
downside_dev    = sqrt( mean( min(excess_t, 0)^2 ) ) * sqrt(periods_per_year)
Sortino         = mean(excess_t) * periods_per_year / downside_dev
```

Two details that are easy to get wrong:

- The mean in `downside_dev` is over **all** periods, with the good ones
  counted as 0. Dividing only by the number of bad periods (a common mistake)
  makes a rule with one rare loss look much riskier than it is.
- The target is the risk-free rate (6.1% a year, the same as Sharpe), not 0.
  Sitting in cash earns 0%, which is below the T-bill, so a rule that rarely
  trades has a *negative* Sortino. That is right: the money could have been in
  T-bills.

If no period was below the target, there is nothing to divide by and the
ratio is shown as n/a (not infinity).

Hand check (`test_sortino_by_hand`): returns 1%, -2%, 3%, -1%, target 0, one
period a year. Shortfalls 0, -0.02, 0, -0.01; mean of squares
(0.0004 + 0.0001) / 4 = 0.000125; downside deviation 0.01118; mean return
0.0025; Sortino 0.0025 / 0.01118 = **0.224**.

## Calmar ratio

```
Calmar = CAGR / |max drawdown|
```

"How much did the account grow each year, per unit of its worst fall?" A
Calmar of 1 means yearly growth equal to the worst drawdown. Fund managers
usually quote it over 3 years; over a year or less one bad week dominates it.
n/a when there was no drawdown.

## Monthly returns

```
month return = value at month end / value at previous month end - 1
year         = (1 + r_jan) * (1 + r_feb) * ... - 1       (compounded)
```

The first month is measured from the first value of the test. A month with
no data is blank, never 0. Months the strategy sat in cash show about 0.0%,
because cash earned nothing in the simulation.

The colour scale is symmetric around zero, so -5% is exactly as red as +5% is
teal. The year totals are printed on the right and left out of the colours,
because a +30% year would wash out every month.

## In-sample vs out-of-sample

The test period is cut in two at a share you choose (default 70%). The same
settings run on both parts, each with fresh capital, and buy & hold runs on
the same two parts with the same costs.

What to look for:

- **Edge held out of sample**: the rule beat buy & hold on the later part too.
  Encouraging, nothing more.
- **Edge disappeared out of sample**: it beat buy & hold early, not later. The
  classic sign of a rule fitted to the past.
- **No edge in either part**: the rule never beat simply holding.

This check only works if you tuned the sliders while looking at the earlier
part. If you tuned them while looking at the whole period (which the main
result shows), the later part has been "seen" too. The walk-forward tab
avoids that problem by construction.

## Parameter sensitivity

Pick two settings (for example fast and slow SMA). The grid tries up to 8
values of each across its slider range, plus your current values, and runs a
full backtest for every allowed pair (up to 81 backtests, a few seconds).
Pairs the rule forbids, such as fast >= slow, are blank. Your own setting has
an outline.

How to read it:

- A **broad patch** of similar colour around your setting: the result does
  not depend on the exact numbers. Good.
- A **lone bright cell** surrounded by red: you found a lucky number. If the
  market shifts a little, you are in the red zone.
- The cards show what share of settings made money and what share beat buy &
  hold. If almost none beat buy & hold, the rule has no edge on this stock,
  whatever the best cell says.

Picking the best cell from this grid and calling it "the" setting is the very
overfitting the walk-forward tab guards against.

## Walk-forward

This is the most honest backtest a single stock allows:

```
train on bars [0, T)          -> choose the best (x, y) by the chosen score
test  on bars [T, T + S)      -> trade those settings, record the result
move forward by S bars and repeat
```

With 5 years of daily bars, a 2-year training window and 6-month test
windows give 6 steps. Only the test windows count. Their accounts are joined
into one curve and compared with buy & hold over exactly the same span.

Design decisions:

- **Signals are computed once, on the whole history**, then each window is
  cut out. That is fair only because no strategy looks ahead: a signal on day
  t uses bars up to t. `test_signals_on_a_prefix_match_signals_on_the_full_history`
  checks this for every strategy, and it also means indicators are warmed up
  at the start of each window.
- **The account carries over** from one test window to the next, but any open
  position is sold at the end of each window and bought again in the next
  (the settings may change, so the position can't simply continue). The extra
  costs make the walk-forward result slightly *pessimistic*. Better to err on
  that side.
- **Ties** go to the first pair in grid order, so the result is repeatable.
- The last test window may be shorter. A leftover of 1 bar is dropped, because
  a trade needs at least two bars (decide at one close, fill at the next open).
- **Settings changed** counts how often the chosen pair changed between steps.
  If it changes almost every time, the "best" settings are noise.

## Real results (19 Dec 2026, RELIANCE, 5 years daily, SMA 20/50, Rs 0 brokerage + statutory charges, 5 bp slippage)

| Check | Result |
| --- | --- |
| In-sample (20 Dec 2021 to 18 Jun 2025) | strategy +17.1%, buy & hold +33.6%: edge -16.6 pts |
| Out-of-sample (19 Jun 2025 to 18 Dec 2026) | strategy -20.1%, buy & hold -12.9%: edge -7.1 pts |
| Sensitivity grid (fast x slow) | 3% of settings made money, 0% beat buy & hold (+16.5%) |
| Walk-forward (2 y train, 6 m test, by total return) | -15.3% vs buy & hold -4.7% on 2 Jan 2024 to 18 Dec 2026; settings changed 2 of 5 times |

The conclusion is clear and typical: on this stock and period, the SMA
crossover had no edge. In four of six walk-forward steps the settings that won
the training window then trailed buy & hold in the test window. Do not read
this as "SMA crossovers never work"; read it as "this one did not, here".
Screenshots are in the project files under `research-upgrade/stage6/`.

## Limitations (also shown on the page)

- Every number is history, not a forecast.
- Each extra setting, stock or strategy you try raises the chance that one
  looks good by luck.
- Survivorship bias: only companies listed today are in the stock list.
- One stock is one sample; test several stocks and sectors.
- Not included: taxes, dividends, circuit limits, gaps, price impact.
- Two to five years may cover one kind of market only.
- No orders are placed. This is a learning tool, not investment advice.

## Try it

Windows (PowerShell):

```powershell
$env:FMI_DATA_SOURCE = "sample"   # optional: offline sample data
streamlit run app.py
pytest tests/test_validation.py -v
```

macOS / Linux:

```bash
FMI_DATA_SOURCE=sample streamlit run app.py
pytest tests/test_validation.py -v
```

Open **Strategy lab**, choose **5 Years** in the sidebar, and scroll to
**Is this result real?**

## Exercises

1. Work out the Calmar ratio of a strategy with CAGR 12% and max drawdown
   -30% by hand, then check it with `calmar_ratio(0.12, -0.30)`.
2. Run the sensitivity grid for the RSI strategy with "buy below" across and
   "sell above" down. Is there a broad patch, or a lone cell?
3. Change the walk-forward score from Total return to Sharpe ratio. Do the
   chosen settings become more or less stable?
4. Find a stock where the in-sample edge is positive. Does it survive out of
   sample? Try three more stocks with the same settings.
5. Why does sitting in cash give a negative Sortino ratio? What would change
   if the target were 0 instead of the risk-free rate?
