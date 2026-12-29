# Audit What a Result Rests On

> "A coauthor asks where Table 2 comes from and whether anyone checked it. I want the answer from one command, and I want a sign-off to lapse when the data changes."

`chartbook audit` walks everything a claim, table, or chart rests on—all the way back to upstream datasets—and `chartbook review add` records hash-bound sign-offs in git that automatically go stale when the underlying data or definition changes.

## 1. Record a review

```console
$ chartbook review add claim/error_growth --scope definition --set reviewer=maya --set reviewer_type=human --set verdict=approved
Added a review of the definition of backofficedev/us_rates_outlook:claim/error_growth, at c0d4acf: reviews/error_growth.toml
```

This appends an entry to `./reviews/error_growth.toml` (committed in git):

- **`--scope value`** (default) vouches for the current numbers and goes stale if either the data or the definition changes.
- **`--scope definition`** vouches for the method and wording; it survives routine data refreshes and goes stale only when the definition, lineage, or prose changes.

A definition is the words and the method: the body and the write-up, the key each number comes from (`#ten_year`), `depends_on`, units, bounds and the tests it names. The text of a number that `chartbook run --check` holds to the data is no part of it. `[4.26%](#ten_year)` and `[4.37%](#ten_year)` are one definition, since you type the number again whenever the data moves. So after a refresh a `definition` review stands, and a `value` review is asked for again.

What does make a `definition` review stale: a word changed outside the links, a link added or taken away, a number tied to another key, and a link whose text is words (`[the slope](#slope)`) reworded. The same value typed with another rounding, `4.4%` for `4.37%`, leaves it standing. A `value` review is of the claim as it reads, each number as typed, so that one goes stale.

A reviewer has one review of each scope for an asset: a later one takes the place of the earlier. The audit and the page show each verdict, `maya (rejected)` as well as `maya (approved)`.

The asset's page on your site and in a catalog shows its reviews, with the names and notes in them. To leave them out, write `show_reviews = false` under `[project]` in `chartbook.toml`, or see {ref}`config-site` to do it for a catalog or for every site you build.

## 2. Run `chartbook audit`

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: OK (10 claims, 3 tables, 15 \cbcheck citations)
  ✓ claim/band_asymmetry_check      definition reviewed by jeremy (approved)
  …
  ✓ claim/error_growth              definition reviewed by jeremy (approved), maya (approved)
  …
  ✓ table/rmse_by_horizon           not reviewed
```

It counts the citations of this project's own claims and tables. `chartbook claims check-tex` counts those of other pipelines' too, 54 in this paper.

A claim or table that fails has a line below it for each thing that is wrong: a number in its text, a citation in the paper, a review, a license, or something it is made from.

If a data refresh changes the numbers, `chartbook audit` immediately flags any `value` review as `STALE` while `definition` reviews hold.
The audit reports, and exits 0 whatever it finds. In CI, type `chartbook audit --check`, which exits 1 where a check or a policy fails.
If the project locks its outputs, it ends with whether the data on disk is the data in `chartbook.lock`:

```console
1 output matches chartbook.lock.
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
3 assets and 5 citations in the paper depend on backofficedev/us_rates_outlook:table/rmse_by_horizon:
  backofficedev/us_rates_outlook:chart/rmse_by_horizon
  backofficedev/us_rates_outlook:claim/mae_to_rmse_ratio
  backofficedev/us_rates_outlook:note/yield_outlook        by a link
  paper/main.tex:168   \cbcheck{23.80}{table/rmse_by_horizon#ar1/20/rmse}
  paper/main.tex:169   \cbcheck{23.88}{table/rmse_by_horizon#no_change/20/rmse}
  paper/main.tex:171   \cbcheck{0.757}{claim/mae_to_rmse_ratio#ratio_20d}
  paper/main.tex:183   \cbtable{rmse_by_horizon}
  paper/main.tex:215   \cbchart[width=0.82\linewidth]{rmse_by_horizon}
```

## 4. Trace upstream pins with `chartbook lineage`

To inspect the exact upstream commits and snapshot hashes a pipeline depends on:

```console
$ chartbook lineage
backofficedev/us_rates_outlook (this folder)
├── backofficedev/treasury_rate_forecasts: pinned from its git clone at c9b694b; not walked further
└── backofficedev/us_treasury_curve: pinned from its git clone at 18b51f3; not walked further
No gaps.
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
