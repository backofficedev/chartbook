**What it shows.** The root mean squared error of two forecasts of the 10-year zero-coupon yield, in basis points: the AR(1) model of the `rate_forecast` pipeline, and no change (the yield stays where it is). At 1, 5 and 20 trading days, against a dashed line: the one-day error times the square root of the horizon, which is how the error would grow were daily changes independent. Table 1 has the numbers; the figure shows that both forecasts grow a little more slowly than that line.

**Where the numbers come from.** `rate_forecast`'s table `forecast_eval`, read from git at the commit `chartbook.lock` pins. This pipeline has no data of its own.

**In the paper.** Figure 1, from the PNG beside the chart: `\cbchart[width=0.65\textwidth]{rmse_by_horizon}`.
