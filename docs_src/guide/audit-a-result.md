# Audit What a Result Rests On

> "A coauthor asks where Table 2 comes from and whether anyone checked it. I want the answer from one command, and I want a sign-off to lapse when the data changes."

`chartbook audit` walks everything a claim, table, or chart rests on—all the way back to upstream datasets—and `chartbook review add` records hash-bound sign-offs in git that automatically go stale when the underlying data or definition changes.

## 1. Record a review

```console
$ chartbook review add claim/error_growth --scope definition --verdict approved
Added a review of the definition of backofficedev/us_rates_outlook:claim/error_growth, whose hash is c0d4acf: reviews/error_growth.toml
```

This appends an entry to `./reviews/error_growth.toml` (committed in git):

- **`--scope value`** (default) vouches for the current numbers and goes stale if either the data or the definition changes. Of a model it vouches for the scores too: one that is scored again asks for a new review, even where its file is the same. It vouches for all else that the page shows too: the file a table is printed from, a preview, and the numbers, charts, tables and pictures in the text.
- **`--scope definition`** vouches for the method and wording; it survives routine data refreshes and goes stale only when the definition, lineage, or prose changes. It vouches for no number: a site shows it as `Method reviewed`, or as `Reviewed` for a claim that shows nothing but words.

A review says who it is by and what they found. `--verdict` is required: `approved`, `rejected`, or a word of your own. The reviewer is the name git has for you (`git config user.name`), and a review typed at a terminal in that name is marked `reviewer_type = "human"`. To name another reviewer, add `--set reviewer=NAME`; an agent adds `--set reviewer=NAME --set reviewer_type=ai`. The review has the time it is typed; for another, `--set reviewed_at=2026-12-01`. Any other field is yours to add: `--set role=lead`.

A definition is the words and the method: the body and the write-up, the key each number comes from (`#ten_year`), `depends_on`, units, bounds and the tests it names. The text of a number that `chartbook run --check` holds to the data is no part of it. `[4.26%](#ten_year)` and `[4.37%](#ten_year)` are one definition, since you type the number again whenever the data moves. So after a refresh a `definition` review stands, and a `value` review is asked for again.

What does make a `definition` review stale: a word changed outside the links, a link added or taken away, a number tied to another key, and a link whose text is words (`[the slope](#slope)`) reworded. The same value typed with another rounding, `4.4%` for `4.37%`, leaves it standing. A `value` review is of the claim as it reads, each number as typed, so that one goes stale.

Three more things put a review out of date:

- **The title or the description** of a claim or a table changed. This holds for both scopes.
- **Something else that the page shows** changed, for a `value` review: the file a table is printed from, a preview, a number the text cites from another claim, a chart, a table or a claim drawn in the text, a picture in it. The audit names it: `chart/curve, which its text shows, changed since`. The bytes of a file count, and not the line endings of a text. A script that writes the time or a random ID into the file makes another file at every build, so leave those out.
- **The unit of a dependency's data** changed, though its data is the same. You see it when you move the pin.

A change of code that leaves the results as they were does not put a review out of date.

A review does not cover what lies behind a link, a picture on the web, tags, the license, lineage, or the results of tests. {ref}`The whole table <reviews-what-is-covered>` says what each kind of review covers.

A review can also be one that nobody can check yet. In a fresh clone, the file a table is printed from may be missing, because git does not keep it. Nothing says that it is the file the reviewer saw, so the review does not count, and the audit says whose it is and what to do: `the review by maya (approved) cannot be checked until tables/fit.tex is built`. A site says `Review not checked`.

An approval is a verdict that begins with a word of approval (`approved`, `accepted`, `passed`, `verified`, `confirmed`, `checked`, `replicated`, `reproduced`, `cleared`, `signed off`, `ok`, `lgtm`) and says nothing that negates or qualifies it. `Approved: all good` and `approved (second pass)` are approvals: what follows a colon, a dash or a comma, or stands in brackets, is a comment, and is read by the same rule. `approved in principle`, `approved pending the fix`, `Approved: but fix the unit`, `checked and wrong` and `approved - not the footnote` are none. In doubt, a verdict is no approval. `chartbook audit` and `chartbook review ls` name each verdict that begins as an approval and is not counted as one, once, with the words that take it back (`--json`: `verdicts_not_counted`). A plain `--verdict approved` counts.

A reviewer has one review of each scope for an asset: a later one takes the place of the earlier. In another `role` they speak of something else (approved as `editor`, rejected as `legal`), and both stand. A policy rule that should count one role alone names it: `match = { role = "legal" }`. The audit and the page show each verdict, `maya (rejected)` as well as `maya (approved)`.

