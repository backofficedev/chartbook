# Yield outlook note

This interactive HTML note is the web counterpart to the Outlook PDF report, pulling its figures, tables, and claims directly from the upstream pipelines and from this project's own results. Every linked number is checked by `chartbook run --check`, and every LaTeX citation is listed in the [fact-check citation summary](cb:note/fact_check).

## Key findings

- **End-of-sample curve:** On [December 31, 2025](cb:yield_curve:claim/curve_at_end#as_of), the 10-year Treasury yield stood at [4.26%](cb:yield_curve:claim/curve_at_end#ten_year), sitting [79 bps](cb:yield_curve:claim/curve_at_end#slope_10y_2y) above the 2-year yield.
- **Short-horizon accuracy:** At a 1-day horizon, the AR(1) forecast misses by [5.47 bps](cb:rate_forecast:table/forecast_eval#h1/rmse), essentially matching a random walk.
- **Horizon scaling:** By 20 trading days, the root mean squared error reaches [23.8 bps](cb:table/rmse_by_horizon#ar1/20/rmse) — [4.35](cb:claim/error_growth#growth) times the 1-day error, [2.7%](cb:claim/sub_random_walk_scaling#pct_below_rw) slower than independent daily moves, giving a ±[47.6 bps](cb:claim/headline_risk_summary#band_half_width) 20-day band.

## Embedded exhibits

![Table 1: forecast errors by horizon](cb:table/rmse_by_horizon)

![Table 2: AR(1) regression estimates by horizon](cb:table/ar1_estimates)

![Table 3: end-of-sample curve and 20-day forecast band](cb:table/forecast_band_summary)

![Figure 1: how the forecast error grows with the horizon](cb:chart/rmse_by_horizon)

![Figure 2: end-of-sample curve and 20-day forecast band](cb:chart/forecast_band_visual)

![Figure 3: AR(1) slope decay across horizons](cb:chart/ar1_mean_reversion)

![A band around the twenty-day forecast](cb:claim/forecast_band)
