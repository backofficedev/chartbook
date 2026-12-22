# Explore a Catalog

This tutorial walks through the four connected pipelines in the ChartBook repository's `examples/` directory—from raw economic series to a forecast, a LaTeX paper that checks its own numbers, and a shared catalog.

```text
  fred_charts              (standalone charts & notebooks from FRED)
  yield_curve ──▶ rate_forecast ──▶ rates_paper (LaTeX paper + audit)
                                          │
                                    catalog open
```

## 1. Clone the repository and trust the examples

Clone the repository once, activate your environment, and trust the `examples/` folder so its scripts can run:

```bash
git clone https://github.com/backofficedev/chartbook.git
cd chartbook/examples
chartbook trust .
```

## 2. Build and snapshot `yield_curve`

`examples/yield_curve` pulls Federal Reserve zero-coupon yield curve data, computes a term-premium AR(1) model, and records the `curve_at_end` claim:

```bash
cd yield_curve
chartbook run
chartbook snapshot
```

## 3. Build and snapshot `rate_forecast`

`examples/rate_forecast` depends on `backofficedev/yield_curve`. Its `chartbook.lock` pins the exact snapshot of `fed_yield_curve` it reads, evaluates forecast errors across horizons, and writes `table/forecast_eval` and `claim/forecast_vs_random_walk`:

```bash
cd ../rate_forecast
chartbook run
chartbook snapshot
```

## 4. Build `fred_charts` (`--as-is`)

Some pipelines use their own task runner (`doit`) rather than `chartbook run`. For `examples/fred_charts`, run `doit` directly and take a snapshot with `--as-is`:

```bash
cd ../fred_charts
doit
chartbook snapshot --as-is
```

:::{note} Two ways to a snapshot
- **`chartbook run` then `chartbook snapshot`:** ChartBook runs the build, verifies every declared output, and lets you snapshot without extra flags.
- **Your own build tool then `chartbook snapshot --as-is`:** Use `--as-is` when you ran `doit`, `make`, or a script directly instead of `chartbook run`.
:::

## 5. Build and audit `rates_paper`

`examples/rates_paper` is a LaTeX paper that cites `yield_curve:claim/curve_at_end` and `rate_forecast:table/forecast_eval` via `mode = "results"` dependencies—reading their committed claims and tables without rebuilding their data:

```bash
cd ../rates_paper
chartbook run
chartbook claims check-tex
chartbook audit
```

- `chartbook run` exports `paper/chartbook-values.tex`, builds Table 1 and Figure 1, compiles the PDF (if `pdflatex` is on `PATH`), and verifies every `\cbcheck` citation in `paper/main.tex`.
- `chartbook audit` shows the full upstream cone of every claim and table, and confirms that every claim has a current human `definition` review.

## 6. Open the catalog and query it as an agent

`examples/catalog` is a standalone catalog project (`catalog.toml`) pre-configured to bundle all four examples, so build and open it with `chartbook docs`:

```bash
cd ../catalog
chartbook docs build
chartbook docs open
```

Or query the same catalog from the terminal—just as your coding agent does after `chartbook install agents`:

```bash
chartbook ls
chartbook get-docs backofficedev/yield_curve:fed_yield_curve
chartbook lineage --project-dir ../rate_forecast
```

## Next

- {doc}`../guide/numbers-in-a-paper` — set up claims, tables, and `\cbcheck` in your own paper
- {doc}`../guide/audit-a-result` — add hash-bound reviews and policies