The asset's page on your site and in a catalog shows its reviews, with the names and notes in them. A badge under the page's title says how they stand, by the rule that gives a line of `chartbook audit` its mark: `Reviewed` where its numbers are reviewed, `Method reviewed` where only its definition is (the audit prints `✓` for both, and says which), `Review out of date` or `Not approved` where the audit prints `!`, and `Review not checked` or `Not reviewed` where it prints `·`. So a claim whose definition was approved and whose numbers have moved since their review says `Review out of date`, on its page as in the audit. The lists of claims and tables have the same badge on each row. A reviewer has one review of each scope: the page counts and lists those, and folds a reviewer's earlier ones away under "Earlier". A note's page, the document with the numbers, has one line under its title: of the numbers it cites from claims and tables, how many are reviewed, how many have only their method reviewed, how many have a review out of date, how many are not approved and how many nobody reviewed, each a link to the list under the text ("Where its numbers come from"). A pipeline's page has the same line for its claims and tables. A pipeline with no review of anything has no badge and no such line at all, so a project that never set out to be reviewed is not told `Not reviewed` on every page. A catalog's Diagnostics page counts the claims, tables and models whose numbers are reviewed, lists the others, and names the pipelines it leaves out because they record no review. To leave the reviews and the badge out, write `show_reviews = false` under `[project]` in `chartbook.toml`, or see {ref}`config-site` to do it for a catalog or for every site you build.

## 2. Run `chartbook audit`

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: OK (10 claims, 3 tables, 59 \cbcheck citations)
  ✓ claim/band_asymmetry_check      numbers match; definition reviewed by jeremy (approved)
  …
  ✓ claim/forecast_band             numbers match; numbers reviewed by factcheck-agent (approved); definition reviewed by jeremy (approved)
  …
  · table/rmse_by_horizon           numbers match; not reviewed
```

It counts every `\cbcheck` in the paper: those of this project's claims and tables, and those of other pipelines' that the paper cites.

Each line starts with a mark:

| Mark | What it says |
|---|---|
| `✓` | Its checks pass, and its reviews hold. |
| `!` | Its checks pass, and a review of it is out of date, or is not an approval. |
| `·` | Its checks pass, and nobody has reviewed it, or its review cannot be checked here. |
| `✗` | A check failed, or a policy asks more of it. Its line says what in a few words, and the rest is under it or in a list below all the lines: a number in the text, a license, a pin, something it is made from. |

If a data refresh changes the numbers, a review of them (`--scope value`) is out of date, while a review of the definition holds. Say the numbers of `claim/forecast_band` changed since they were reviewed. Its line says so, and the first line counts the reviews that no longer hold:

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: OK, 1 review out of date (10 claims, 3 tables, 59 \cbcheck citations)
  …
  ! claim/forecast_band             numbers match; definition reviewed by jeremy (approved); the review of its numbers is out of date: they changed since: forecast was 4.25 pct and is 4.31 pct
  …
```

The line names what was what. `chartbook review add` writes into the review what its reviewer had before them: each number of a claim or a table, a dataframe's rows and last date, or the definition. A site says the same words beside the review. Of a review with none of that, written by hand or before 0.9.0, a catalog looks for the reviewed version among the snapshots in the store, and elsewhere the line says only that the numbers changed.

The audit exits 1 where it prints `FAILED`: a check that fails, a pin that does not hold, a review file that cannot be read, a review of an asset that is not there (a typo, or one renamed since, here or in a dependency), or a finding of a policy. That is what CI needs, with no option.
A review that is out of date, or an asset nobody reviewed, fails the audit only where a `[[policy.reviews]]` rule asks for that review ({doc}`../reference/claims-and-tables`).

A build is often what puts a review out of date, so `chartbook run` says so when it ends. After `Built`, one line counts what the audit would find, and the next is the command to type:

```text
Built backofficedev/us_rates_outlook.
2 reviews are out of date, and 1 review rule is not met. To see which:
  chartbook audit
```

The run still exits 0: a run builds, and the audit judges. The counts are the audit's own, and `chartbook run --json` has them for each pipeline it built, as `reviews_out_of_date_count` and `review_rules_not_met_count`. A project that records no review and whose policy asks for none is told nothing, and so is one where every review holds. Where a review file cannot be read, after a merge left its marks in one say, the line names it: `The reviews could not be read: reviews/slope.toml: ...`.

A review of a claim, a table, a dataframe or a model is said to be of its numbers, and one of a chart, a note or a file, which has none of its own, of its file. A review of a model's numbers is of its scores too. Score the model again and the review is out of date, though the model's file is the same, and the line says which score:

```console
$ chartbook audit model/forecaster
Audit of acme/rates: OK, 1 review out of date (1 model)
  ! model/forecaster   checks pass; the review of its numbers is out of date: its scores changed since: rmse was 0.214 and is 0.198
```

