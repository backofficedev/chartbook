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

You need `git` and [uv](https://docs.astral.sh/uv/). Install the `chartbook` command, make a working folder, and clone the four tutorial repositories. Each one's build makes its own environment with uv, so there is nothing else to install. If uv says that its folder is not on your `PATH`, type `uv tool update-shell` and open a new terminal:

```bash
uv tool install --python 3.13 chartbook-cli
mkdir chartbook-tutorial
cd chartbook-tutorial
git clone https://github.com/backofficedev/us-treasury-curve.git
git clone https://github.com/backofficedev/treasury-rate-forecasts.git
git clone https://github.com/backofficedev/us-macro-indicators.git
git clone https://github.com/backofficedev/us-rates-outlook.git
```

If you have `chartbook-cli` already, `uv tool upgrade --python 3.13 chartbook-cli` brings the newest. The Python matters here: `us-treasury-curve` keeps one dataframe in a DuckDB file, and on Python 3.10 ChartBook has an older DuckDB, which cannot read it.

The four builds below take about three minutes together, most of it for the first.

## 2. Build and snapshot `us-treasury-curve`

[`backofficedev/us-treasury-curve`](https://github.com/backofficedev/us-treasury-curve) pulls Federal Reserve zero-coupon yield curve and OFR short-term funding data, computes a term-premium AR(1) model, and records the `curve_at_end` claim:

```bash
cd us-treasury-curve
chartbook trust .
chartbook run
chartbook snapshot
```

If this is your first snapshot on the machine, ChartBook asks whether to create your catalog over the store at `~/.chartbook/store`. Press **Enter**.

The run also writes `chartbook.lock` and tells you to commit. These tutorial repositories leave that file out of git, so go straight to `chartbook snapshot`. In a project of your own, commit it first.

## 3. Build and snapshot `treasury-rate-forecasts`

[`backofficedev/treasury-rate-forecasts`](https://github.com/backofficedev/treasury-rate-forecasts) depends on `backofficedev/us_treasury_curve`. The run pins the snapshot that you just made in `chartbook.lock` (`6 pinned`: its dataframes, its model and its claim), reads `fed_yield_curve` from your store, evaluates forecast errors across horizons, and writes `table/forecast_eval` and `claim/forecast_vs_random_walk`:

```bash
cd ../treasury-rate-forecasts
chartbook trust .
chartbook run
chartbook snapshot
```

## 4. Build and snapshot `us-macro-indicators`

[`backofficedev/us-macro-indicators`](https://github.com/backofficedev/us-macro-indicators) builds core US macroeconomic charts and interactive Plotly notebooks from FRED:

```bash
cd ../us-macro-indicators
chartbook trust .
chartbook run
chartbook snapshot
```

:::{note} Already using another build tool?
If a pipeline is built directly with `uv run doit`, `make`, or another script instead of `chartbook run`, you can still snapshot what is on disk with `chartbook snapshot --as-is`. The catalog then says of it that `chartbook run` did not build it there.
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

- `chartbook run` exports `paper/chartbook-values.tex`, builds Table 1–3 and Figure 1–3, compiles the institutional Outlook PDF (`paper/main.pdf`, if `xelatex` is on `PATH`; without it the build says so and makes the rest), generates `paper/fact-check.xlsx`, and verifies every `\cbcheck` citation in `paper/main.tex`.
- `chartbook audit` checks what every claim and table rests on, and lists each with who reviewed it: here every claim has a current `definition` review by a person, marked `✓`, and the tables, which nobody reviewed, are marked `·`.

## 6. Open your catalog and query it as an agent

Your local catalog now holds snapshots of all four repositories. Open it, and press **Enter** when it asks whether to build the site first:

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

A pipeline's **Snapshots** tab lists every snapshot of it in your store. Yours has one so far. After more commits and snapshots, it shows each, how many assets changed since the one before, and which dataframes grew, by how many rows:

```{image} ../_static/screenshots/tutorial-versions-light.png
:alt: A pipeline's Snapshots tab, listing each snapshot with its commit and when it was made
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: A pipeline's Snapshots tab, listing each snapshot with its commit and when it was made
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

An agent, or a script of yours, adds `--json` to any of these and gets an answer it can take apart: {doc}`../reference/json`.

## Next

- {doc}`../guide/numbers-in-a-paper` — set up claims, tables, and `\cbcheck` in your own paper
- {doc}`../guide/audit-a-result` — add hash-bound reviews and policies
