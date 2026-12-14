"""Make the paper's own results from the results of two other pipelines.

This pipeline has no data. It reads what two other pipelines committed:

- `yield_curve`'s claim `curve_at_end`: where the curve stood on the last
  day of the sample;
- `rate_forecast`'s table `forecast_eval`: the AR(1) forecast of the
  10-year yield, and its errors, at 1, 5 and 20 trading days.

Both are declared in chartbook.toml with `mode = "results"`, so `chartbook
pin` reads them from git at a commit, with no build and no snapshot, and
`chartbook.lock` says which commit. They are read by name:

    tables.get("rate_forecast:table/forecast_eval#h20/slope")
    claims.get("yield_curve:claim/curve_at_end#ten_year")

What this writes:

- two claims of the paper's own, `error_growth` and `forecast_band`
  (`claims/*.toml`, committed);
- Table 1, `rmse_by_horizon`: its numbers (`tables/rmse_by_horizon.csv`,
  committed) and its `.tex` (built);
- Figure 1, `rmse_by_horizon`: the error by horizon against the square
  root of the horizon, an HTML chart for the site and a PNG of it for the
  paper.
"""

import csv
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from chartbook import assets, claims, tables  # noqa: E402

HORIZONS = (1, 5, 20)
EVAL = "rate_forecast:table/forecast_eval"
CURVE = "yield_curve:claim/curve_at_end"
# White, a navy and a slate grey
AR1_COLOR, NO_CHANGE_COLOR = "#1f3b73", "#8a94a6"


def get(part):
    """One value of rate_forecast's table, as a number."""
    return tables.get(f"{EVAL}#{part}").value


# How the forecast error grows with the horizon
rmse_1d, rmse_20d = get("h1/rmse"), get("h20/rmse")
claims.write(
    "error_growth",
    {
        "rmse_1d": claims.val(rmse_1d, unit="bps"),
        "rmse_20d": claims.val(rmse_20d, unit="bps"),
        "growth": round(rmse_20d / rmse_1d, 2),
        # Were daily changes independent, the error over 20 days would be sqrt(20) times the one-day error
        "independent_growth": round(math.sqrt(20), 2),
    },
)

# A band around the twenty-day forecast, from the end of the sample
ten_year = claims.get(f"{CURVE}#ten_year").value
point = get("h20/intercept") + get("h20/slope") * ten_year
half_width = 2 * rmse_20d / 100  # two RMSEs, in percentage points
claims.write(
    "forecast_band",
    {
        "as_of": claims.get(f"{CURVE}#as_of").value,
        "ten_year": claims.val(ten_year, unit="pct"),
        "forecast": claims.val(round(point, 4), unit="pct"),
        "low": claims.val(round(point - half_width, 4), unit="pct"),
        "high": claims.val(round(point + half_width, 4), unit="pct"),
        "half_width": claims.val(round(2 * rmse_20d, 2), unit="bps"),
    },
)

# Tier 1 claims from upstream results
two_year = claims.get(f"{CURVE}#two_year").value
slope_10y_2y = claims.get(f"{CURVE}#slope_10y_2y").value
claims.write(
    "curve_slope",
    {
        "as_of": claims.get(f"{CURVE}#as_of").value,
        "ten_year": claims.val(round(ten_year, 2), unit="pct"),
        "two_year": claims.val(round(two_year, 2), unit="pct"),
        "slope_10y_2y": claims.val(round(slope_10y_2y, 4), unit="pct"),
    },
)

rmse_1d_rw = get("h1/rmse_rw")
claims.write(
    "short_horizon_parity",
    {
        "rmse_ar1": claims.val(round(rmse_1d, 2), unit="bps"),
        "rmse_rw": claims.val(round(rmse_1d_rw, 2), unit="bps"),
        "diff_bps": claims.val(round(rmse_1d - rmse_1d_rw, 2), unit="bps"),
    },
)