Name one asset, and the audit is of it alone, with what it rests on drawn below: each asset upstream, the commit a dependency is pinned at, and how its reviews stand.

```console
$ chartbook audit claim/forecast_band
Audit of backofficedev/us_rates_outlook: OK (1 claim, 9 \cbcheck citations)
  ✓ claim/forecast_band   numbers match; numbers reviewed by factcheck-agent (approved); definition reviewed by jeremy (approved)
claim/forecast_band rests on:
  ├── backofficedev/us_treasury_curve:claim/curve_at_end at 7b18df4              ✓ definition reviewed by jeremy (approved)
  │   └── backofficedev/us_treasury_curve:dataframe/fed_yield_curve at 7b18df4   · not reviewed here
  └── backofficedev/treasury_rate_forecasts:table/forecast_eval at 67388ce       · not reviewed here
```

A dependency's asset is `not reviewed here` where this project has no review of it: its owner may have one, which counts where the policy adopts it ({doc}`../reference/configuration`).

Below the lines the audit says what there is to do, each thing once, the most urgent first. Every value written in the paper, a note or a page that is not the stored one is in one list, by its file and line, with what to write. The line of a claim or table says how many are its own; the rest cite another pipeline's.

```console
$ chartbook audit
Audit of backofficedev/us_rates_outlook: FAILED (10 claims, 3 tables, 59 \cbcheck citations)
  …
  ✗ claim/curve_slope               1 value written is not the stored one; definition reviewed by jeremy (approved)
  …
2 values written in the text are not the stored ones:
  ✗ paper/main.tex:95: \cbcheck{61 bps}{claim/curve_slope#slope}: the text says '61 bps', the data says '79 bps'.
  ✗ notes/yield_outlook.md:8: [5.46 bps](cb:treasury_rate_forecasts:table/forecast_eval#h1/rmse): the text says '5.46 bps', the data says '5.47 bps'.
```

Numbers that agree with the text may still be old. Move the pins with `chartbook lock inputs --update` and do not build, and the claims have the numbers of the data before. The audit fails then, marks each such claim and table `made before the pins moved`, and prints `chartbook run`, which makes them again. It knows this from your last build on this computer, so a fresh clone, or a CI job that does not build, cannot tell.

