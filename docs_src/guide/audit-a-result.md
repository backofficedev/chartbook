# Audit What a Result Rests On

> "Our outlook is out in an hour, and one number was revised this morning. Which sentences does somebody have to read again?"

`chartbook audit` checks each number in the text against the data and walks everything a claim, table or chart rests on. `chartbook review add` records in git who approved what. `chartbook review ls` lists what is left to review.

## The two kinds of review

| | `method` | `text` |
|---|---|---|
| Says | It is made the right way. | What is written is right. |
| Covers | What `chartbook.toml` declares: what it is made from, its units, bounds, tests and write-up. And its code, where that is named. | The text as it is typed, the numbers in it included. |
| Ends when | One of those changes. Never when the data is refreshed: the method makes the numbers. | A word or a typed number changes. |
| Of | A dataframe, table, chart, model, notebook or claim | A claim, a note or a file |

A claim takes both. They are apart so that each change calls back one person: reword the sentence and its reader reads it again, and change how the number is made and the analyst does. A number quoted from a publication has no method here. It is text.

## 1. See what is left to review

Take an outlook with a table, two claims and the document that cites them. Its policy asks for the method of each table and claim, for somebody to read each claim, and for a sign-off of the document.

```console
$ chartbook review ls
acme/outlook: 6 to review
Method, not yet reviewed: 3
  · table/payrolls
  · claim/payrolls
  · claim/unemployment
Text, not yet read: 2
  · claim/payrolls
  · claim/unemployment
Sign-off, not yet given: 1
  · note/outlook   as signoff
To go through them one at a time:
  chartbook review add
```

