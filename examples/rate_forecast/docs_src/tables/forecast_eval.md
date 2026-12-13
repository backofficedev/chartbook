**What it is.** For each horizon h of 1, 5 and 20 trading days, the 10-year zero-coupon yield h days ahead is regressed on today's yield, on the first 80% of the sample. The fitted line then forecasts the last 20%, and its errors are set against those of assuming no change (the random walk).

**How to read it.** A slope just under one says the yield is very persistent. The errors are in basis points. Where the AR(1) row and the no-change row are close, the model adds little to "tomorrow equals today".

**Limits.** The standard errors are plain OLS ones. For 5 and 20 days the forecast errors overlap, so those standard errors are too small.

**Where the numbers live.** `tables/forecast_eval.toml`, committed in git, written by `src/evaluate_forecasts.py`. Each number in the `.tex` file is wrapped in `\cbcheck`, so `chartbook run --check` checks it against that file. Another pipeline reads a value with `tables.get("rate_forecast:table/forecast_eval#h1/rmse")`.
