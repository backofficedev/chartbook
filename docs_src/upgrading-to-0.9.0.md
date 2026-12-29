# Upgrading to 0.9.0

ChartBook 0.9.0 is not released yet: this page grows with it.

ChartBook is now two packages. **`chartbook-cli`** is the `chartbook` command, which you install once. **`chartbook`** is a small package for a project's own environment, which its scripts read data with. A project no longer takes ChartBook's versions of polars, DuckDB and the rest.

Stores and `chartbook.toml` need no change. Coming from 0.7 or earlier, do {doc}`upgrading-to-0.8.0` first.

## Once on your computer

Install the command. The first line is only for someone who had installed ChartBook as a tool before:

```bash
uv tool uninstall chartbook
uv tool install chartbook-cli
```

With pipx: `pipx uninstall chartbook`, then `pipx install chartbook-cli`. Uninstall the old one first, since both have a command called `chartbook`. If you upgraded the old one already, with the line that 0.8.0 gives, the next `chartbook` command says what to type.

Then open a new terminal, activate nothing, and look at which one answers:

```bash
chartbook --version
```

- **It says 0.8.0:** another environment, often conda's base, has an old one that comes first on your `PATH`. In that environment, type `pip uninstall chartbook`, or `pip install -U chartbook` if something there uses it.
- **The command is not found:** type `uv tool update-shell` (with pipx, `pipx ensurepath`), and open a new terminal. If you uninstalled the old one last, it took the new one's command with it: `uv tool install --force chartbook-cli` puts it back (with pipx, `pipx reinstall chartbook-cli`).

Later, `uv tool upgrade chartbook-cli` or `pipx upgrade chartbook-cli` brings a newer one. From 0.9.0 on, `chartbook` tells you when there is one, at most once a day ({ref}`how, and how to turn it off <update-notice>`). The `chartbook` in a project stays as it is pinned there.

## Once in each project

**1. List what your scripts use.** ChartBook used to bring these. Add yours before you upgrade:

| Your scripts | Add |
|---|---|
| import pandas, or call `data.load(..., format="pandas")` | `pandas` and `pyarrow` |
| import numpy, pyarrow, duckdb, openpyxl, requests or jinja2 | the same name |
| import yaml | `pyyaml` |
| import dateutil | `python-dateutil` |
| call pandas' `to_latex()` or `.style` | `jinja2` |
| call `data.sql()`, or read a DuckDB source | `"chartbook[sql]"`, in place of `chartbook` |

```bash
uv add pandas pyarrow
```

Without uv, add them to `requirements.txt`.

If you miss one, the build stops with a message such as `No module named 'pandas'`, once the old packages are gone. With uv, the `uv sync` below takes them out. pip leaves them where they are, so with pip you see it only in a new environment: make one and build there to be sure.

**2. Install 0.9.0, build, and commit.** A build of `python …` or `doit` runs in the project's `.venv`, whether or not it is active. If the project uses a conda environment, or a virtual environment by another name, activate it first. Where `pip` put `chartbook-cli` in an environment you work in, such as conda's base, a build runs in whichever environment is active, and so in base if you do not activate the project's.

::::{tab-set}
:sync-group: installer

:::{tab-item} uv
:sync: uv
```bash
uv add "chartbook>=0.9.0"
uv sync
chartbook run
git add -A
git commit -m "Move to ChartBook 0.9"
```
:::

:::{tab-item} pip
:sync: pip
Write `chartbook>=0.9.0` in `requirements.txt`, in place of the line for `chartbook` there. Activate the project's environment first, so that `pip` is its own. On Windows the first line is another one: `.venv\Scripts\Activate.ps1` in PowerShell, `source .venv/Scripts/activate` in Git Bash, `.venv\Scripts\activate.bat` in cmd. If it fails, stop there, since `pip` would install into another Python. If PowerShell says that running scripts is disabled on this system, type `Set-ExecutionPolicy -Scope Process RemoteSigned` first, which holds for that window alone.

```bash
source .venv/bin/activate
pip install -r requirements.txt
chartbook run
git add -A
git commit -m "Move to ChartBook 0.9"
```
:::

::::

If you call `data.sql()`, keep the extra in that line: `chartbook[sql]>=0.9.0`. `chartbook.lock` may not have changed, and a project with no dataframes and no dependencies has none.

With conda, the line for `chartbook` is in `environment.yml` or `requirements.txt`; with pixi, in `pixi.toml`. Change it there, bring the environment up to date as you do for any package, and build with it active.