On the list is each review that is out of date, and each that a rule of the policy asks for and nobody has given ([the rules](../reference/claims-and-tables.md#review-policies)). With no rule, nothing that was never reviewed is on it. A review of a note or a file is the sign-off of a document.

## 2. Record a review

Name the asset, the kind and the verdict:

```console
$ chartbook review add table/payrolls --scope method --verdict approved
Added a review of the method of acme/outlook:table/payrolls, whose hash is 873700d: reviews/payrolls.toml
```

Or type `chartbook review add` alone, and it shows each review on the list in turn and asks:

```console
$ chartbook review add --scope text
[1 of 2] claim/payrolls: text
  Employers added [142,000](#jobs) jobs in May, a strong month.
  jobs = 142,000 persons
  Since sam approved (2026-12-29): it said “175,000” and says “142,000”.
  Made from dataframe/jobs.
Approve, reject, skip or quit? [a/r/s/q] r
Why? It is kept with the review: 142,000 is not a strong month
```

Each answer is recorded when it is given, so stop where you like. Enter alone records nothing.

The review goes into `reviews/payrolls.toml`. Commit it: the history of that file is who approved what, and when. Of the two kinds only one fits a table or a note, so there `--scope` may be left out.

- **Who.** The reviewer is the name git has for you, and a review typed at a terminal in that name is marked `reviewer_type = "human"`. To name another, add `--set reviewer=NAME`.
- **An agent or a script** names itself: `--set reviewer=NAME --set reviewer_type=ai`. Away from a terminal a review in your name is refused, and so is one marked as a person's. Git's answer to a program that types at a terminal is [signed commits](https://docs.github.com/en/authentication/managing-commit-signature-verification).
- **In what role.** `--set role=signoff`, `role=factcheck`, `role=legal`: a word of your own, which a rule can ask for. Any other field is yours to add.
- **What they found.** `--verdict approved`, `rejected`, or a word of your own.

An approval is a verdict that begins with a word of approval (`approved`, `accepted`, `passed`, `verified`, `confirmed`, `checked`, `replicated`, `reproduced`, `cleared`, `signed off`, `ok`, `lgtm`) and says nothing that negates or qualifies it. `Approved: all good` and `approved (second pass)` are approvals: what follows a colon, a dash or a comma, or stands in brackets, is a comment, and is read by the same rule. `approved in principle`, `approved pending the fix`, `Approved: but fix the unit`, `checked and wrong` and `approved - not the footnote` are none. In doubt, a verdict is no approval. `chartbook audit` and `chartbook review ls` name each verdict that begins as an approval and is not counted as one, once, with the words that take it back (`--json`: `verdicts_not_counted`).

A reviewer has one review of each kind for an asset: a later one takes the place of the earlier. In another `role` they speak of something else (approved as `editor`, rejected as `legal`), and both stand. The audit and the page show each verdict, `maya (rejected)` as well as `maya (approved)`.

## 3. When the data is revised

Payrolls are revised from 175,000 to 142,000 an hour before the outlook is published. The audit finds each place that says the old number:

```console
$ chartbook audit
Audit of acme/outlook: FAILED (2 claims, 1 table)
  ✗ claim/payrolls       2 values written are not the stored ones; method reviewed by lee (approved), no code named; text reviewed by sam (approved)
  ✓ claim/unemployment   numbers match; method reviewed by lee (approved), no code named; text reviewed by sam (approved)
  ✓ table/payrolls       numbers match; method reviewed by lee (approved)
2 values written in the text are not the stored ones:
  ✗ chartbook.toml:21: [claims.payrolls] body: [175,000](#jobs): the text says '175,000', the data says '142,000'.
  ✗ notes/outlook.md:3: [175,000](cb:claim/payrolls#jobs): the text says '175,000', the data says '142,000'.
```

You type the new number in both. That makes it another text, and the list says who has to read it:

```console
$ chartbook review ls
acme/outlook: 2 to review
Text, to read again: 1
  ! claim/payrolls   since sam approved: it said “175,000” and says “142,000”
Sign-off, to give again: 1
  ! note/outlook   since kim approved: its text changed; as signoff
Holding: 3 methods, 1 text.
To go through them one at a time:
  chartbook review add
```

Nobody is asked about the table: its numbers are new and its method is the one that was approved. Sam reads one sentence and finds that "a strong month" no longer fits. That is why a number is never filled in for you: somebody has to read the sentence around it. A stored value that moves and still rounds to the number that is typed changes no text, and calls nobody back.

## 4. Name the code, if you want changes to it noticed

A method review covers what `chartbook.toml` declares. To have it cover the program too, name the files, as a path, a folder, a pattern, or a list of them:

```toml
[tables.payrolls]
path = "./tables/payrolls.csv"
code = ["src/payrolls.py", "src/settings.py"]
```

From then on the method review ends when one of those files changes, and says which:

```console
$ chartbook audit table/payrolls
Audit of acme/outlook: OK, 1 review out of date (1 table)
  ! table/payrolls   numbers match; the review of its method is out of date: src/payrolls.py changed since
      To see the change: git diff 8a22f72 -- src/payrolls.py
```

Any change counts, a comment too. Name the files that decide the numbers and leave out the ones that do not. Where no code is named, the line of a method review says `no code named`, and nothing else asks for it. Starting to name code ends the method reviews an asset has, once: nobody had said that they read it. The same key under `[project]` is for every asset with none of its own ({doc}`../reference/configuration`).

## What a review does not see

- **New numbers in a table or a chart that a document draws.** A sign-off is of the document's text. The table's numbers are made by its method, which has a review of its own.
- **A claim's title**, and how a printed table is laid out.
- **Bad data that comes in.** Put a bound or a test on it: both are part of the method.

## 5. Read an audit

Each line starts with a mark:

| Mark | What it says |
|---|---|
| `✓` | Its checks pass, and its reviews hold. |
| `!` | Its checks pass, and a review of it is out of date, or is not an approval. |
| `·` | Its checks pass, and nobody has reviewed it. |
| `✗` | A check failed, or a policy asks more of it. Its line says what in a few words, and the rest is under it or in a list below all the lines: a number in the text, a license, a pin, something it is made from. |

It counts every `\cbcheck` in the paper: those of this project's claims and tables, and those of other pipelines' that the paper cites. Below the lines it says what there is to do, each thing once. Every value written in the paper, a note or a page that is not the stored one is in one list, by its file and line, with what to write. A cause that explains many lines is said once, above them all: with no `chartbook.lock`, the audit says so first, with the line that pins. The findings of a policy are listed last. A finding about another pipeline's asset ends with the line that reviews it here.

The audit exits 1 where it prints `FAILED`: a check that fails, a pin that does not hold, a review file that cannot be read, a review of an asset that is not there (a typo, or one renamed since, here or in a dependency), or a finding of a policy. That is what CI needs, with no option. A review that is out of date, or an asset nobody reviewed, fails the audit only where a `[[policy.reviews]]` rule asks for that review. `chartbook run --check` says the same in its own form, a line for each problem.

A build is often what comes before a review is asked for again, so `chartbook run` says so when it ends. After `Built`, one line counts what the audit would find, and the next is the command to type:

```text
Built backofficedev/us_rates_outlook.
2 reviews are out of date, and 1 review rule is not met. To see which:
  chartbook audit
```

The run still exits 0: a run builds, and the audit judges. The counts are the audit's own, and `chartbook run --json` has them for each pipeline it built, as `reviews_out_of_date_count` and `review_rules_not_met_count`. A project that records no review and whose policy asks for none is told nothing, and so is one where every review holds. Where a review file cannot be read, after a merge left its marks in one say, the line names it: `The reviews could not be read: reviews/slope.toml: ...`.

Name one asset, and the audit is of it alone, with what it rests on drawn below: each asset upstream, the commit a dependency is pinned at, and how its reviews stand.

```console
$ chartbook audit claim/forecast_band
Audit of backofficedev/us_rates_outlook: OK (1 claim, 9 \cbcheck citations)
  ✓ claim/forecast_band   numbers match; method reviewed by lee (approved), no code named; text reviewed by sam (approved)
claim/forecast_band rests on:
  ├── backofficedev/us_treasury_curve:claim/curve_at_end at 7b18df4              ✓ method reviewed by lee (approved), no code named
  │   └── backofficedev/us_treasury_curve:dataframe/fed_yield_curve at 7b18df4   · not reviewed here
  └── backofficedev/treasury_rate_forecasts:table/forecast_eval at 67388ce       · not reviewed here
```

A dependency's asset is `not reviewed here` where this project has no review of it: its owner may have one, which counts where the policy adopts it ({doc}`../reference/configuration`).

Numbers that agree with the text may still be old. Move the pins with `chartbook lock inputs --update` and do not build, and the claims have the numbers of the data before. The audit fails then, marks each such claim and table `made before the pins moved`, and prints `chartbook run`, which makes them again. It knows this from your last build on this computer, so a fresh clone, or a CI job that does not build, cannot tell.

If the project locks its outputs, it ends with whether the data on disk is the data in `chartbook.lock`:

```console
1 output matches chartbook.lock.
```

## 6. What readers see

The asset's page on your site and in a catalog shows its reviews, with the names and notes in them. A badge under the page's title says how they stand and of which kind, by the rule that gives a line of `chartbook audit` its mark: `Reviewed: method, text` where the audit prints `✓`, `Out of date: text` or `Not approved: text` where it prints `!`, and `Not reviewed` where it prints `·`. The lists of claims and tables have the same badge on each row. The page folds a reviewer's earlier reviews away under "Earlier".

A note's page, the document with the numbers, has one line under its title: of the numbers it cites from claims and tables, how many are reviewed, how many have a review out of date, how many are not approved and how many nobody reviewed, each a link to the list under the text ("Where its numbers come from"). A pipeline's page has the same line for its claims and tables. A pipeline with no review of anything has no badge and no such line at all, so a project that never set out to be reviewed is not told `Not reviewed` on every page. A catalog's Diagnostics page counts the claims, tables and models that are reviewed, lists the others, and names the pipelines it leaves out because they record no review. To leave the reviews and the badge out, write `show_reviews = false` under `[project]` in `chartbook.toml`, or see {ref}`config-site` to do it for a catalog or for every site you build.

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

## 7. Check what a change would touch (`--impact`)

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

## 8. Trace upstream pins with `chartbook lineage`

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
