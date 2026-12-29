# Claims, Tables, and Reviews Reference

Detailed rules for units, `cb:` links, LaTeX tables and `\cbcheck`, review policies, `verified_by`, and auditor plugins. For the workflow, see {doc}`../guide/numbers-in-a-paper` and {doc}`../guide/audit-a-result`.

## Units and conversions

A declared unit lets ChartBook convert across conventions (`4.94 pct` vs `0.0494 decimal` vs `494 bps`) and refuses to guess when none is declared.

| Kind | Units |
|---|---|
| Ratios and returns | `decimal`, `pct` (or `%`), `pp`, `bps` |
| Money | `USD`, `USD:k`, `USD:M`, `USD:B`, `USD:T` (any ISO 4217 code, and `BTC`, `ETH`; currencies never convert into each other. Other capitals, `ROE` or `GDP`, are labels) |
| Counts | `count`, `count:k`, `count:M`, `count:B` |
| Time | `sec`, `min`, `hr`, `day`, `wk`; and `mo`, `qtr`, `yr`, which never convert to days |
| Test statistics | `stat` |

Any unit can be per period: `pct/mo`, `USD:B/yr`. Values in the same period convert (`pct/mo` to `bps/mo`); different periods never do, since annualizing a return is a modeling choice. A unit ChartBook does not know (`"index (2015=100)"`) is kept as a label and never converted.

### Units and bounds on dataframe columns

```toml
[dataframes.yields.series.dgs10]
name = "10-year yield"
unit = "pct"
range = { min = 0, max = 25 }
```

`bounds = "probability"`, `"correlation"`, or `"nonnegative"` are shorthands. Missing values are skipped; `NaN` and infinities fail `chartbook run --check`. The older `units = "Percent"` still loads as `pct`.

## `cb:` links and query parameters

- Inside a claim's own `body`, `#key` names one of its values.
- Everywhere else (notes, site pages, write-ups, notebook Markdown), use `cb:` with the asset kind: `cb:dataframe/yields`, `cb:claim/peak_10y#peak`, `cb:table/fit#ols/beta`.
- `?tol=0.05` widens the numeric match tolerance.
- `?as=bps` checks against a converted value when the stored value has a unit.
- `?scale=100` checks a unitless value multiplied by that factor (`[42](cb:claim/fit#share?scale=100)` for a stored `0.42`). A value with a unit ChartBook converts takes `?as=`, never `?scale=`; one whose unit is a label takes `?scale=`.
- Only digits are checked; a label with no digit (`[the peak](#peak)`) checks only that the key exists. Mixing digits and words (`[about 5 percent](#peak)`) is refused, except where the stored value is that very text: a stored `"AR(1)"` is cited as `[AR(1)](#model)`. A label is read as its reader sees it: `[**5%**](#peak)` is `5%`.
- A number is checked to the decimals you wrote: `[4.3%](#peak)` passes for a stored `4.312`, and `[4.31%](#peak)` too. A zero keeps the sign of the value it rounds: a stored `-0.02` is `[-0.0%](#low)`, never `[0.0%](#low)`, which would hide that it is negative. The message of a number that does not match says the one to write, `expected -0.0 pct`. For a number rounded further, `[2,300](#jobs?tol=50)` for a stored `2344`, give the tolerance.
- `chartbook run --check` lists the numbers that do not match. `chartbook docs build` builds the site all the same, and warns of how many there are.
- A standalone `![Caption](cb:chart/curve)` embeds a chart, table, or claim in place (up to 50 embeds per page; notes cannot be embedded).

## Tables: display, data, and `.tex` limits

A table can declare a display file (`path = "./_output/t2.tex"`), structured data in git (`path = "./tables/summary.csv"` or `.toml`), or both (`path` + `data_path` or `[tables.t2.data]`).

When another pipeline depends on a table that has data, its `chartbook.lock` names three things: the table's data, its display file and its preview, each by its hash. `tables.path("acme/paper:table/t2")` gives the display file the lockfile names. If the store does not have that file, or has it with other bytes, it stops and says what to do. Nothing else does: `tables.load` still reads the data, and `chartbook run` and `chartbook snapshot` print a warning and go on. `chartbook lock inputs --check` exits 1 when the pinned file can still be recovered, or the pin itself is broken (its commit is gone from git, or git holds another file there). It warns when only a new drawing exists or could be made. A display file drawn again over the same data does not change the table's own hash: `chartbook lock inputs` says it changed upstream, and `--update` moves to it. A read of the data compares names and sizes; `chartbook lineage --rehash` reads every byte. For a `git` dependency, or one with `mode = "results"`, a display file that git ignores is named only where your store has a snapshot of the pinned commit that holds it.

