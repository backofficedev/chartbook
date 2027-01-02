# Audit What a Result Rests On

> "Our outlook is out in an hour, and one number was revised this morning. Which sentences does somebody have to read again?"

`chartbook audit` checks each number in the text against the data and walks everything a claim, table or chart rests on. `chartbook review add` records in git who approved what. `chartbook review ls` lists what is left to review.

## The two kinds of review

| | `method` | `text` |
|---|---|---|
| Says | It is made the right way. | What is written is right. |
| Covers | What `chartbook.toml` declares: what it is made from, its units, bounds, tests and write-up. And its code, where that is named. | The text as it is typed, the numbers in it included. |
| Ends when | One of those changes. Never when the data is refreshed: the method makes the numbers. | A word or a typed number changes, or the data moves away from a number that is typed. |
| Of | A dataframe, table, chart, model, notebook or claim | A claim, a note or a file |

A claim takes both. They are apart so that each change calls back one person: reword the sentence and its reader reads it again, and change how the number is made and the analyst does. A number quoted from a publication has no method here. It is text.

## 1. Begin with one rule

Nothing has to be reviewed until you say so. The shortest rule that is worth having: a person reads every claim. Put it in `chartbook.toml`:

```toml
[[policy.reviews]]
label = "A person read every claim"
kinds = ["claim"]
scope = "text"
match = { reviewer_type = "human" }
```

Now `chartbook review ls` lists the claims that nobody has read:

```console
$ chartbook review ls
acme/outlook: 2 to review
Text, not yet read: 2
  · claim/payrolls
  · claim/unemployment
To go through them one at a time:
  chartbook review add
```

On the list is each review that a rule asks for and nobody has given, and each that is out of date ({ref}`how to write rules <review-policies>`). With no rule, what nobody reviewed is on no list.

An outlook that several people answer for asks for more. This one has a table, two claims and the document that cites them. Its policy asks for the method of each table and claim too, and for a sign-off: a review of the document's text, by the person who signs it.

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

## 2. Record a review

Name the asset, the kind and the verdict:

```console
$ chartbook review add table/payrolls --scope method --verdict approved
Added a review of the method of acme/outlook:table/payrolls: reviews/payrolls.toml
```

Or type `chartbook review add` alone, and it shows each review on the list in turn and asks:

```console
$ chartbook review add --scope text
[1 of 2] claim/payrolls: text
  Employers added [175,000](#jobs) jobs in May, a strong month.
  jobs = 175,000 persons
  Made from dataframe/jobs.
Approve, reject, skip or quit? [a/r/s/q] a

[2 of 2] claim/unemployment: text
  The unemployment rate was [3.9%](#rate).
  rate = 3.9 pct
  Made from dataframe/jobs.
Approve, reject, skip or quit? [a/r/s/q] a

2 approved.
Commit reviews/payrolls.toml, reviews/unemployment.toml.
Left for a role: 1 as signoff. If that is you:
  chartbook review add --set role=signoff
```

Each answer is recorded when it is given, so stop where you like. A review that a rule asks of a role is left out until you say that the role is yours, so nobody signs the document by typing `a` once more.

The review goes into `reviews/payrolls.toml`. Commit it: the history of that file is who approved what, and when. Of the two kinds only one fits a table or a note, so there `--scope` may be left out.

If several people review the same claims, pull before you begin and push when you are done. Where git still stops at a file in `reviews/`, keep both entries whole, each from its `[[review]]` line.

- **Who.** The reviewer is the name git has for you, and what you type at a terminal is marked `reviewer_type = "human"`.
- **In what role.** `--set role=signoff`, `role=factcheck`, `role=legal`: a word of your own, which a rule can ask for. Any other field is yours to add.
- **What they found.** `--verdict approved`, `rejected`, or a word of your own. An approval with a condition (`approved pending the fix`) is no approval ({ref}`which verdicts are <review-policies>`).

A reviewer has one review of each kind for an asset, and a later one takes the place of the earlier. In another `role` they speak of something else, and both stand.

