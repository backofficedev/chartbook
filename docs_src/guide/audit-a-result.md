# Audit What a Result Rests On

> "A coauthor asks where Table 2 comes from and whether anyone checked it. I want the answer from one command, and I want a sign-off to lapse when the data changes."

`chartbook audit` walks everything a claim, table, or chart rests on—all the way back to upstream datasets—and `chartbook review add` records hash-bound sign-offs in git that automatically go stale when the underlying data or definition changes.

## 1. Record a review

```console
$ chartbook review add claim/error_growth --scope definition --set reviewer=jeremy --set reviewer_type=human --set verdict=approved
Added definition review backofficedev/rates_paper:review/75e0ed6b8057911d for backofficedev/rates_paper:claim/error_growth in ./reviews/error_growth.toml
```

This appends an entry to `./reviews/error_growth.toml` (committed in git):

- **`--scope value`** (default) vouches for the current numbers and goes stale if either the data or the definition changes.
- **`--scope definition`** vouches for the method and wording; it survives routine data refreshes and goes stale only when the definition, lineage, or prose changes.

## 2. Run `chartbook audit`

```console
$ chartbook audit
backofficedev/rates_paper:claim/error_growth  (spec: aab7dda1…  val: a7a95cdf…)
  Inline checks:  OK
  Reviews:        1 current  def: jeremy
  Upstream cone:  1 table, 1 pipeline
    ✓ backofficedev/rate_forecast:table/forecast_eval
  Licenses:       OK (0 expired)
```

If a data refresh changes the numbers, `chartbook audit` immediately flags any `value` review as `STALE` while `definition` reviews hold.

## 3. Check what a change would touch (`--impact`)

Before editing an upstream table or dataset, ask what downstream claims and tables depend on it:

```bash
chartbook audit --impact table/rmse_by_horizon
```

## 4. Trace upstream pins with `chartbook lineage`

To inspect the exact upstream commits and snapshot hashes a pipeline depends on:

```console
$ chartbook lineage
backofficedev/rates_paper
├── backofficedev/yield_curve  (mode = results, commit 4f2a91c)
└── backofficedev/rate_forecast  (mode = results, commit 9b3e10a)
```

For review policies (`[[policy.reviews]]`), adopting dependency reviews (`[policy.dependencies]`), `verified_by` automated checks, and custom auditor plugins, see {doc}`../reference/claims-and-tables`.