- `tables.write` writes a `.toml` data file or a `.csv` keyed by one `key_col`. A `.csv` keyed by several `key_cols` is written by your own script (`df.write_csv(tables.data_path("summary"))`).
- Addressing a cell: `table/t2#ols/beta` (or `table/t2#ols/beta/se` for a standard error) in `.toml`; `table/summary#full/1/mean` in `.csv` with `key_cols = ["sample", "horizon"]`.
- **`.tex` rendering limits:** ChartBook reads `tabular`, `tabularx`, `longtable`, `threeparttable`, booktabs rules, `\multicolumn`, `\multirow`, siunitx columns, `\sym{***}` stars, captions, and table notes without TeX installed. It does not read `tblr` (tabularray; use `output = "latex_tabular"` in `modelsummary`). Files are bounded to 512 KB, 500 rows, and 50 columns; `\input` and `\include` inside a table file are not followed. A cell with a command of two or more arguments that ChartBook does not know, `\cbval` among them, leaves the whole table undrawn: write the number with `\cbcheck` instead, or give the table a `preview_path`, which is shown in its place.

## LaTeX checking: `\cbcheck`, decorations, and `export tex`

In LaTeX, `\cbcheck{written}{ref}` checks `written` against a claim value or table cell (`claim/...` or `table/...`). `\#`, `\_` and `\&` inside `ref` are read as `#`, `_` and `&`.

Common regression-table decorations are stripped when parsing `written`:

| Written | Read as |
|---|---|
| `.42`, `{-}.42`, `{0.42}`, `\num[round-precision=2]{0.42}` | 0.42, −0.42 |
| `0.42\sym{***}`, `0.42$^{***}$`, `\mathbf{0.42}^{***}`, `0.42**`, `0.42\tnote{a}`, `.42\dagger` | 0.42 (stars noted) |
| `(0.08)`, `{(0.08)}`, for a `/se` part | 0.08 |

`\sym{...}` and `\textsuperscript{...}` are read as decorations only for stars, daggers, or a single note letter (`\textsuperscript{a}`). A value with stars whose `p_value` is above 0.10 produces a warning (not a failure).

- **Checking and fact-checking workbooks:** `chartbook claims check-tex paper.tex --appendix appendix.tex --appendix fact-check.xlsx --catalog-url https://catalog.example/` checks all `\cbcheck` citations and writes numbered fact-checker appendices: LaTeX (`.tex`), Markdown (`.md`), or a styled Excel IV&V / legal sign-off workbook (`.xlsx`) with `Document Citations` and `Assets & Lineage` sheets and clickable catalog links. Listing `tex_files = ["paper/main.tex"]` in `[project]` makes `chartbook run --check` check them automatically.
- **Which files are read:** the paper, and what it reads in with `\input`, `\include`, `\subfile`, `\import`, `\subimport` or `\InputIfFileExists`, and the file of a table it puts in with `\cbtable`. Paths are looked for as LaTeX does, from the main file's folder, and for an imported file from its own folder first. Comments, `verbatim`, and what follows `\end{document}` or `\endinput` are skipped.
- **A macro of your own round `\cbcheck`,** `\newcommand{\chk}[2]{\cbcheck{#1}{claim/fit\##2}}`, is not read: what you give to `\chk` is not checked, and a note says so. Write `\cbcheck` where the number is.
- **When a file is not there:** `\input{sections/intro}` or `\input{intro.tex}` fails the check. There is only a note, and the citations in the file are not checked, where git ignores the file (the build has not written it yet) or the project is not in git, the path is made of a macro (`\input{\PathToOutput/t.tex}`; list that file in `tex_files`), or the file is outside the project. A file the paper itself asks about first (`\IfFileExists`) never fails, nor does a bare name such as `\input{intro}`, which LaTeX may find elsewhere.
- **Exporting macros:** `chartbook export tex paper/chartbook-values.tex` writes `\cbval{claim/...}{key}`, `\cbvallink{claim/...}{key}`, `\cbtable{...}`, and `\cbchart{...}` macros for `\input` in LaTeX. Pass `--catalog-url https://catalog.example/` to enable clickable `\href` links in `\cbvallink` and `\cbcheck` (toggleable in LaTeX with `\cbLinkstrue` / `\cbLinksfalse`; `\cbval` stays purely expandable). (With `--json`, `chartbook claims check-tex` lists each citation with its `macro`: `cbcheck`, `cbval`, `cbtable` or `cbchart`. See {doc}`json`.)
- **Splitting manifests:** `[project] includes = ["./claims/*.toml"]` lets you split asset declarations across TOML files; paths inside them remain relative to the pipeline folder.

## Reading claims and tables from Python or CLI

```python
from chartbook import claims, tables

c = claims.load("peak_10y")
c["peak"].value          # 5.0213
c["peak"].as_unit("bps") # 502.13

tables.get("table/table6#S1B1/alpha").as_unit("bps/mo")
tables.load("table/table6").to_dataframe()  # a polars DataFrame, where the data is a .csv
```

CLI commands: `chartbook ls claims`, `chartbook claims show <name>`, `chartbook claims get claim/<name>#<key> --as bps`, `chartbook claims write`, `chartbook ls tables`, `chartbook tables show <name>`, `chartbook tables get table/<name>#<row>/<col>`, `chartbook tables write`.

## Reviews: scopes, policies, `verified_by`, and auditors