**3. Bring the agent files up to date,** if the project has them. A project made by `chartbook init` has its own copy of the Claude skill:

```bash
chartbook install claude-skill --project
```

If you ran `chartbook install agents` there, run that again too. Then commit, and type `chartbook run` before the next `chartbook snapshot`, which asks for a build of the commit it is made from.

If the project reads a folder or a table from another pipeline, `chartbook run` writes `chartbook.lock` once more in a new form and says so. A folder has one hash in place of a list of its files, so git may show many deleted lines. No pin has moved.

## In CI

Add a line that installs the command, before the first `chartbook`:

```yaml
- run: pipx install chartbook-cli
```

GitHub's runners have pipx. Where the job installs uv first, `uv tool install chartbook-cli` works too.

## To keep everything in one environment

Install `chartbook-cli` in the project's environment where you had `chartbook`, and change the name in `pyproject.toml` or `requirements.txt`. It brings `chartbook` at the same version, and DuckDB, pyarrow, numpy and openpyxl as 0.8.0 did. pyarrow must now be 23.0.1 or newer, where 0.8.0 took 16: if your `requirements.txt` names an older one, raise it. It does not bring pandas: list that yourself.

An Arrow or Feather file built again with a newer pyarrow can have other bytes for the same rows, and `chartbook snapshot` then stops at the output lock. If the data is what you expect, type `chartbook lock outputs --update`. Parquet files are not affected.

If you later go back to `chartbook` alone, uninstalling the other one takes the `chartbook` command out of that environment. `uv sync --reinstall-package chartbook`, or `pip install --force-reinstall chartbook`, puts it back. To go back to 0.8.0, uninstall `chartbook-cli` first, then type `pip install chartbook==0.8.0`.

## If a CSV of `[tables.*]` has codes in it

A column that has a code such as `01001` or `912828E4` is text now, every cell of it, so `claims.get` and `tables.get` give `"48001"` where 0.8.0 gave the number 48001. No hash changes and no review has to be made again: both are of the file's own bytes.

## If a script reads `--json`

Every command has the flag now, and all of them answer in one form: what was printed before is under `result`, beside `ok` and `warnings`. `chartbook ls --json` has a list for each kind of asset, as `result.dataframes`. `chartbook ls claims` and `chartbook ls tables` list those of every pipeline in the catalog, after the project's own. A few keys have another name: the {doc}`changelog` lists them, and {doc}`reference/json` has the keys of every command.

## If you build sites with Sphinx or MkDocs

The extra belongs to the command now: `uv tool install "chartbook-cli[sphinx]"`, or `"chartbook-cli[mkdocs]"`. Name every extra you use in that one line, as in `"chartbook-cli[sphinx,databricks]"`: each install replaces the one before. Take `[sphinx]` out of the project's own line for `chartbook`: pip and uv only warn about it, and install no Sphinx.

`chartbook docs build` has no `--publish-dir` any more. It did nothing: take it out of a script. `chartbook publish --publish-dir` is the one that stages files.

## If you publish a site

Build it again with `chartbook docs build`, and publish that. In a site that 0.8.0 built, a Plotly chart has a button that sends the chart and its data to Plotly's servers when a reader clicks it. The first build over such a site asks before it replaces it: type `y`.

## If you work with others

Upgrade together. ChartBook 0.8.0 reads the new lockfile, but its `chartbook lock inputs --update` writes the long lists back and takes out the hashes of display files. A site or a catalog that 0.8.0 builds shows the reviews that `show_reviews = false` leaves out, and for a catalog it does not say so.

## If you use `cruft update`

ChartBook no longer brings cruft either. Install it once, as a tool:

```bash
uv tool install cruft
```

Without uv: `pipx install cruft`.

## If you have reviews

A `--scope definition` review now stands when the data is refreshed: the text of a number that the check holds to the data, `4.26%` in `[4.26%](#ten_year)`, is no longer part of a definition's hash ({doc}`guide/audit-a-result`). So the hash is new for every claim whose body cites a number, and for a table, a chart or another asset whose write-up cites one. A review of such an asset recorded before 0.9.0 names the old hash and is out of date, once. That holds for a review of its numbers too, which records the definition it saw. An asset that cites no checked number keeps its hash and its reviews.

`chartbook audit`, `chartbook review ls` and `chartbook run --check` say so once, for all of them, and list the lines that record them again. Paste them together:

```text
10 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.
Nothing they reviewed has changed. To record them again:
  chartbook review add claim/curve_slope --scope definition --verdict approved --set reviewer=maya --set reviewer_type=human
  chartbook review add claim/error_growth --scope definition --verdict approved --set reviewer=maya --set reviewer_type=human
  …
```

