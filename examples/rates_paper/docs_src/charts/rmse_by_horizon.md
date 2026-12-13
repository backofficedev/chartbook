**What it shows.** The root mean squared error of two forecasts of the 10-year zero-coupon yield, in basis points: the AR(1) model of the `rate_forecast` pipeline, and no change (the yield stays where it is). Each pair of bars is one horizon.

**Where the numbers come from.** `rate_forecast`'s table `forecast_eval`, read from git at the commit `chartbook.lock` pins. This pipeline has no data of its own.

**In the paper.** Figure 1, from the PNG beside the chart: `\cbchart[width=0.8\textwidth]{rmse_by_horizon}`.
