# Stage 2 guide: fundamental analysis

Stage 1 made the price data honest. Stage 2 adds the other half of company
research: the business behind the share price. The Stock analysis page now has
five tabs:

| Tab | What it shows |
| --- | --- |
| Overview | Price line, company profile (sector, industry, market cap, description, website), four key ratios, rule-based notes |
| Technical analysis | The candlestick chart, indicators and trend reading from Phase 5, unchanged |
| Fundamentals | Profitability, financial health and growth cards; notes; a full table to download |
| Financial statements | Revenue, profit, EPS, debt vs equity, operating and free cash flow, margins; annual or quarterly; raw statements |
| Valuation | P/E, forward P/E, P/B, EV/EBITDA, P/S, dividend and earnings yield |

## Where the numbers come from

```
data/fundamental_data.py   provider (Yahoo or sample) -> disk cache (1 day) -> CompanyFundamentals
analysis/fundamentals.py   CompanyFundamentals -> FundamentalReport (every number a Metric)
dashboard/fundamentals_ui.py  lays the report out in the tabs
```

It mirrors the price data layer: a `FundamentalsProvider` interface with a
Yahoo implementation and a **synthetic** sample implementation. Sample
companies are named "... Sample Industries (synthetic)" and are never written
to the disk cache, so they can't be mistaken for real data.

Yahoo gives about 4 to 5 fiscal years and 5 to 7 quarters of statements for
Indian companies. Coverage varies; nothing is filled in when it is missing.

## Every number carries its provenance

A `Metric` is a value plus how it was obtained, or why it is missing:

```python
>>> report = analyze(FundamentalDataService().get("TCS"))
>>> m = report.metric("roe")
>>> m.display(), m.basis
('48.7%', 'Net income FY2026 / equity (average of opening and closing)')
>>> report.metric("net_income_growth_q").missing_reason
"Yahoo's Jul-Sep 2025 results have no net income common stockholders value"
```

On the page, hover the (?) on any card to see the formula or the reason.
Missing metrics are also listed under "N metric(s) not available, and why", so
N/A never looks like zero.

## Calculated or reported?

| Metric | How |
| --- | --- |
| ROE, ROA | Net income / **average** of opening and closing equity (or assets), latest fiscal year |
| Net, operating, gross margin | Line item / revenue, same fiscal year |
| Debt-to-equity | Total debt / equity, latest balance sheet |
| Current ratio | Current assets / current liabilities |
| Interest coverage | EBIT / interest expense |
| Growth | Latest fiscal year vs the one before; latest quarter vs the same quarter a year earlier |
| P/E, forward P/E, P/B, EV/EBITDA, P/S | Reported by Yahoo (they need today's price) |
| P/S fallback | Market cap / revenue of the last 4 consecutive quarters, when Yahoo has no P/S |
| Market cap fallback | Price x shares outstanding from the latest balance sheet, when Yahoo has none |
| Dividend yield | Dividend per share / price |
| Earnings yield | Trailing EPS / price |

Ratios are calculated from the statements where possible because then we know
the exact formula and fiscal year. Yahoo's own ROE, for example, uses a
different equity figure, so it reads 45.6% for TCS where ours reads 48.7%.

## Traps that were avoided

- **Units.** Yahoo's `dividendYield` is a percent (1.92 means 1.92%) and its
  `debtToEquity` is a percent (44.3 means 0.44x). Used raw they would be 100
  times too big. Dividend yield is computed from dividend per share and price,
  and the D/E fallback is divided by 100.
- **Growth from a loss.** Going from a loss of 10 to a profit of 5 is not
  "-150% growth". `growth_rate` refuses a zero or negative base and says why.
- **Banks.** Banks report no revenue, operating income or current assets in
  the usual sense, and their borrowing is their business. Debt-to-equity,
  current ratio, interest coverage, operating and gross margin are marked "not
  meaningful for banks" and a note explains what to look at instead (NIM,
  NPAs, capital adequacy, which Yahoo does not provide).
- **Historical valuation.** Not shown. Yahoo only has today's ratios, and
  rebuilding past P/Es from four annual statements would mix dates.
- **Fiscal years.** Indian companies end their year on 31 March, so the
  column 2026-03-31 is FY2026 (April 2025 to March 2026). Quarters are shown
  as "Jul-Sep 2026", which is clear for any fiscal calendar.

## Rule-based notes

`observations()` applies a few stated rules (thresholds in
`FUNDAMENTAL_RULES`, `utils/config.py`) and prints each with its rule:

> ROE is relatively high (24.0%), but debt-to-equity is also elevated (1.20x).
> Part of that return may come from borrowed money, so this combination
> deserves closer examination.
> *Rule: ROE >= 15% and debt-to-equity >= 1.0x*

Other rules: ROE below the T-bill yield, a net loss, current ratio below 1,
interest coverage below 2, negative free cash flow despite a profit, operating
cash flow below 80% of net income, revenue up while profit fell, and both
growing over 15%. None of them says buy or sell.

## Tests

`tests/test_fundamentals.py`, 31 tests: hand-checkable ratios, units, growth
from losses, banks, missing statements, the quarterly gap, the P/S and market
cap fallbacks, observations, trends with gaps, the disk cache round trip,
synthetic data never cached, chart colours, the five tabs, and one live Yahoo
test (`-m network`) on TCS and HDFC Bank.

```
ruff check .
pytest -m "not network"      # 360 passed
pytest -m network            # 15 passed
```

## Exercises

1. Open HDFCBANK and TCS. Which metrics are N/A for the bank, and why?
2. Change `FUNDAMENTAL_RULES["high_roe"]` to 0.25. Which companies lose their note?
3. Find a company whose profit fell while revenue grew. Look at its margin chart.
