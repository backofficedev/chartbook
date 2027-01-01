# Lags, changes and logs in a chart

A line of {ref}`a chart written as text <config-text-charts>` can be worked out from the columns of its dataframe:

```toml
[charts.inflation]
name = "Inflation"
data = "dataframe/macro"
y.year = "cpi.pct_change('1y')"                       # percent change from a year earlier
y.quarter = "cpi.pct_change('3mo').annualized()"      # over three months, at an annual rate
y.smooth = "cpi.pct_change('1y').rolling_mean('6mo')" # its six-month average
shade = "usrec"                                       # grey where this column is 1
```

The words are those of [polars](https://docs.pola.rs), so most of them are known to you. One thing differs, on purpose: **a length of time goes by the calendar, and not by rows.** `'1y'` before March 2026 is March 2025, also where a month is missing in between. ChartBook works the numbers out itself. A formula is not Python, and does not run in polars.

## A length of time

| Written | Is |
|---|---|
| `'1y'`, `'5y'` | years |
| `'1q'` | quarters |
| `'3mo'`, `'12mo'` | months |
| `'4w'` | weeks |
| `'30d'` | days |

How often a series has a value is read from its dates, for each column on its own.

- **Monthly, quarterly, yearly:** the month, quarter or year that long before, on whichever day of it the value is dated. `'1mo'` of quarterly data is refused.
- **Weekly:** a week is Monday to Sunday. Weeks are counted, and `'1y'` is 52 of them. `'1mo'` is refused: write `'4w'`.
- **Daily:** the same date that long before, or the last day with a value in the six days before it. So a date that fell on a weekend takes the Friday.
- **With nothing in the brackets,** `.diff()` is from one period earlier: the month before, or for daily data the value before, if it is at most ten days back.
- **A number** in the brackets, as in `.rolling_mean(200)`, counts values: 200 trading days. It is read for daily data, and for data at no regular step. For monthly data `12` would be wrong as soon as a month is missing, so ChartBook asks for `'12mo'`.

## The methods

| Method | Gives | In |
|---|---|---|
| `x.shift('1y')` | its value a year earlier | the unit of `x` |
| `x.diff('1y')` | the change from a year earlier | the unit of `x`; of percent, percentage points |
| `x.pct_change('1y')` | the percent change from a year earlier | percent |
| `x.pct_change('3mo').annualized()` | the same as an annual rate, compounded | percent |
| `x.log()` | the natural log | natural log |
| `x.log().diff('1y')` | the log change; `.annualized()` may follow | percent |
| `x.exp()`, `x.abs()` | the exponential, the absolute value | of `exp`, what you say; of `abs`, the unit of `x` |
| `x.rolling_mean('12mo')` | the average of the last 12 months. Also `rolling_sum`, `rolling_min`, `rolling_max`, `rolling_median`, `rolling_std` | the unit of `x` |
| `x.monthly('mean')` | one value a month: `'mean'`, `'last'`, `'first'`, `'sum'`, `'min'`, `'max'` or `'product'`. Also `weekly`, `quarterly`, `yearly` | the unit of `x` |
| `100 * x / x.at('2019-12')` | an index that is 100 in December 2019 | Index, 2019-12 = 100 |
| `x.cum_sum()` | the running total | the unit of `x` |
| `(1 + r).cum_prod()` | what 1 has grown to, of returns `r` declared with `unit = "decimal"` | Growth of 1 |
| `(1 + r).monthly('product') - 1` | the return of each month, of daily returns | percent |

They follow one another, and stand in a formula with `+ - * / **` and brackets: `cpi.pct_change('1y') - wages.pct_change('1y')`.

## Percent

**A percent change is a fraction inside a formula, and percent on the chart.** `cpi.pct_change('1y')` is 0.032 to the formula, as in polars, so `1 + cpi.pct_change('1y')` means what it says. It is drawn, and cited, as 3.2. `100 * cpi.pct_change('1y')` draws the same line.

To put it together with a series that is in percent already, write `100 *` before it:

```toml
y.real = "dgs10 - 100 * cpi.pct_change('1y')"
```

Without the `100 *` this is refused, and not drawn a hundred times too small.

A change that is written out is known as one too: `cpi / cpi.shift('1y') - 1`, and `4 * cpi.pct_change('3mo')`, are drawn in percent. So are `100 * (cpi / cpi.shift('1y') - 1)` and `400 * cpi.log().diff('3mo')`, which are in percent already: nothing is multiplied by 100 twice. Of any other number, such as `150 *`, ChartBook asks what the result is in.

**`unit` on any other formula** says what its numbers are in as they come out. It does not change them: `{ formula = "100 * (dgs10 - dgs2)", unit = "bps" }`.

**Millions and billions.** A series in `USD:M` is not added to one in `USD:B`, nor divided by it: the result would be 1,000 times off. ChartBook refuses, and says what to write: `100 * (reserves / 1000) / assets`.

**`decimal` is a rate written as a fraction,** such as a return of 0.02. `100 * r` is then in percent, and `dgs10 / 100` is a fraction. A ratio that is no rate, such as a price over earnings, is declared with `unit = "ratio"`: it has a log and a percent change, as a price has.

**The change of a rate is `.diff()`.** A percent change of something in percent is refused, as readers take "up 10 percent" for 10 points. If you mean it, write `dgs10 / dgs10.shift('1y') - 1`.

## Two frequencies in one formula

Refused, until they are the same. Say how the finer one becomes the coarser:

```toml
y.spread = "dgs10.monthly('mean') - fedfunds"
```

A month that has not ended has no value yet, and neither has one in which more than ten days in a row are missing. A series that begins in the middle of a month or a week has no average of it. `'last'` needs only the end.

**Weeks.** `.weekly('mean')` is of Monday to Sunday, and beside a series that is dated on Wednesdays it is the average of the week that the Wednesday is in, with the days after it. An average of the week up to each Wednesday, as in the Fed's H.4.1 release, is a column for your script.

**Its date.** A month made of days stands on the last day that has a value. Where a monthly column is in the same chart, it stands where that one has its months, so that the two line up. A quarter made of months that are dated on the first stands on the first day of the quarter, as in FRED.

## A value that is missing

A missing month is a gap in the line, and so is all that needs it. A percent change from zero or below, and a log of it, is a gap too, and `chartbook run` says how many there are. An average over a year needs each of its months. `rolling_mean('12mo', min_samples=10)` is content with ten.

An annual rate of what fell by 100 percent or more is a gap as well.

`cum_sum` and `cum_prod` go on over a hole, as if nothing had happened in it, and ChartBook warns of it. Of daily data a hole is more than ten days without a value.

A division by zero is no gap. The chart is refused, with the date, also where the rest of the formula would have passed over it.

## What the line is called

ChartBook writes it: "CPI, percent change from a year earlier". For words of your own, or a formula of several series, write a `label`:

```toml
y.real = { formula = "dgs10 - 100 * cpi.pct_change('1y')", label = "Real 10-year yield" }
```

## Beside FRED

For monthly and quarterly data, these are the numbers of FRED's graphs: change, change from a year ago, percent change, compounded annual rate of change and natural log. Two things differ. For daily data, `'1y'` goes to the same date a year before, or the last one with a value. And where a percent change would divide by a number that is zero or below, FRED draws one, and ChartBook leaves a gap.

## What is left to your build

Seasonal adjustment, filling gaps, joining tables, a lead, and all that needs times of day. A column that your script makes can be tested there.