| `--scope` | Vouches for | Goes stale when |
|---|---|---|
| `value` (default) | these exact numbers; of a model, its file and its scores | the data changes, or the definition changes (write-up included), or a number is typed otherwise (`4.4%` for `4.37%`), or a model's scores change |
| `definition` | the method: text, lineage, units, and checks | the definition changes; a data refresh leaves it current |

- **What a definition is:** the body and the write-up (`docs`), `depends_on`, `units`, `bounds`, `verified_by`, the format of the data and a table's key columns; for a chart, a dataframe or another asset, what its entry declares and its write-up. Never the data, a path, or `publish`, `keep` and `lock`.
- **A checked number is not in it.** In the body and the write-up, the text of a link to one value, `[4.26%](#ten_year)` or `[4.26%](cb:claim/curve#ten_year)` or `[0.42](cb:table/fit#ar1/rmse)`, is left out of the definition's hash (`spec_hash`) when it has a digit in it: a number, a date, a name such as `AR(1)`. `chartbook run --check` holds that text to the stored value, and you type it again at each refresh. The link's key stays in, and so does a link whose text is words, a link to a whole claim or to a chart, and every word outside the links. The store's `definition.json` and a pin hold the text as typed; `content_hash` covers it.

- **Where reviews live:** `./reviews/<asset>.toml` by default (or `[project] reviews`: e.g., `reviews = ["./audit/*.toml"]` writes `./audit/<asset>.toml`). Files are append-only in git and never change the asset's own hash.
- **A review of a model is of its scores too.** `chartbook review add model/net` writes their hash (`scores_hash`), and the scores themselves (`scores`) where they are at most 50 and short. Score the model again, on newer test data say, and the review is out of date, though the model's file is the same: the audit, the model's page and `chartbook get-docs` say which score changed, `rmse was 0.214 and is 0.198`. A score added or taken away counts, and so does a metrics file that is not there. One written another way does not (`0.50` for `0.5`, another order). Nothing is rounded: `0.3` and `0.30000000000000004` are two scores, so write the file with the digits you mean to stand by, `round(rmse, 6)`. A review made before 0.9.0 has no record of the scores. Of a model that has scores it is out of date, and `chartbook audit`, `chartbook review ls` and `chartbook run --check` print the line that records it again, as they do for a definition reviewed before 0.9.0: `chartbook review add model/net --verdict approved --set reviewer=maya`. Look at the scores before you type it: the new review is of the ones there now. A model with no scores keeps its reviews.
- **Which fields a review has:** any you like, and each is shown. ChartBook reads `verdict` (what a policy matches and what gives the line its mark), `reviewer`, `role` and `reviewed_at`. A name that is nearly one of these, `verdit`, is said by `chartbook run --check` and by `chartbook review add`, and so is `status = "approved"` in a review written by hand with no `verdict`.
- **Which review is a person's last word:** the one with the latest `reviewed_at`, whatever its time zone. One written by hand may leave its moment open, with no `reviewed_at`, a day alone, or a time with no zone. It is then after the reviews above it in its file and before those below, as far as their times allow. So a rejection added below an approval takes it back. Where that does not settle it, as between two files, the approval counts as the earlier: give both a time with a zone, `2026-12-01T10:00:00Z`.
- **Policies (`[[policy.reviews]]` and `[policy.units]`):** a review rule counts approvals. A rejection, a review with no verdict, or a verdict in a word of your own meets a rule only where the rule's `match` names that verdict.

```toml
[[policy.reviews]]
kinds = ["claim"]
scope = "value"
min_count = 1
match = { reviewer_type = "human", verdict = "approved" }
label = "A person approved the current numbers"

[policy.units]
require_units = true  # or ["claims", "tables"]
```

- **Dependencies (`[policy.dependencies]`):**
  - `reviews = "own"` (default): only reviews in this repository count; review dependency assets locally with `chartbook review add dep:claim/name --verdict approved`.
  - `reviews = "adopt"`: adopt current reviews from the dependency's pinned commit or snapshot. A model's scores are compared with the ones that the pinned snapshot holds.
  - Whole-dependency review: `chartbook review add acme/rates --verdict approved --set reviewer=desk` vouches for all of `acme/rates` at the pinned commit/snapshot.

- **Automated verifiers (`verified_by`):**

```toml
verified_by = [
    { tool = "pytest", target = "tests/test_spreads.py::test_bounds" },
    { tool = "command", run = "Rscript tests/check_spreads.R" },
    { tool = "lean", file = "proofs/Bounds.lean", theorem = "spread_nonneg" },
]
```

  `chartbook run --check` verifies the files exist; `chartbook audit --run-verifiers` executes them (only in trusted folders; dependency verifiers are never run). A `pytest` verifier runs in the Python ChartBook runs in. Where ChartBook was installed by itself (`uv tool install`, `pipx` or `uvx`), it runs in the project's `.venv` or pixi environment, else in the one you have active.

- **Auditor plugins:** Packages can register `chartbook.auditors` entry points, run via `chartbook audit --auditor NAME` or enabled in `~/.chartbook/settings.toml` (`[auditors] enabled = ["my_auditor"]`). A plugin has to be in the environment ChartBook runs in: `uv tool install chartbook-cli --with my-auditor`.
