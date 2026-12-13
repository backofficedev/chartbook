"""Evaluate the AR(1) forecast of the 10-year yield at three horizons, and write the results.

For each horizon h of 1, 5 and 20 trading days, the yield h days ahead is
regressed on today's yield, on the first 80% of the sample:

    y[t+h] = a + b * y[t] + e

and the fitted line forecasts the last 20%. Its errors are compared with
those of the random walk, which says the yield will not move.

What this writes:

- `tables/forecast_eval.toml`, the numbers (committed in git), with
  `tables.write`. Each horizon is a group: `table/forecast_eval#h1/slope`
  is the one-day slope, `#h1/slope/se` its standard error.
- `_output/forecast_eval.tex`, the table as a paper shows it (built, and
  ignored by git). Each number in it is wrapped in `\\cbcheck`, so that
  `chartbook run --check` checks it against the data file.
- `claims/forecast_vs_random_walk.toml`, the numbers of a claim, with
  `claims.write`.

The standard errors are plain OLS ones. For h > 1 the errors overlap, so
they are too small; this is an example of the mechanics, not a study.
"""

import numpy as np

from chartbook import claims, data, tables

COLUMN = "SVENY10"  # the 10-year zero-coupon yield, in percent
HORIZONS = (1, 5, 20)

curve = data.load("yield_curve:fed_yield_curve", format="pandas")
if "Date" in curve.columns:  # pandas reads the date back as the index
    curve = curve.set_index("Date")
rate = curve[COLUMN].dropna().sort_index()
split = int(len(rate) * 0.8)
y = rate.to_numpy()
test_dates = rate.index[split:]


def ols(x, z):
    """Intercept and slope of z on x, with their plain OLS standard errors, and the R squared."""
    X = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(X, z, rcond=None)
    resid = z - X @ coef
    sigma2 = resid @ resid / (len(z) - 2)
    se = np.sqrt(np.diag(sigma2 * np.linalg.inv(X.T @ X)))
    r2 = 1 - resid @ resid / np.sum((z - z.mean()) ** 2)
    return coef, se, r2


def bps(errors):
    """Root mean squared and mean absolute error, in basis points (the yield is in percent)."""
    return float(np.sqrt(np.mean(errors**2)) * 100), float(np.mean(np.abs(errors)) * 100)


results = {}
for h in HORIZONS:
    # Training pairs end inside the training sample; test pairs start in the test sample
    x_train, z_train = y[: split - h], y[h:split]
    x_test, z_test = y[split:-h], y[split + h :]
    (a, b), (se_a, se_b), r2 = ols(x_train, z_train)
    rmse, mae = bps(z_test - (a + b * x_test))
    rmse_rw, mae_rw = bps(z_test - x_test)
    # Rounded, so that the same data writes the same files on any machine
    results[f"h{h}"] = {
        "intercept": tables.val(round(float(a), 4), unit="pct", se=round(float(se_a), 4)),
        "slope": tables.val(round(float(b), 4), se=round(float(se_b), 4), n=len(x_train)),
        "r2": round(float(r2), 4),
        "rmse": tables.val(round(rmse, 2), unit="bps", n=len(x_test)),
        "mae": tables.val(round(mae, 2), unit="bps"),
        "rmse_rw": tables.val(round(rmse_rw, 2), unit="bps"),
        "mae_rw": tables.val(round(mae_rw, 2), unit="bps"),
    }

tables.write("forecast_eval", results)


# The table as a paper shows it. Every number is checked against the data file above.
def cell(text, ref):
    return rf"\cbcheck{{{text}}}{{table/forecast_eval\#{ref}}}"


def row(label, fmt, part, paren=False):
    cells = []
    for h in HORIZONS:
        value = results[f"h{h}"][part.split("/")[0]]
        number = getattr(value, part.split("/")[1]) if "/" in part else getattr(value, "value", value)
        text = format(number, fmt)
        cells.append(cell(f"({text})" if paren else text, f"h{h}/{part}"))
    return f"{label} & " + " & ".join(cells) + r" \\"


lines = [
    r"\begin{tabular}{lrrr}",
    r"\toprule",
    r" & 1 day & 5 days & 20 days \\",
    r"\midrule",
    row("Slope", ".4f", "slope"),
    row("", ".4f", "slope/se", paren=True),
    row("Intercept", ".4f", "intercept"),
    row("", ".4f", "intercept/se", paren=True),
    row("$R^2$", ".4f", "r2"),
    r"\midrule",
    row("RMSE, AR(1) (bp)", ".2f", "rmse"),
    row("RMSE, no change (bp)", ".2f", "rmse_rw"),
    row("MAE, AR(1) (bp)", ".2f", "mae"),
    row("MAE, no change (bp)", ".2f", "mae_rw"),
    r"\bottomrule",
    r"\end{tabular}",
]
display = tables.path("forecast_eval")
display.parent.mkdir(parents=True, exist_ok=True)
display.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

# The claim: how the one-day and twenty-day forecasts compare with no change
claims.write(
    "forecast_vs_random_walk",
    {
        "test_start": test_dates[0].date(),
        "test_end": test_dates[-1].date(),
        "rmse_1d": claims.val(results["h1"]["rmse"].value, unit="bps"),
        "rmse_rw_1d": claims.val(results["h1"]["rmse_rw"].value, unit="bps"),
        "rmse_20d": claims.val(results["h20"]["rmse"].value, unit="bps"),
        "rmse_rw_20d": claims.val(results["h20"]["rmse_rw"].value, unit="bps"),
    },
)

print(f"Wrote {tables.data_path('forecast_eval')}, {display} and {claims.path('forecast_vs_random_walk')}")