rmse_5d, rmse_5d_rw, mae_5d = get("h5/rmse"), get("h5/rmse_rw"), get("h5/mae")
claims.write(
    "medium_horizon_accuracy",
    {
        "rmse_5d": claims.val(round(rmse_5d, 2), unit="bps"),
        "rmse_rw_5d": claims.val(round(rmse_5d_rw, 2), unit="bps"),
        "mae_5d": claims.val(round(mae_5d, 2), unit="bps"),
        "diff_bps": claims.val(round(rmse_5d - rmse_5d_rw, 2), unit="bps"),
    },
)

rmse_20d_rw, mae_20d = get("h20/rmse_rw"), get("h20/mae")
claims.write(
    "long_horizon_accuracy",
    {
        "rmse_20d": claims.val(round(rmse_20d, 2), unit="bps"),
        "rmse_rw_20d": claims.val(round(rmse_20d_rw, 2), unit="bps"),
        "mae_20d": claims.val(round(mae_20d, 2), unit="bps"),
        "diff_bps": claims.val(round(rmse_20d - rmse_20d_rw, 2), unit="bps"),
    },
)

# Table 1: one row for each model and horizon, keyed by both
rows = [
    {"model": model, "horizon": h, "rmse": get(f"h{h}/{rmse}"), "mae": get(f"h{h}/{mae}")}
    for model, rmse, mae in (("ar1", "rmse", "mae"), ("no_change", "rmse_rw", "mae_rw"))
    for h in HORIZONS
]
data_file = tables.data_path("rmse_by_horizon")
data_file.parent.mkdir(parents=True, exist_ok=True)
with open(data_file, "w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=["model", "horizon", "rmse", "mae"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)

# Claim depending on local table rmse_by_horizon
ar1_rows = {r["horizon"]: r for r in rows if r["model"] == "ar1"}
claims.write(
    "mae_to_rmse_ratio",
    {
        "ratio_1d": round(ar1_rows[1]["mae"] / ar1_rows[1]["rmse"], 3),
        "ratio_5d": round(ar1_rows[5]["mae"] / ar1_rows[5]["rmse"], 3),
        "ratio_20d": round(ar1_rows[20]["mae"] / ar1_rows[20]["rmse"], 3),
        "gaussian_benchmark": 0.798,
    },
)

# Tier 2 derived claims (claim -> claim dependencies)
eg_actual = claims.get("claim/error_growth#growth").value
eg_indep = claims.get("claim/error_growth#independent_growth").value
claims.write(
    "sub_random_walk_scaling",
    {
        "actual_growth": round(eg_actual, 2),
        "independent_growth": round(eg_indep, 2),
        "gap": round(eg_indep - eg_actual, 2),
        "pct_below_rw": claims.val(round((1 - eg_actual / eg_indep) * 100, 1), unit="pct"),
    },
)

fb_low = claims.get("claim/forecast_band#low").value
fb_high = claims.get("claim/forecast_band#high").value
cs_ten = claims.get("claim/curve_slope#ten_year").value
lh_rmse = claims.get("claim/long_horizon_accuracy#rmse_20d").value
claims.write(
    "band_asymmetry_check",
    {
        "ten_year": claims.val(round(cs_ten, 2), unit="pct"),
        "low": claims.val(round(fb_low, 2), unit="pct"),
        "high": claims.val(round(fb_high, 2), unit="pct"),
        "span_bps": claims.val(round((fb_high - fb_low) * 100, 1), unit="bps"),
        "rmse_20d": claims.val(round(lh_rmse, 1), unit="bps"),
    },
)

cs_slope = claims.get("claim/curve_slope#slope_10y_2y").value
fb_hw = claims.get("claim/forecast_band#half_width").value
srw_pct = claims.get("claim/sub_random_walk_scaling#pct_below_rw").value
claims.write(
    "headline_risk_summary",
    {
        "ten_year": claims.val(round(cs_ten, 2), unit="pct"),
        "slope_10y_2y": claims.val(round(cs_slope, 4), unit="pct"),
        "band_half_width": claims.val(round(fb_hw, 1), unit="bps"),
        "pct_below_rw": claims.val(round(srw_pct, 1), unit="pct"),
        "low": claims.val(round(fb_low, 2), unit="pct"),
        "high": claims.val(round(fb_high, 2), unit="pct"),
    },
)

# Its .tex. Each number is checked against rate_forecast's table, where it comes from.
def cell(h, part):
    return rf"\cbcheck{{{get(f'h{h}/{part}'):.2f}}}{{{EVAL}\#h{h}/{part}}}"


lines = [
    r"\begin{tabular}{lrrrr}",
    r"\toprule",
    r" & \multicolumn{2}{c}{RMSE (bp)} & \multicolumn{2}{c}{MAE (bp)} \\",
    r"Horizon & AR(1) & No change & AR(1) & No change \\",
    r"\midrule",
    *(
        f"{h} {'day' if h == 1 else 'days'} & "
        + " & ".join(cell(h, part) for part in ("rmse", "rmse_rw", "mae", "mae_rw"))
        + r" \\"
        for h in HORIZONS
    ),
    r"\bottomrule",
    r"\end{tabular}",
]
table_file = tables.path("rmse_by_horizon")
table_file.parent.mkdir(parents=True, exist_ok=True)
table_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

# Figure 1: how the error grows with the horizon, against how it would grow
# were daily changes independent (the one-day error times the square root of
# the horizon). The HTML for the site, a PNG for the paper.
ar1 = [row["rmse"] for row in rows if row["model"] == "ar1"]
no_change = [row["rmse"] for row in rows if row["model"] == "no_change"]
steps = list(range(1, HORIZONS[-1] + 1))
independent = [rmse_1d * math.sqrt(h) for h in steps]
BENCHMARK = "One-day error × √horizon"

fig = go.Figure(
    [
        go.Scatter(name=BENCHMARK, x=steps, y=independent, mode="lines", line=dict(color=NO_CHANGE_COLOR, dash="dash")),
        go.Scatter(name="No change", x=list(HORIZONS), y=no_change, mode="lines+markers", line=dict(color=NO_CHANGE_COLOR)),
        go.Scatter(name="AR(1)", x=list(HORIZONS), y=ar1, mode="lines+markers", line=dict(color=AR1_COLOR)),
    ]
)
fig.update_layout(
    template="plotly_white",
    yaxis_title="Root mean squared error (bp)",
    xaxis=dict(title="Forecast horizon (trading days)", tickvals=list(HORIZONS)),
    legend=dict(orientation="h", y=1.08),
    margin=dict(l=60, r=20, t=40, b=50),
)
fig.write_html(assets.path("chart/rmse_by_horizon"), include_plotlyjs="cdn")

png = assets.path("chart/rmse_by_horizon").with_suffix(".png")
figure, ax = plt.subplots(figsize=(6, 3.2), dpi=150)
ax.plot(steps, independent, linestyle="--", color=NO_CHANGE_COLOR, label=BENCHMARK)
ax.plot(HORIZONS, no_change, marker="o", color=NO_CHANGE_COLOR, label="No change")
ax.plot(HORIZONS, ar1, marker="o", color=AR1_COLOR, label="AR(1)")
ax.set_xticks(list(HORIZONS))
ax.set_xlabel("Forecast horizon (trading days)")
ax.set_ylabel("RMSE (bp)")
ax.spines[["top", "right"]].set_visible(False)
ax.legend(frameon=False)
figure.tight_layout()
# No timestamp in the file: the same numbers draw the same bytes
figure.savefig(png, metadata={"Software": None})

print("Wrote the claims error_growth and forecast_band, table rmse_by_horizon and chart rmse_by_horizon")
