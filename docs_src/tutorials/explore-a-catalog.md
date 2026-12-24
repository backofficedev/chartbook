# Explore a Catalog

This tutorial walks through four connected repositories—from raw economic series to a forecast, a LaTeX paper that checks its own numbers, and your local catalog.

```{image} ../_static/screenshots/tutorial-catalog-home-light.png
:alt: ChartBook catalog home page showing cards for charts, dataframes, models, and pipelines
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-catalog-home-dark.png
:alt: ChartBook catalog home page showing cards for charts, dataframes, models, and pipelines
:class: only-dark cb-screenshot
:align: center
```

```text
  us-macro-indicators      (standalone charts & notebooks from FRED)
  us-treasury-curve ──▶ treasury-rate-forecasts ──▶ us-rates-outlook (LaTeX paper + audit)
                                                          │
                                                chartbook catalog open
```

```{raw} html
<div class="cb-video-wrap">
  <video autoplay loop muted playsinline controls aria-label="Terminal recording: listing, auditing, tracing lineage, and building the tutorial catalog">
    <source src="../_static/tapes/tutorial.webm" type="video/webm">
    <source src="../_static/tapes/tutorial.mp4" type="video/mp4">
  </video>
</div>
```

## 1. Clone the repositories

Create a working folder, activate your environment, and clone the four tutorial repositories:

```bash
mkdir chartbook-tutorial && cd chartbook-tutorial
git clone https://github.com/backofficedev/us-treasury-curve.git
git clone https://github.com/backofficedev/treasury-rate-forecasts.git
git clone https://github.com/backofficedev/us-macro-indicators.git
git clone https://github.com/backofficedev/us-rates-outlook.git
```

## 2. Build and snapshot `us-treasury-curve`

[`backofficedev/us-treasury-curve`](https://github.com/backofficedev/us-treasury-curve) pulls Federal Reserve zero-coupon yield curve and OFR short-term funding data, computes a term-premium AR(1) model, and records the `curve_at_end` claim:

```bash
cd us-treasury-curve
chartbook trust .
chartbook run
chartbook snapshot
```

If this is your first snapshot on the machine, press **Enter** when ChartBook prompts to initialize your local catalog over `~/.chartbook/store`.

## 3. Build and snapshot `treasury-rate-forecasts`

[`backofficedev/treasury-rate-forecasts`](https://github.com/backofficedev/treasury-rate-forecasts) depends on `backofficedev/us_treasury_curve`. Its `chartbook.lock` pins the exact snapshot of `fed_yield_curve` it reads from your store, evaluates forecast errors across horizons, and writes `table/forecast_eval` and `claim/forecast_vs_random_walk`:

```bash
cd ../treasury-rate-forecasts
chartbook trust .
chartbook run
chartbook snapshot
```

## 4. Build `us-macro-indicators` (`--as-is`)

Some pipelines use their own task runner (`doit`) rather than `chartbook run`. For [`backofficedev/us-macro-indicators`](https://github.com/backofficedev/us-macro-indicators), run `uv run doit` directly and take a snapshot with `--as-is`:

```bash
cd ../us-macro-indicators
uv run doit
chartbook snapshot --as-is
```

:::{note} Two ways to a snapshot
- **`chartbook run` then `chartbook snapshot`:** ChartBook runs the build (`uv run doit`), verifies every declared output, and lets you snapshot without extra flags.
- **Your own build tool then `chartbook snapshot --as-is`:** Use `--as-is` when you ran `uv run doit`, `make`, or a script directly instead of `chartbook run`.
:::

## 5. Build and audit `us-rates-outlook`

[`backofficedev/us-rates-outlook`](https://github.com/backofficedev/us-rates-outlook) is a LaTeX paper that cites `us_treasury_curve:claim/curve_at_end` and `treasury_rate_forecasts:table/forecast_eval` via `mode = "results"` dependencies—reading their committed claims and tables directly from git without rebuilding their data:

```bash
cd ../us-rates-outlook
chartbook trust .
chartbook run
chartbook claims check-tex
chartbook audit
chartbook snapshot
```

- `chartbook run` exports `paper/chartbook-values.tex`, builds Table 1–3 and Figure 1–3, compiles the institutional Outlook PDF (`paper/main.pdf`, if `xelatex` or `pdflatex` is on `PATH`), generates `paper/fact-check.xlsx`, and verifies every `\cbcheck` citation in `paper/main.tex`.
- `chartbook audit` shows the full upstream cone of every claim and table, and confirms that every claim has a current human `definition` review.

## 6. Open your catalog and query it as an agent

Your local catalog now holds snapshots of all four repositories. Build and open it with `chartbook catalog open`:

```bash
chartbook catalog open
```

```{image} ../_static/screenshots/tutorial-pipeline-light.png
:alt: A pipeline page in the catalog showing its README, assets, and snapshot details
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-pipeline-dark.png
:alt: A pipeline page in the catalog showing its README, assets, and snapshot details
:class: only-dark cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-model-light.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-model-dark.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-dark cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-light.png
:alt: The Versions tab listing each snapshot, commit, and build timestamp
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: The Versions tab listing each snapshot, commit, and build timestamp
:class: only-dark cb-screenshot
:align: center
```

Or query the same catalog from the terminal—just as your coding agent does after `chartbook install agents`:

```{raw} html
<div class="cb-video-wrap">
  <video autoplay loop muted playsinline controls aria-label="Terminal recording: an agent querying chartbook ls --json, get-docs, add, and lineage">
    <source src="../_static/tapes/agent.webm" type="video/webm">
    <source src="../_static/tapes/agent.mp4" type="video/mp4">
  </video>
</div>
```

```bash
chartbook ls
chartbook get-docs backofficedev/us_treasury_curve:fed_yield_curve
chartbook lineage --project-dir ../treasury-rate-forecasts
```

## Next

- {doc}`../guide/numbers-in-a-paper` — set up claims, tables, and `\cbcheck` in your own paper
- {doc}`../guide/audit-a-result` — add hash-bound reviews and policies
