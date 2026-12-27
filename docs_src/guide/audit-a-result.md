# Audit What a Result Rests On

> "A coauthor asks where Table 2 comes from and whether anyone checked it. I want the answer from one command, and I want a sign-off to lapse when the data changes."

`chartbook audit` walks everything a claim, table, or chart rests on—all the way back to upstream datasets—and `chartbook review add` records hash-bound sign-offs in git that automatically go stale when the underlying data or definition changes.

## 1. Record a review

```console
$ chartbook review add claim/error_growth --scope definition --set reviewer=maya --set reviewer_type=human --set verdict=approved
Added definition review backofficedev/us_rates_outlook:review/75e0ed6b8057911d for backofficedev/us_rates_outlook:claim/error_growth (sha256:0a8bb3652c1f…) in reviews/error_growth.toml
```

This appends an entry to `./reviews/error_growth.toml` (committed in git):

- **`--scope value`** (default) vouches for the current numbers and goes stale if either the data or the definition changes.
- **`--scope definition`** vouches for the method and wording; it survives routine data refreshes and goes stale only when the definition, lineage, or prose changes.

The asset's page on your site and in a catalog shows its reviews, with the names and notes in them. To leave them out, write `show_reviews = false` under `[project]` in `chartbook.toml`, or see {ref}`config-site` to do it for a catalog or for every site you build.

## 2. Run `chartbook audit`

```console
$ chartbook audit
backofficedev/us_rates_outlook:claim/error_growth  (spec: 0a8bb365…  val: 82f81eb1…)
  Inline checks:  OK
  LaTeX checks:   OK (1 \cbcheck)
  Reviews:        1 current  def: maya (approved)
  Upstream cone:  1 table
    ✓ backofficedev/treasury_rate_forecasts:table/forecast_eval
  Licenses:       OK (0 expired)
```

If a data refresh changes the numbers, `chartbook audit` immediately flags any `value` review as `STALE` while `definition` reviews hold.
The audit reports, and exits 0 whatever it finds. In CI, type `chartbook audit --check`, which exits 1 where a check or a policy fails.
The audit prints one such entry for each claim and table. If the project locks its outputs, it ends with whether the data on disk is the data in `chartbook.lock`:

```console
Output locks: OK
  ✓ filings_extracted: exact match
```

```{image} ../_static/screenshots/guide-claim-light.png
:alt: Claim page showing verified inline numbers, exact stored TOML values, content hashes, and Cited by links
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-claim-dark.png
:alt: Claim page showing verified inline numbers, exact stored TOML values, content hashes, and Cited by links
:class: only-dark cb-screenshot
:align: center
```

## 3. Check what a change would touch (`--impact`)

Before editing an upstream table or dataset, ask what downstream claims and tables depend on it:

```console
$ chartbook audit --impact table/rmse_by_horizon
Downstream impact of backofficedev/us_rates_outlook:table/rmse_by_horizon:
  Assets (2):
    - Pipeline backofficedev/us_rates_outlook (via cb_link, depth 1)
    - Chart backofficedev/us_rates_outlook:chart/rmse_by_horizon (via depends_on, depth 1)
  LaTeX \cbcheck hits (2):
    - paper/main.tex:56: \cbcheck{23.80}{table/rmse_by_horizon#ar1/20/rmse}
    - paper/main.tex:57: \cbcheck{23.88}{table/rmse_by_horizon#no_change/20/rmse}
```

## 4. Trace upstream pins with `chartbook lineage`

To inspect the exact upstream commits and snapshot hashes a pipeline depends on:

```console
$ chartbook lineage
backofficedev/us_rates_outlook (this folder)
├── backofficedev/treasury_rate_forecasts: pinned from its git clone at e55e6be; not walked further
└── backofficedev/us_treasury_curve: pinned from its git clone at b3500e4; not walked further
0 snapshot(s) upstream; no gaps.
```

This paper takes only claims and tables, from git (`mode = "results"`), so no snapshot is counted. A pipeline that reads another's data shows each snapshot upstream, and theirs in turn. `chartbook lineage --check` exits 1 where there is a gap.

For review policies (`[[policy.reviews]]`), adopting dependency reviews (`[policy.dependencies]`), `verified_by` automated checks, and custom auditor plugins, see {doc}`../reference/claims-and-tables`.

```{image} ../_static/screenshots/tutorial-lineage-light.png
:alt: Interactive lineage graph tracing pipelines, datasets, charts, tables, and models across repositories
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-lineage-dark.png
:alt: Interactive lineage graph tracing pipelines, datasets, charts, tables, and models across repositories
:class: only-dark cb-screenshot
:align: center
```