(agent-first-read)=
### A first read by an agent

An AI agent can read every sentence before a person does. It names itself:

```console
$ chartbook review add claim/unemployment --scope text --verdict approved --set reviewer=claude
Added a review of the text of acme/outlook:claim/unemployment: reviews/unemployment.toml
```

Away from a terminal a review is marked `reviewer_type = "ai"`, and the audit shows it as `claude (ai, approved)`. One in the name git has for you is refused there, and so is one marked as a person's. The rule of step 1 asks for a human, so the claim stays on your list: `approved by claude, not by a person`. **A rule with no `match` is met by an agent's approval too.** Where you mean a person, write `match = { reviewer_type = "human" }`.

ChartBook cannot tell a person from a program that types at a terminal. [Signed commits](https://docs.github.com/en/authentication/managing-commit-signature-verification) show whose key was used, which says more where an agent has no access to that key.

## 3. When the data is revised

Payrolls are revised from 175,000 to 142,000 an hour before the outlook is published. The sentence and the document still say the old number, so nobody's review of them counts any more, and the list begins with them:

```console
$ chartbook review ls
acme/outlook: 2 numbers to type again
Typed numbers that are not the stored ones: 2
  ! note/outlook     it says “175,000” and the data says “142,000”
  ! claim/payrolls   it says “175,000” and the data says “142,000”
  Type each again, and then the text can be reviewed. To see where they are:
    chartbook run --check
Holding: 3 methods, 1 text.
```

`chartbook audit` has the same, with the file and the line of each:

```console
$ chartbook audit
Audit of acme/outlook: FAILED (2 claims, 1 table)
  ✗ claim/payrolls       2 values written are not the stored ones; method reviewed by lee (approved); the review of its text is out of date: it says “175,000” and the data says “142,000”
      ✗ the policy asks more of it: see below
  ✓ claim/unemployment   numbers match; method reviewed by lee (approved); text reviewed by sam (approved)
  ✓ table/payrolls       numbers match; method reviewed by lee (approved)
1 other asset has a review that is out of date:
  ! note/outlook   the review of its text is out of date: it says “175,000” and the data says “142,000”
2 values written in the text are not the stored ones:
  ✗ chartbook.toml:20: [claims.payrolls] body: [175,000](#jobs): the text says '175,000', the data says '142,000'.
  ✗ notes/outlook.md:3: [175,000](cb:claim/payrolls#jobs): the text says '175,000', the data says '142,000'.
2 rules of the policy are not met:
  ✗ A person read every claim: claim/payrolls needs a text review
  ✗ The outlook is signed: note/outlook needs a text review as signoff
To see what is to review:
  chartbook review ls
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

Nobody is asked about the table: its numbers are new and its method is the one that was approved. Sam reads one sentence and finds that "a strong month" no longer fits:

```console
$ chartbook review add --scope text
[1 of 1] claim/payrolls: text
  Employers added [142,000](#jobs) jobs in May, a strong month.
  jobs = 142,000 persons
  Since sam approved (2027-01-01): it said “175,000” and says “142,000”.
  Made from dataframe/jobs.
Approve, reject, skip or quit? [a/r/s/q] r
Why, in one line? 142,000 is not a strong month

1 rejected.
Commit reviews/payrolls.toml.
Left for a role: 1 as signoff. If that is you:
  chartbook review add --set role=signoff
```

That is why a number is never filled in for you: somebody has to read the sentence around it. A sentence that was rejected stays on the list, with the reason, until whoever writes it changes it. Then it is to be read again. A rejected method waits for the person who rejected it: once it is mended, the list has the line for them to type.

```console
$ chartbook review ls
acme/outlook: 1 to review, 1 to change
Sign-off, to give again: 1
  ! note/outlook   since kim approved: its text changed; as signoff
Not approved, to change first: 1
  ! claim/payrolls   sam rejected it: “142,000 is not a strong month”
  Whoever writes it changes it, and then it is reviewed again.
Holding: 3 methods, 1 text.
To go through them one at a time:
  chartbook review add --set role=signoff
```

Before Kim signs again, the walk prints the line that shows what changed in the document: `git diff 902632c -- notes/outlook.md`. A stored value that moves and still rounds to the number that is typed changes no text, and calls nobody back.

## 4. Name the code, if you want changes to it noticed

This is optional. A method review covers what `chartbook.toml` declares. To have it cover the program too, name the files, as a path, a folder, a pattern, or a list of them:

```toml
[tables.payrolls]
path = "./tables/payrolls.csv"
key_cols = ["month"]
code = ["src/payrolls.py", "src/settings.py"]
```

From then on the method review ends when one of those files changes, and says which:

```console
$ chartbook review ls
acme/outlook: 1 to review
Method, to review again: 1
  ! table/payrolls   since lee approved: src/payrolls.py changed
Holding: 2 methods, 3 texts.
To go through them one at a time:
  chartbook review add
```

The walk shows Lee the line to type, `git diff a8f5cff -- src/payrolls.py`, and so does `chartbook audit`.

Any change counts, a comment too. Name the files that decide the numbers and leave out the ones that do not. Starting to name code ends the method reviews an asset has, once: nobody had said that they read it. The same key under `[project]` is added for every asset ({ref}`config-code`).

## What a review does not see

- **New numbers in a table or a chart that a document draws.** A sign-off is of the document's text. The table's numbers are made by its method, which has a review of its own.
- **A new sentence in a claim that a document draws.** Whoever reads that claim is called back, and whoever signed the document is not.
- **A claim's title**, and how a printed table is laid out.
- **Bad data that comes in.** Put a bound or a test on it: both are part of the method.

## 5. Read an audit

Each line starts with a mark:

| Mark | What it says |
|---|---|
| `✓` | Its checks pass, and its reviews hold. |
| `!` | Its checks pass, and a review of it is out of date, or is not an approval. |
| `·` | Its checks pass, and nobody has reviewed it. |
| `✗` | A check failed, or a policy asks more of it. Its line says what in a few words, and the rest is under it or in a list below all the lines: a number in the text, a license, a pin, something it is made from. Where a policy asks for another review, the badge on its page is not green either: `Reviewed: method; to review: text`. |

Below the lines it says what there is to do, each thing once: every number in the paper, a note or a page that is not the stored one, by its file and line, and last each rule that is not met.

The audit exits 1 where it prints `FAILED`, so CI needs no option. A review that is out of date, or an asset nobody reviewed, fails it only where a `[[policy.reviews]]` rule asks for that review.

A build is often what puts a review out of date, so `chartbook run` says so when it ends. It still exits 0: a run builds, and the audit judges.

```text
Built backofficedev/us_rates_outlook.
2 reviews are out of date, and 1 review rule is not met. To see what is to review:
  chartbook review ls
```

Name one asset, and the audit is of it alone, with what it rests on drawn below: each asset upstream, the commit a dependency is pinned at, and how its reviews stand. The tree ends where a dependency reads a project that yours does not: `read by acme/spreads, not by this project`. That is its owner's to check.

```console
$ chartbook audit claim/forecast_band
Audit of backofficedev/us_rates_outlook: OK (1 claim, 9 \cbcheck citations)
  ✓ claim/forecast_band   numbers match; method reviewed by lee (approved); text reviewed by sam (approved)
claim/forecast_band rests on:
  ├── backofficedev/us_treasury_curve:claim/curve_at_end at e661106              ✓ method reviewed by lee (approved)
  │   └── backofficedev/us_treasury_curve:dataframe/fed_yield_curve at e661106   · not reviewed here
  └── backofficedev/treasury_rate_forecasts:table/forecast_eval at 61c10ba       · not reviewed here
```

A dependency's asset is `not reviewed here` where this project has no review of it. Its owner may have one, which counts where your policy adopts it (`[policy.dependencies]`, {ref}`the rules <review-policies>`).

Numbers that agree with the text may still be old. Where the pins moved and nothing was built since, the audit fails, marks each such claim and table `made before the pins moved`, and prints `chartbook run`. It knows this from your last build on this computer: a fresh clone, or a CI job that does not build, cannot tell.

If the project locks its outputs, it ends with whether the data on disk is the data in `chartbook.lock`:

```console
1 output matches chartbook.lock.
```

## 6. What readers see

An asset's page, on your site and in a catalog, shows its reviews, with the names and notes in them. A badge under its title says how they stand: `Reviewed: method, text`, `Out of date: text`, `Not approved: text` or `Not reviewed`. It is green only where every kind of review the asset takes is there: a claim with `Reviewed: method` is grey, since nobody has read its sentence. What no person approved says who did: `Reviewed: method, text (ai)`. A note says under its title how many of the numbers it cites are reviewed ({doc}`../reference/sites`).

A project with no review of anything shows no badge. To leave reviews out of the sites, write `show_reviews = false` under `[project]` ({ref}`config-site`).

```{image} ../_static/screenshots/guide-reviewed-claim-light.png
:alt: The page of a claim: under its title the badge Reviewed: method, text, and below it the sentence, the stored value and the two reviews
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-reviewed-claim-dark.png
:alt: The page of a claim: under its title the badge Reviewed: method, text, and below it the sentence, the stored value and the two reviews
:class: only-dark cb-screenshot
:align: center
```

## 7. Before a change: what rests on this?

Before you edit a table or a dataset, ask what depends on it:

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

The first part is this project, read from its folder as it is now. The second is every other pipeline in your catalog, so the owner of a dataset sees who rests on it, from the project where it is made:

```console
$ cd ../us-treasury-curve
$ chartbook audit --impact claim/curve_at_end
Nothing in this project depends on claim/curve_at_end: no asset, no citation.
In the catalog, 7 assets of 1 other pipeline depend on it, by the newest snapshot of each:
  backofficedev/us_rates_outlook at 54763f7, made 2027-01-01 15:20 UTC
    backofficedev/us_rates_outlook:claim/curve_slope
    backofficedev/us_rates_outlook:claim/forecast_band
    backofficedev/us_rates_outlook:note/yield_outlook            by a link
    backofficedev/us_rates_outlook:table/forecast_band_summary
    backofficedev/us_rates_outlook:chart/forecast_band_visual    2 steps away
    backofficedev/us_rates_outlook:claim/band_asymmetry_check    2 steps away
    backofficedev/us_rates_outlook:claim/headline_risk_summary   2 steps away
What a pipeline changed since its snapshot is not known here, nor what its paper cites.
```

That second part is as old as each pipeline's newest snapshot, and says which one. A paper is in no snapshot, so what another pipeline's paper cites is known only in that pipeline's own project. Outside any project, name the asset with its pipeline, `chartbook audit --impact backofficedev/us_treasury_curve:claim/curve_at_end`, and the catalog answers alone.

On the site, an asset's page has the same in two lists: **Used by**, what names it in `depends_on` and the claims that show it or cite a number of it, and **Cited by**, the notes, write-ups and tables whose text links to it.

## 8. Which versions was it built on?

`chartbook lineage` shows the exact commit or snapshot of every pipeline upstream:

```console
$ chartbook lineage
backofficedev/us_rates_outlook (this folder)
├── backofficedev/treasury_rate_forecasts: pinned from its git clone at 61c10ba; not walked further
└── backofficedev/us_treasury_curve: pinned from its git clone at e661106; not walked further
No gaps.
```

This paper takes only claims and tables, from git (`mode = "results"`). A pipeline that reads another's data shows each snapshot upstream, and theirs in turn. `chartbook lineage --check` exits 1 where there is a gap.

One pipeline may be read at two versions, once by you and once by a pipeline between that was built earlier. Nothing fails, and lineage says it:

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

Lineage looks upstream, at whole pipelines. For what one claim rests on, type `chartbook audit claim/NAME`; for what rests on an asset, `chartbook audit --impact`.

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