The line of each asset says only that its review is out of date. Each line to type carries the verdict the review gave and every other field of it. A review that gave no verdict has a line without one, and a sentence under it says to add `--verdict`: what was found is its reviewer's to say. A `[[policy.reviews]]` rule that fails only for these reviews is counted below them, with the rule once: `10 findings of the policy, which those reviews meet once they are recorded again`. In `--json`, such a review has `"hashed_before": "0.9.0"`, and its `why` is the reason and the line in one sentence.

The line is printed while the words and numbers are the ones that were reviewed. After the next refresh of the data, an old review is out of date like any other, and its reviewer looks again. So record them before you refresh.

Reviews you keep of a dependency's claims go out of date in the same way, when you pin a snapshot of it that 0.9.0 made. If its owner makes a snapshot right after the upgrade, as this page says, it has the same data as the last one before it: pin that one with `chartbook lock inputs --update` and record the lines the audit prints, before you take new data from it. Snapshots made before 0.9.0 stay as they are: their pages in a catalog show the reviews of claims and tables as they stood.

`chartbook.lock` holds as it is: no `content_hash` changed. The next `chartbook lock inputs --update` writes the new `spec_hash` of each claim and table you pin. With `[policy.dependencies] reviews = "adopt"`, a dependency's reviews count until then; after it, they count once the owner has recorded them again and you pin that commit. `chartbook index diff` between a site built with 0.8.0 and one built with 0.9.0 lists those assets as declared differently. ChartBook 0.8.0 reads a review recorded with 0.9.0 as out of date, so upgrade together with those you share reviews with.

## Tags, units and reviews

- **Tags keep the capitals you write.** 0.8.0 changed `GDP` to `Gdp` and `repo` to `Repo`. If you wrote one tag in two ways, `chartbook run --check` names them. Write them one way, and commit. Build your catalog again: it then shows the tags of older snapshots as you wrote them too.
- **Two units of your own that differ only in capitals no longer match.** `MW` and `mW` were taken for one unit. If a check now stops on such a pair and they are one unit, write both the same way.
- **A review of a model is of its scores too, and those you have are out of date.** A review recorded with 0.8.0 names the model's file and says nothing of its scores (`metrics_path`), so nothing says which scores it approved. Of a model that has scores it no longer counts: a `[[policy.reviews]]` rule that asks for it fails, and `chartbook audit`, `chartbook review ls` and `chartbook run --check` say why and print the line that records it again, with its verdict and its other fields, in the same list as the reviews of definitions above:

  ```text
  1 review was recorded before 0.9.0, which keeps a model's scores with a review of it, and it has none.
  The model's file has not changed. If its scores are the ones reviewed, to record it again:
    chartbook review add model/forecaster --verdict approved --set reviewer=maya
  ```

  Look at the scores first: the review you record is of the ones there now. The line is printed while the model's file is the one that was reviewed; a model with no scores keeps its reviews. From then on, a model scored again has a review out of date, and the audit says which score changed: `rmse was 0.214 and is 0.198`.
- **A site made from `chartbook publish` shows its reviews,** with the reviewer's name and notes, as other sites do. To leave them out, write `show_reviews = false` under `[project]`.

## If you audit in CI, or record reviews