After the wrong numbers come the reviews, where there are two kinds to tell apart: those that are out of date because what they reviewed changed, which someone has to look at again, and those that were recorded before a review kept all it is of now, with the lines that record them again, one under the other, to paste. Those are reviews of a model's scores from before 0.9.0, and, from before 0.9.2, reviews of an asset whose page shows more than its own numbers (a preview, a printed file, a chart in the text), and your own reviews of a dependency's dataframe ([Upgrading to 0.9.0](../upgrading.md#upgrading-to-090)). A cause that explains many lines is said once, above them all: with no `chartbook.lock`, the audit says so first, with the line that pins, and not under each claim.

With a policy, a claim or table that a rule finds wanting is marked `✗`, and the findings are listed last. A finding about another pipeline's asset ends with the line that reviews it here. Findings that the reviews listed above meet once they are recorded again are counted, with the rule once. `chartbook run --check` says the same in its own form, a line for each problem, and one line for a rule that fails several assets alike.

To see only how the reviews stand, of every asset the pipeline declares, charts and notes too:

```console
$ chartbook review ls
Reviews of backofficedev/us_rates_outlook: 18 assets, 1 with a review out of date, 8 not reviewed
  ! claim/forecast_band             definition reviewed by jeremy (approved); the review of its numbers is out of date: they changed since: forecast was 4.25 pct and is 4.31 pct
  · chart/rmse_by_horizon           not reviewed
  …
  ✓ claim/curve_slope               definition reviewed by jeremy (approved)
  …
```

Those with a review out of date come first, then those nobody reviewed. `chartbook review ls --json` has the same, with `value_review` and `definition_review` for each: `current`, `out of date` or `none`.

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
3 assets and 5 citations in the paper depend on table/rmse_by_horizon:
  chart/rmse_by_horizon
  claim/mae_to_rmse_ratio
  note/yield_outlook        by a link
  paper/main.tex:168   \cbcheck{23.80}{table/rmse_by_horizon#ar1/20/rmse}
  paper/main.tex:169   \cbcheck{23.88}{table/rmse_by_horizon#no_change/20/rmse}
  paper/main.tex:171   \cbcheck{0.757}{claim/mae_to_rmse_ratio#ratio_20d}
  paper/main.tex:183   \cbtable{rmse_by_horizon}
  paper/main.tex:215   \cbchart[width=0.82\linewidth]{rmse_by_horizon}
In the catalog, nothing of the 3 other pipelines depends on it, by the newest snapshot of each.
What a pipeline changed since its snapshot is not known here, nor what its paper cites.
```

The first part is this project, read from its folder as it is now. The second is every other pipeline in your catalog, by the same lines that the catalog's Lineage page draws. So the owner of a dataset or a claim sees who rests on it, from the project where it is made:

```console
$ cd ../us-treasury-curve
$ chartbook audit --impact claim/curve_at_end
Nothing in this project depends on claim/curve_at_end: no asset, no citation.
In the catalog, 7 assets of 1 other pipeline depend on it, by the newest snapshot of each:
  backofficedev/us_rates_outlook at 8a4c751, made 2026-12-29 04:25 UTC
    backofficedev/us_rates_outlook:claim/curve_slope
    backofficedev/us_rates_outlook:claim/forecast_band
    backofficedev/us_rates_outlook:note/yield_outlook            by a link
    backofficedev/us_rates_outlook:table/forecast_band_summary
    backofficedev/us_rates_outlook:chart/forecast_band_visual    2 steps away
    backofficedev/us_rates_outlook:claim/band_asymmetry_check    2 steps away
    backofficedev/us_rates_outlook:claim/headline_risk_summary   2 steps away
What a pipeline changed since its snapshot is not known here, nor what its paper cites.
```

That second part is as old as each pipeline's newest snapshot, and says which one. A project that has changed since and made no snapshot is known as it was. A paper is in no snapshot, so the citations in another pipeline's paper are listed only by `chartbook audit --impact` in that pipeline's own project. Where there is no catalog, or it cannot be read, the answer is of this project alone and its last line says so. A pipeline whose newest snapshot has no index that can be read is named as not looked at, with the store it is in. With `--json`, each asset of another pipeline has the `snapshot` it is known from.

A repository renamed on GitHub gives its pipeline another ID. What still reads it by the old one is listed too, and a line says so.

The project's own assets are named as the audit names them, by `KIND/NAME`; another pipeline's have its ID in front.

The owner of an upstream need not be in its project, or have it on this computer. Outside any project, name the asset with its pipeline, and the catalog answers alone:

```console
$ cd ~
$ chartbook audit --impact backofficedev/us_treasury_curve:claim/curve_at_end
No project was looked at: there is no chartbook.toml in this folder.
In the catalog, 7 assets of 1 pipeline depend on backofficedev/us_treasury_curve:claim/curve_at_end, by the newest snapshot of each:
  backofficedev/us_rates_outlook at 8a4c751, made 2026-12-29 04:25 UTC
    backofficedev/us_rates_outlook:claim/curve_slope
    ...
What a pipeline changed since its snapshot is not known here, nor what its paper cites.
```

There the asset's own pipeline is read from its newest snapshot like the rest, and no paper is read at all. An asset that no snapshot has is refused, never told as safe to change.

On the site, the page of a claim, table, model, chart or dataframe has the same in two lists: **Used by**, what names it in `depends_on`, and **Cited by**, the notes, write-ups and tables whose text links to it.

## 4. Trace upstream pins with `chartbook lineage`

To inspect the exact upstream commits and snapshot hashes a pipeline depends on:

```console
$ chartbook lineage
backofficedev/us_rates_outlook (this folder)
├── backofficedev/treasury_rate_forecasts: pinned from its git clone at 67388ce; not walked further
└── backofficedev/us_treasury_curve: pinned from its git clone at 7b18df4; not walked further
No gaps.
```

This paper takes only claims and tables, from git (`mode = "results"`), so no snapshot is counted. A pipeline that reads another's data shows each snapshot upstream, and theirs in turn. `chartbook lineage --check` exits 1 where there is a gap.

One pipeline may be read at two versions, once by you and once by a pipeline between, which was built earlier. Each number is still what its own pin says, so nothing fails, and lineage says it:

```console
$ chartbook lineage
acme/outlook (this folder)
├── acme/rates at e540755, made 2026-12-29 18:24 UTC
└── acme/spreads at f85abba, made 2026-12-29 18:23 UTC
    └── acme/rates at d750766, made 2026-12-29 18:23 UTC
No gaps: 3 snapshots upstream.
acme/rates is read at 2 versions: d750766 by acme/spreads, and e540755 by this pipeline. What uses both may rest on data that differ.
acme/spreads first needs a new snapshot, built on e540755 or later. Then, here:
  chartbook lock inputs --update acme/spreads
```

`chartbook audit` says the same where a claim or a table is made from both, and names it. Two versions with the same data are not mentioned.

Lineage is of the whole pipeline; for what one claim or table rests on, type `chartbook audit claim/NAME`.

`chartbook lineage` looks upstream only, at whole pipelines. What rests on an asset, downstream, is `chartbook audit --impact`, above.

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
