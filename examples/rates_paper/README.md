Rates Paper
===========

## Why this example

A paper's numbers come from code that keeps running after the text is written. The data moves: the Fed revises a yield, a coauthor refits the model on a longer sample. The tables are made again, but the abstract still has last quarter's number, and it is a referee or a coauthor who catches it, if anyone does.

This is a short note on Treasury yields, written in LaTeX, in which every number is tied to the pipeline that made it. ChartBook checks each one when the paper is built. When the data moves, the build stops at the line whose number no longer matches, and says what it should be.

## About this project

This pipeline has no data. It cites the results of two others:

- `yield_curve`: where the curve stood at the end of the sample, a claim.
- `rate_forecast`: an AR(1) forecast of the 10-year yield and its errors, a table.

On [December 31, 2025](cb:yield_curve:claim/curve_at_end#as_of) the 10-year yield was [4.26%](cb:yield_curve:claim/curve_at_end#ten_year), [79 bps](cb:yield_curve:claim/curve_at_end#slope_10y_2y) above the 2-year. At one day the forecast misses by [5.47 bps](cb:rate_forecast:table/forecast_eval#h1/rmse), as much as assuming no change. Each of those numbers is a link: ChartBook checks it against its source, on every build.

![Table 1: forecast errors by horizon](cb:table/rmse_by_horizon)

![Figure 1: forecast errors by horizon](cb:chart/rmse_by_horizon)

![How far the 10-year yield may move in a month](cb:claim/forecast_band)

The paper is [`paper/main.tex`](paper/main.tex).

## Quick start

It needs a git checkout of the repository, not a downloaded copy: it reads the other two pipelines from git.

```bash
chartbook run
```

That pins the two pipelines it cites, makes the paper's own results, writes the values the paper inputs, checks every number in it, and compiles the PDF where `pdflatex` is installed. Without TeX, the PDF is skipped and the rest is built: ChartBook needs no TeX.

## Why `mode = "results"`

A coauthor who edits the prose should not need the Fed's data, a licence for it, or the upstream builds to make the PDF. In `chartbook.toml`:

```toml
[dependencies]
"backofficedev/yield_curve" = { path = "../yield_curve", mode = "results" }
"backofficedev/rate_forecast" = { path = "../rate_forecast", mode = "results" }
```

`mode = "results"` reads only what those pipelines committed, their claims and tables, from git at the commit `chartbook.lock` pins. Nothing of theirs is built, and no snapshot of theirs is needed: `chartbook lock inputs` reads what the paper cites from git and keeps a copy in your store.

## What to try

```bash
chartbook run --check                 # every link, embed and \cbcheck, and the review rule
chartbook claims check-tex            # the paper's numbers alone
chartbook audit                       # each claim and table, its reviews, and what it rests on
chartbook audit --impact rate_forecast:table/forecast_eval    # what rests on that table
chartbook tables show table/rmse_by_horizon
chartbook claims get claim/forecast_band#half_width --as pp
```

Change a number in `paper/main.tex`: in Section 1, the 10-year yield, `\cbcheck{4.26\%}{yield_curve:claim/curve_at_end\#ten_year}`, to `4.30\%`. `chartbook claims check-tex` names the line and the value it should be.

## How the paper gets its numbers

`chartbook export tex paper/chartbook-values.tex`, the build's export step, writes one file of macros. The paper inputs it:

```latex
\input{chartbook-values.tex}

At one day the slope is \cbval{rate_forecast:table/forecast_eval}{h1/slope}.
The 10-year yield was \cbcheck{4.26\%}{yield_curve:claim/curve_at_end\#ten_year}.
\cbtable{rmse_by_horizon}
\cbchart[width=0.65\textwidth]{rmse_by_horizon}
```

- `\cbval` prints a value: nothing is typed, so nothing can be typed wrong.
- `\cbcheck` prints the number as written, and `chartbook claims check-tex` checks it against its source, to the precision written. `79 bps` is checked against a value stored in percentage points.
- `\cbtable` and `\cbchart` include this pipeline's Table 1 and Figure 1. Each number in Table 1's `.tex` is itself a `\cbcheck` of `rate_forecast`'s table.

The build then writes `paper/fact-check.tex` (a numbered list of every `\cbcheck` and what it was checked against, printed as an appendix) and `paper/fact-check.xlsx` (an Excel IV&V / legal fact-checking workbook listing every citation, review status, and upstream asset). Pass `--catalog-url https://your-catalog.example/` to `chartbook export tex` and `chartbook claims check-tex` to make numbers in both the PDF (`\cbvallink`, `\cbcheck`, toggled off with `\cbLinksfalse`) and Excel link straight back to your catalog.

## Reviews

A check that a number matches its source says nothing of whether it is the right number. Is "the 10-year yield" the zero-coupon yield, on the last day of the sample, in percent? That is a judgement about what the claim means, so `[[policy.reviews]]` in `chartbook.toml` asks a person for it: a current definition review of every claim the paper cites, its own and the two it pins. Whether the values are the ones the source holds is mechanical, and an AI agent may check that. The reviews are in `reviews/`, recorded with:

```bash
chartbook review add claim/forecast_band --scope definition --set reviewer=jeremy --set reviewer_type=human --set verdict=approved
chartbook review add claim/forecast_band --scope value --set reviewer=factcheck-agent --set reviewer_type=ai --set verdict=approved
```

A definition review holds while the claim's text, inputs and units stay the same. A value review goes stale when its numbers change.

## When the upstream results change

The paper reads `yield_curve` and `rate_forecast` at the commit `chartbook.lock` pins. After they commit new results, nothing here moves until:

```bash
chartbook lock inputs --update
chartbook run
```

If a number the paper typed no longer matches, the build stops at that line.

## When the build rewrites committed files

The paper's claims (`claims/*.toml`) and Table 1's numbers (`tables/rmse_by_horizon.csv`) are committed, and the build writes them. Built on other data (the examples' mock data, or after the Fed revises a yield), they change, and `chartbook snapshot` refuses:

```text
the build rewrote claims/forecast_band.toml, tables/rmse_by_horizon.csv. Review the diff (`git diff`) and commit, then snapshot.
```

That diff is worth reading: it is which of the paper's numbers moved.

## A note on `chartbook.lock`

In your own project, commit `chartbook.lock`. This example git-ignores it: it pins a commit of this repository, and each clone builds the examples at its own.