- **`chartbook audit` exits 1 where it prints `FAILED`.** Take `--check` off the line: it is refused, with these words. A job that ran `chartbook audit` with no option and went on after a failure now stops there.
- **`chartbook review add` needs a verdict:** `chartbook review add claim/peak --verdict approved`. The reviewer is the name git has for you, unless `--set reviewer=NAME` names another. A script that added reviews with `--set verdict=approved` works as before.
- **A `[[policy.reviews]]` rule counts approvals.** A review with no verdict, a rejection, or a verdict in a word of your own met a rule that named no verdict. If your reviews say `validated`, or nothing, either give them a verdict or name yours in the rule: `match = { verdict = "validated" }`. The finding names each review that was not counted.
- **Which verdicts are approvals is read from the whole verdict.** `approved in principle`, `checked and wrong` and `verified incorrect` were counted as approvals, and `Approved: all good` was not. An approval is a verdict that begins with a word of approval (`approved`, `accepted`, `passed`, `verified`, `confirmed`, `checked`, `replicated`, `reproduced`, `cleared`, `signed off`, `ok`, `lgtm`) and says nothing that negates or qualifies it. `Approved: all good` and `approved (second pass)` are approvals: what follows a colon, a dash or a comma, or stands in brackets, is a comment, and is read by the same rule. `approved in principle`, `approved pending the fix`, `Approved: but fix the unit`, `checked and wrong` and `approved - not the footnote` are none. In doubt, a verdict is no approval. If a rule of yours was met by a qualified approval, it is not met now: `chartbook audit` and `chartbook review ls` name each such verdict once, with the words that take it back. Record a plain `--verdict approved` once the reviewer does approve, or name the verdict in the rule: `match = { verdict = "approved in principle" }`.
- **A review's date has to be a date.** A review file with `reviewed_at = "yesterday"` is refused, and no review is counted until it is mended: write the day, `2026-12-01`, or a time with its zone, `2026-12-01T10:00:00Z`, or take the line out.
- **A review of an asset that is not there fails the audit.** Of an asset the project no longer declares, of one `chartbook.lock` does not pin from a dependency, or of one of a pipeline that is no dependency, the audit names the file: the review counts for nothing. Correct the name in the file, or take the entry out.
- **The audit's lines read differently.** A tick is for checks that pass and reviews that hold; `!` marks a review out of date and `·` what nobody reviewed, and each line says `numbers match` before the reviews. The fact-check workbook's column `Current Reviews` is `Reviews`, with the audit's words.

## If a check now fails

`chartbook run --check` and `chartbook audit` now fail what they passed over:

- **A number linked to a whole claim,** `[4.26%](cb:claim/curve)`. It looked checked and was held to nothing. The message lists the claim's keys and has the link to write, `[4.26%](cb:claim/curve#ten_year)`. If the number is a name and not a value, put words in the brackets.
- **A link written in HTML,** `<a href="cb:claim/curve#ten_year">4.26%</a>`, whose number is not the stored one, or whose address cannot be read. It is checked as the Markdown link is.
- **A link that cannot be read,** `[4.26%](cb:claims/curve#ten_year)`, in a note, a page, the README or a notebook. `chartbook run --check` failed it already; `chartbook audit` passed it.
- **A unit after a cited number that is not the stored one,** `[341.2](cb:claim/credit#hy) percent` for a stored 341.2 bps. The line has the words to write, or the link that converts the number.
- **An output that is older than its data.** The build changed the rows of a dataframe that the output names in `depends_on`, and did not write the output again, as when the script of a chart was renamed. `chartbook run` warns of it and `chartbook snapshot` refuses too. Delete the file if your build makes it, and type `chartbook run` ({ref}`more <older-than-its-data>`). It counts from your first build with 0.9.0.
- **A claim that names its file under `path`.** The file was read by nothing, and the check said OK. Write `data_path` for the claim's values, or `body_path` for its text.
- **A page that cannot be read:** a notebook cut short, or a note, a write-up or a README that is no UTF-8 text. Its links and numbers were checked by nothing. The line names the file and why.

`chartbook run` itself fails, and locks nothing, where the build leaves a dataframe that nobody can read: a parquet file cut short, a page of HTML saved as one, or a CSV that is empty, is not UTF-8 or is separated by semicolons. It said `Built`. The message has what the reader said of the file.

`chartbook lineage --check` exits 1 when the store has lost the display file of a table you pinned, such as its `.tex`. So does `chartbook lock --check` if the pinned file can still be put back; otherwise it warns. The line names the file and what brings it back. A lockfile that 0.8.0 wrote may not name the file, and then only `chartbook lineage --check` says so. If you have another build of the same commit, its file is read instead, and the read says so. `chartbook run` prints a warning and goes on, since the table's data is there.

`chartbook run --check`, `chartbook run` and `chartbook audit` fail on a `.tex` file that git tracks, that uses `\cbcheck`, `\cbval`, `\cbtable` or `\cbchart`, and that is neither in `[project] tex_files` nor read in by a file there: none of its numbers was checked. The message gives the `tex_files` line to write. Sections that your build puts together into a file the paper reads in are checked in that file, and need no change. An old draft stays out of it where git does not track it, or where it has no such macro ({doc}`guide/numbers-in-a-paper`).

If your settings name a catalog on a drive or a synced folder that is not there, `chartbook ls versions`, a read outside a project and a first read of a dependency stop and name it. They answered from the store of your settings. Mount the drive, or name another catalog with `chartbook config`.

`chartbook lock inputs` stops on an emptied `chartbook.toml` where `chartbook.lock` has pins. To let them go, write `[project]` in the file.

If you wrote a store plugin, `Store.listing` takes one more argument, `pipeline=None`.

The {doc}`changelog` has the rest.
